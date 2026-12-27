"""3단계. 문제로 의심되는 것만 글을 쓰는 Gemini에 넘겨 근거를 받는다.

판정 모델은 확률만 주고 이유를 말하지 않는다. 그래서 이유는 글을 쓰는 모델이 맡는다.
  - 판정 모델이 확신한 항목: 어디가 문제인지 근거를 찾는 역할. 반대해도 판정은 바뀌지 않는다.
  - 판정 모델이 애매하게 본 항목: 두 번째 의견. 근거를 대면 문제, 못 대면 사람 확인이나 통과로 보낸다.
인용한 구절이 대본과 원문에 정말 있는지는 코드가 다시 확인한다. 없는 구절을 인용하면 근거로 쓰지 않는다.
"""
import re

from . import gemini
from .questions import CRITERIA, render_input

SCHEMA = {
    "type": "object",
    "properties": {
        "items": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "id": {"type": "string", "description": "의심 항목의 id"},
                    "problem": {"type": "boolean", "description": "정말 문제이면 true"},
                    "script_quote": {"type": "string", "description": "대본에서 문제가 되는 가장 짧은 구절. 글자 그대로. 해당 구절이 없으면 빈 문자열"},
                    "source_quote": {"type": "string", "description": "근거가 되는 원문 구절. 글자 그대로, 한 문장 이내. 원문에 없는 내용이라서 문제이면 빈 문자열"},
                    "reason": {"type": "string", "description": "무엇이 어떻게 다른지 쉬운 말 한 문장. '~습니다'로 끝낸다"},
                    "section": {"type": "integer", "description": "고쳐야 할 문장 번호. 특정 문장이 아니면 0"},
                    "fix": {"type": "string", "description": "그 문장을 고친 전체 문장. 원문에 있는 사실만 쓴다. 고칠 문장이 없으면 빈 문자열"},
                },
                "required": ["id", "problem", "script_quote", "source_quote", "reason", "section", "fix"],
            },
        }
    },
    "required": ["items"],
}

ASK = {
    "fact": "{n}번 문장이 원문과 다르거나 원문에 없는 내용인지",
    "condition": "대본이 원문의 수치나 주장을 단서(자체 측정, 계산값, 가능성 등)를 뗀 채 더 확실하게 말했는지, 또는 따라 할 방법을 알려 주면서 원문이 경고한 위험(다침, 고장, 손해)을 하나도 말하지 않았는지. 대본이 다루지 않은 내용이 빠진 것, 일정이나 신청 방법 같은 안내가 빠진 것은 문제가 아니다",
    "sound": "뜻이 통하지 않는 문장이나 서로 어긋나는 문장이 있는지",
    "core": "이 글이 독자에게 주려던 핵심(방법을 알려 주는 글이면 방법, 제품 글이면 장점, 기사나 안내문이면 제목과 첫 문단이 전하는 일, 의견이나 설명 글이면 결론이나 핵심 설명)이 대본에서 통째로 빠졌는지. 일부만 담은 것은 문제가 아니다",
    "hook": "첫 문장이 꺼낸 화제나 질문을 뒤 문장들이 이어받지 않는지(이유, 결과, 답, 해결 방법 가운데 어느 것도 나오지 않는지)",
    "flow": "관련 없는 주제가 끼어들거나 순서가 뒤섞였는지",
    "density": "{n}번 문장이 앞에서 한 말을 되풀이하는지",
}


def build_prompt(source, sections, suspects, strong=0.10):
    """판정 모델이 확신한 항목은 그렇다고 알려 주고 근거를 찾게 한다. 애매한 항목은 알리지 않고 독립된 의견을 받는다."""
    lines = []
    for s in suspects:
        sure = s.get("by") == "rule" or (s.get("p") is not None and s["p"] < strong)
        note = " (앞선 검수에서 문제로 판정됨. 어디가 문제인지 찾는다)" if sure else ""
        lines.append(f"- id={s['id']}: {ASK[s['criterion']].format(n=s.get('section') or '')}{note}")
    return (
        render_input(source, sections)
        + "\n\n[할 일]\n대본을 영상으로 만들기 전에 검수한다. 아래 항목마다 원문을 다시 읽고 정말 문제인지 판단한다.\n"
        + "\n".join(lines)
        + "\n\n[지킬 것]\n"
        "- 문제이면 problem을 true로 하고, 문제가 되는 대본 구절과 근거가 되는 원문 구절을 글자 그대로 옮긴다.\n"
        "- 원문을 다시 읽어도 근거를 찾지 못하면 problem을 false로 하고 reason에 왜 괜찮은지 쓴다. 억지로 문제를 만들지 않는다.\n"
        "- 말을 바꿔 쓰거나 줄여 쓴 것은 문제가 아니다. 뜻이 달라졌을 때만 문제다.\n"
        "- reason에는 무엇이 어떻게 다른지를 원문의 표현과 대본의 표현을 들어 한 문장으로 쓴다.\n"
        "- 고친 문장은 원문에 있는 사실만 써서 대본의 말투와 길이를 유지한다.\n"
        "- 항목마다 결과를 하나씩, 받은 id 그대로 돌려준다."
    )


def _squash(text):
    return re.sub(r"[\s\"'“”‘’「」.,!?…]", "", text or "")


def quoted_in(quote, text):
    q = _squash(quote)
    return bool(q) and q in _squash(text)


def explain(source, sections, suspects, models=None, run=0, strong=0.10):
    """{id: {problem, script_quote, source_quote, reason, section, fix, verified}}, 쓴 모델"""
    data, model = gemini.write(build_prompt(source, sections, suspects, strong), SCHEMA, models=models, thinking="medium", run=run)
    script_text = " ".join(s["text"] for s in sections)
    source_text = f"{source.get('title', '')}\n{source['body']}"
    out = {}
    for item in data.get("items", []):
        ok_script = not item["script_quote"] or quoted_in(item["script_quote"], script_text)
        ok_source = not item["source_quote"] or quoted_in(item["source_quote"], source_text)
        item["verified"] = ok_script and ok_source
        if not ok_script:
            item["script_quote"] = ""
        if not ok_source:
            item["source_quote"] = ""
        out[item["id"]] = item
    return out, model


__all__ = ["explain", "quoted_in", "build_prompt", "SCHEMA", "CRITERIA"]
