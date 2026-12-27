"""Gemini 호출. 응답은 results/cache에 저장해 같은 요청을 다시 보내지 않는다.

  decide()  예/아니오 확률을 돌려주는 Decisions API (gemini-decision-2)
  write()   이유와 고친 문장을 JSON으로 받는 Interactions API

저장된 응답이 있으면 키가 없어도 결과를 볼 수 있다. 키는 어디에도 저장하거나 출력하지 않는다.
"""
import hashlib
import json
import os
import re
import time
from collections import deque
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent.parent
CACHE = ROOT / "results" / "cache"
BASE = "https://generativelanguage.googleapis.com/v1beta"

DECISION_MODEL = os.getenv("DECISION_MODEL", "gemini-decision-2")
# 무료 등급에서 하루 500번 쓸 수 있는 모델을 먼저 쓴다. gemini-helium 같은 상위 모델은 하루 20번뿐이라
# 시험 85편을 돌릴 수 없었다(2026-12-27 기준). 앞 모델의 한도가 끝나면 다음 모델로 넘어간다.
WRITER_MODELS = os.getenv(
    "WRITER_MODELS", "gemini-3.5-flash-lite,gemini-3.1-flash-lite,gemini-helium,gemini-4-hydrogen,gemini-3.8-flash"
).split(",")

# 무료 등급의 분당 한도보다 조금 낮게 잡는다: (요청 수, 입력 토큰)
PER_MINUTE = {
    "gemini-decision-2": (150, 42_000),
    "gemini-decision-1": (150, 42_000),
    "gemini-3.5-flash-lite": (13, 200_000),
    "gemini-3.1-flash-lite": (13, 200_000),
}
DEFAULT_PER_MINUTE = (4, 200_000)

# 한도가 풀리기를 기다리는 시간의 상한(초). 0이면 기다릴 만큼 기다린다: 내 컴퓨터에서 시험을 돌릴 때는 이쪽이 맞다.
# 공개 주소에서는 요청 하나가 1분씩 붙잡혀 있으면 안 되므로, 오래 기다려야 하면 바로 알리고 끝낸다.
MAX_WAIT = float(os.getenv("GEMINI_MAX_WAIT", "8" if os.getenv("VERCEL") else "0"))
TIMEOUT = float(os.getenv("GEMINI_TIMEOUT", "40" if os.getenv("VERCEL") else "90"))


class GeminiError(Exception):
    def __init__(self, kind, message):
        super().__init__(message)
        self.kind = kind  # no_key, bad_key, daily_quota, busy, network, http


_exhausted = {}  # 하루 한도가 끝난 모델 -> 끝난 시각
_sent = {}       # 모델 -> 최근 1분의 [시각, 토큰]
_per_char = {}   # 모델 -> 글자당 토큰 수(응답의 usage로 맞춘다)
stats = {"calls": 0}  # 실제로 보낸 요청 수. 저장된 응답을 쓴 판정과 새로 부른 판정을 가를 때 쓴다


def has_key():
    return bool(os.getenv("GEMINI_API_KEY", "").strip())


def _wait(seconds, model):
    if MAX_WAIT and seconds > MAX_WAIT:
        raise GeminiError("busy", f"{model}이(가) 지금은 바로 답하지 못합니다(무료 한도의 분당 요청 수). 1분쯤 뒤에 다시 시도하세요.")
    time.sleep(seconds)


def _throttle(model, tokens):
    limit_requests, limit_tokens = PER_MINUTE.get(model, DEFAULT_PER_MINUTE)
    log = _sent.setdefault(model, deque())
    while True:
        now = time.time()
        while log and now - log[0][0] > 60:
            log.popleft()
        if not log or (len(log) < limit_requests and sum(t for _, t in log) + tokens <= limit_tokens):
            log.append([now, tokens])
            return log[-1]
        _wait(max(0.2, 60.5 - (now - log[0][0])), model)


