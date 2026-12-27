"""웹 서버. python app.py 로 실행하고 http://localhost:8000 을 연다."""
import json
import os
import re
import threading
from datetime import datetime
from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

ROOT = Path(__file__).resolve().parent
load_dotenv(ROOT / ".env")

from eval import cases, run as eval_run  # noqa: E402
from judge import VERSION, gemini, pipeline, questions, verdict  # noqa: E402

app = FastAPI(title="대본 판정기", docs_url=None, redoc_url=None)
LABELS = ROOT / "data" / "labels.json"


def _writable():
    """내 컴퓨터에서는 라벨을 저장하고 시험을 돌릴 수 있다. 파일을 쓸 수 없는 배포 환경에서는 보기만 한다."""
    try:
        probe = ROOT / "results" / ".write-test"
        probe.parent.mkdir(exist_ok=True)
        probe.write_text("")
        probe.unlink()
        return True
    except OSError:
        return False


WRITABLE = _writable() and os.getenv("READ_ONLY") != "1"


def read(path, default):
    p = ROOT / path
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else default


class Section(BaseModel):
    text: str = Field(min_length=1, max_length=600)
    role: str = "포인트"


class JudgeRequest(BaseModel):
    title: str = Field(default="", max_length=300)
    body: str = Field(min_length=1, max_length=12000)
    sections: list[Section] = Field(min_length=1, max_length=20)


class LabelRequest(BaseModel):
    id: str = Field(max_length=20)
    label: str = Field(pattern="^(통과|보류|)$")
    reason: str = Field(default="", max_length=500)


@app.get("/api/data")
def data():
    """화면에 필요한 것을 한 번에 준다: 원문, 대본 묶음, 저장된 판정, 라벨, 시험 결과."""
    groups = []
    for key, (name, get) in eval_run.GROUPS.items():
        items = get()
        if items:
            groups.append({"key": key, "name": name, "cases": items, "results": read(f"results/{key}.json", {})})
    return {
        "has_key": gemini.has_key(),
        "writable": WRITABLE,
        "version": VERSION,
        "sources": {k: {f: s[f] for f in ("title", "body", "genre")} for k, s in cases.SOURCES.items()},
        "groups": groups,
        "labels": read("data/labels.json", {}),
        "first_pass": cases.FIRST_PASS,  # 기준 라벨: 판정 전에 Claude가 단 것
        "adjudication": cases.ADJUDICATION,  # 판정과 어긋난 대본을 다시 읽은 기록
        "report": read("results/report.json", None),
        # 판정기를 고치기 전(검증용 1차를 처음 넣었을 때)의 집계. 고치기 전과 뒤를 나란히 보여 주려고 남겨 둔다
        "before": read("results/archive/v2-eb4fa555/report.json", None),
        "criteria": {k: {"name": v[0], "level": v[1], "bad": v[2]} for k, v in questions.CRITERIA.items()},
        "kinds": questions.KIND_NAMES,
        "thresholds": verdict.DEFAULT._asdict(),
    }


# 공개 주소에 올릴 때 무료 키가 하루 만에 바닥나지 않게 하는 상한. 0이면 제한하지 않는다.
# 서버가 여러 개 뜨면 서버마다 따로 세므로 대략의 상한이다. Vercel에서는 따로 정하지 않아도 300으로 둔다.
DAILY_LIMIT = int(os.getenv("JUDGE_DAILY_LIMIT", "300" if os.getenv("VERCEL") else "0"))
_used = {"day": "", "n": 0}


def _within_limit():
    if not DAILY_LIMIT:
        return True
    today = datetime.now(eval_run.KST).strftime("%Y-%m-%d")
    if _used["day"] != today:
        _used.update(day=today, n=0)
    _used["n"] += 1
    return _used["n"] <= DAILY_LIMIT