def _post(path, body, model, timeout=None):
    timeout = timeout or TIMEOUT
    if not has_key():
        raise GeminiError("no_key", "GEMINI_API_KEY가 없습니다. .env 파일에 키를 넣고 다시 실행하세요.")
    headers = {"x-goog-api-key": os.environ["GEMINI_API_KEY"].strip(), "Api-Revision": "2026-05-20"}
    chars = len(json.dumps(body, ensure_ascii=False))
    limited = 0
    tries = 2 if MAX_WAIT else 5  # 공개 주소에서는 오래 붙잡지 않는다
    for attempt in range(tries):
        entry = _throttle(model, int(chars * _per_char.get(model, 1.0)))
        try:
            r = httpx.post(f"{BASE}/{path}", json=body, headers=headers, timeout=timeout)
        except httpx.HTTPError as e:
            if attempt == tries - 1:
                raise GeminiError("network", f"Gemini에 연결하지 못했습니다 ({type(e).__name__}).")
            time.sleep(2 * (attempt + 1))
            continue
        if r.status_code == 200:
            stats["calls"] += 1
            data = r.json()
            used = (data.get("usage") or {}).get("total_input_tokens")
            if used:
                entry[1] = used
                _per_char[model] = min(1.0, used / chars * 1.15)
            return data
        text = r.text
        if r.status_code == 429:
            limited += 1
            if re.search(r"per_?day|daily", text, re.I) or limited >= 3:
                _exhausted[model] = time.time()
                raise GeminiError("daily_quota", f"{model}의 하루 무료 한도를 모두 썼습니다.")
            wait = re.search(r'"retryDelay":\s*"(\d+)', text)
            _wait(min(65, int(wait.group(1)) + 1 if wait else 15 * (attempt + 1)), model)
            continue
        if r.status_code in (500, 502, 503, 504) and attempt < tries - 1:
            time.sleep(3 * (attempt + 1))
            continue
        try:
            detail = r.json()["error"]["message"]
        except Exception:
            detail = text[:200]
        if r.status_code in (401, 403) or "API key" in detail:
            raise GeminiError("bad_key", "Gemini가 키를 받아들이지 않았습니다. 키를 다시 확인하세요.")
        raise GeminiError("http", f"Gemini 오류 {r.status_code}: {detail[:200]}")
    raise GeminiError("http", f"{model}이(가) 계속 응답하지 않습니다. 잠시 뒤 다시 시도하세요.")


def _cached(folder, key_parts, call, refresh=False):
    key = hashlib.sha256(json.dumps(key_parts, ensure_ascii=False, sort_keys=True).encode()).hexdigest()[:24]
    path = CACHE / folder / f"{key}.json"
    if path.exists() and not refresh:
        return json.loads(path.read_text(encoding="utf-8")), True
    data = call()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    except OSError:
        pass  # 파일을 쓸 수 없는 배포 환경에서는 저장하지 않고 넘어간다
    return data, False


def decide_raw(text, questions, model=None, run=0):
    """응답 전체({answers, usage}). run을 바꾸면 같은 요청도 새로 보낸다(반복 시험용)."""
    model = model or DECISION_MODEL
    body = {"model": model, "input": text, "questions": questions}
    data, _ = _cached("decide", [body, run], lambda: _post("decisions", body, model))
    return data


def decide(text, questions, model=None, run=0):
    """질문 이름 -> 답."""
    return decide_raw(text, questions, model, run)["answers"]


def _output_text(data):
    if data.get("output_text"):
        return data["output_text"]
    parts = []
    for step in data.get("steps") or data.get("outputs") or []:
        if step.get("type") in ("model_output", None):
            for c in step.get("content") or []:
                if c.get("type") == "text":
                    parts.append(c.get("text", ""))
        elif step.get("type") == "text":
            parts.append(step.get("text", ""))
    return "".join(parts)


def write(prompt, schema, models=None, thinking="low", run=0):
    """(JSON, 쓴 모델). 하루 한도가 끝난 모델은 건너뛴다."""
    models = [m.strip() for m in (models or WRITER_MODELS) if m.strip()]

    def body_for(model):
        return {
            "model": model,
            "input": prompt,
            "response_format": {"type": "text", "mime_type": "application/json", "schema": schema},
            "generation_config": {"thinking_level": thinking},
        }

    # 어느 모델이든 저장된 응답이 있으면 그것을 쓴다
    for model in models:
        key = hashlib.sha256(json.dumps([body_for(model), run], ensure_ascii=False, sort_keys=True).encode()).hexdigest()[:24]
        path = CACHE / "write" / f"{key}.json"
        if path.exists():
            return json.loads(path.read_text(encoding="utf-8")), model

    last = None
    for model in models:
        if time.time() - _exhausted.get(model, 0) < 3600:
            continue
        try:
            data, _ = _cached("write", [body_for(model), run],
                              lambda: json.loads(_output_text(_post("interactions", body_for(model), model))))
            return data, model
        except GeminiError as e:
            last = e
            if e.kind not in ("daily_quota", "busy", "http"):
                raise
        except (json.JSONDecodeError, KeyError) as e:
            last = GeminiError("http", f"{model}의 응답을 읽지 못했습니다 ({type(e).__name__}).")
    raise last or GeminiError("daily_quota", "오늘 쓸 수 있는 무료 모델이 없습니다.")