@app.post("/api/judge")
def judge(req: JudgeRequest):
    if not _within_limit():
        return JSONResponse({"error": "오늘 이 주소에서 새로 판정할 수 있는 횟수를 모두 썼습니다. 저장된 대본의 판정은 계속 볼 수 있습니다."}, status_code=429)
    source = {"title": req.title.strip(), "body": req.body.strip()}
    sections = [{"role": s.role, "text": re.sub(r"\s+", " ", s.text).strip()} for s in req.sections]
    sections = [s for s in sections if s["text"]]
    if not sections:
        raise HTTPException(422, "대본 문장이 없습니다.")
    try:
        result = pipeline.judge(source, sections)
        result["questions"] = {k: q["instructions"] for k, q in questions.build(sections).items()}
        return result
    except gemini.GeminiError as e:
        only_rules = pipeline.judge_rules_only(source, sections)
        return JSONResponse({"error": str(e), "kind": e.kind, "rules": only_rules}, status_code=503)


@app.post("/api/questions")
def ask(req: JudgeRequest):
    """이 대본에 실제로 던지는 질문. 화면에서 항목을 펼쳤을 때 보여 준다."""
    sections = [{"role": s.role, "text": s.text} for s in req.sections]
    return {k: q["instructions"] for k, q in questions.build(sections).items()}


@app.post("/api/label")
def label(req: LabelRequest):
    if not WRITABLE:
        raise HTTPException(403, "이 주소에서는 라벨을 저장할 수 없습니다. 내 컴퓨터에서 실행하세요.")
    labels = read("data/labels.json", {})
    if req.label:
        labels[req.id] = {"label": req.label, "reason": req.reason.strip(), "at": datetime.now(eval_run.KST).strftime("%Y-%m-%d %H:%M")}
    else:
        labels.pop(req.id, None)
    LABELS.write_text(json.dumps(labels, ensure_ascii=False, indent=1), encoding="utf-8")
    if (ROOT / "results" / "report.json").exists():
        eval_run.report()  # 라벨이 바뀌면 사람 판단과의 비교도 바로 다시 센다
    return {"labels": labels, "report": read("results/report.json", None)}


_job = {"running": False, "log": [], "error": None}


def _work(groups, extras, swap, reasons):
    try:
        log = lambda line: _job["log"].append(line)
        if swap:
            eval_run.swap(log)
        else:
            eval_run.run(groups, log, extras, reasons)
    except Exception as e:
        _job["error"] = str(e)
    finally:
        _job["running"] = False


@app.post("/api/eval")
def start_eval(groups: str = "", extras: bool = True, swap: bool = False, reasons: bool = True):
    """시험을 뒤에서 돌린다. 이미 돌고 있으면 그대로 둔다."""
    if not WRITABLE:
        raise HTTPException(403, "이 주소에서는 시험을 돌릴 수 없습니다.")
    if not _job["running"]:
        _job.update(running=True, log=[], error=None)
        picked = [g for g in groups.split(",") if g in eval_run.GROUPS] or None
        threading.Thread(target=_work, args=(picked, extras, swap, reasons), daemon=True).start()
    return {"running": True}


@app.get("/api/eval")
def eval_status():
    return {**_job, "log": _job["log"][-200:], "done": len(_job["log"])}


@app.get("/")
def index():
    return FileResponse(ROOT / "web" / "index.html", headers={"Cache-Control": "no-cache"})


app.mount("/", StaticFiles(directory=ROOT / "web"), name="web")

if __name__ == "__main__":
    import uvicorn

    port = int(os.getenv("PORT", "8000"))
    print(f"브라우저에서 http://localhost:{port} 을 여세요.  끝내려면 Ctrl+C")
    # 코드를 고치면 저절로 다시 켜진다. 끄려면 RELOAD=0
    live = {"reload": True, "reload_dirs": [str(ROOT / d) for d in ("judge", "eval")]} if os.getenv("RELOAD", "1") == "1" else {}
    uvicorn.run("app:app", host=os.getenv("HOST", "127.0.0.1"), port=port, log_level="warning", **live)
