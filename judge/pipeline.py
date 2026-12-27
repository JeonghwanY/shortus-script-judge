"""대본 하나를 끝까지 판정한다: 규칙 -> 예/아니오 확률 -> 의심 항목의 근거 -> 최종 판정."""
import time

from . import VERSION, gemini, questions, rules, verdict
from .explain import explain

LABEL = {"pass": "통과", "rewrite": "재작성", "human": "사람 확인"}


def _nth(numbers):
    return ", ".join(f"{n}번" for n in numbers)


def headline(result):
    fails = [f for f in result["findings"] if f["state"] == "fail"]
    unsure = [f for f in result["findings"] if f["state"] == "unsure"]
    if result["verdict"] == "pass":
        if fails:
            return "영상으로 만들어도 되지만, 고치면 더 좋아질 곳이 있습니다."
        return "이대로 영상으로 만들어도 됩니다."
    if result["verdict"] == "human":
        if result["source_thin"] and fails:
            return "원문에 정보가 적어 다시 써도 나아지기 어렵습니다. 그대로 쓸지 정해 주세요."
        where = sorted({f["section"] for f in unsure if f["section"]})
        return f"{_nth(where)} 문장은 판단이 갈립니다. 직접 봐 주세요." if where else "판단이 갈리는 항목이 있습니다. 직접 봐 주세요."
    where = sorted({f["section"] for f in fails if f["section"] and f["criterion"] == "fact"})
    if where:
        return f"{_nth(where)} 문장이 원문과 다릅니다."
    must = [f for f in fails if questions.CRITERIA[f["criterion"]][1] == "필수"]
    if must:
        return questions.CRITERIA[must[0]["criterion"]][2] + "."
    names = [questions.CRITERIA[k][0] for k in questions.CRITERIA if any(f["criterion"] == k for f in fails)]
    return f"{', '.join(names)}에서 함께 문제가 나왔습니다."


def _rounded(v):
    if isinstance(v, dict):
        return {k: round(x, 3) for k, x in v.items()}
    return round(v, 3) if isinstance(v, float) else v


def assemble(probs, rule, opinions, n_sections, th=verdict.DEFAULT):
    """저장해 둔 확률과 의견만으로 판정을 다시 계산한다. 기준값을 바꿔 보는 분석에서도 쓴다."""
    items, meta = verdict.read_answers(probs, n_sections, th)
    merged = verdict.merge(items, rule, opinions, th)
    return verdict.decide_verdict(merged, meta, th), merged, meta


def judge(source, sections, with_reasons=True, decision_model=None, writer_models=None, run=0):
    started, calls = time.time(), gemini.stats["calls"]
    source_text = f"{source.get('title', '')}\n{source['body']}"
    rule = rules.run(sections, source_text)

    raw = gemini.decide_raw(questions.render_input(source, sections), questions.build(sections), model=decision_model, run=run)
    probs = verdict.flatten(raw["answers"])
    items, meta = verdict.read_answers(probs, len(sections))

    suspects = {i["id"]: i for i in items if i["state"] != "ok"}
    for f in verdict.rule_findings(rule):
        suspects.setdefault(f["id"], f)
    opinions, writer, note = None, None, None
    if suspects and with_reasons:
        try:
            opinions, writer = explain(source, sections, list(suspects.values()), models=writer_models, run=run,
                                       strong=verdict.DEFAULT.strong)
        except gemini.GeminiError as e:
            note = str(e)  # 근거를 못 받아도 판정은 낸다

    final, merged, meta = assemble(probs, rule, opinions, len(sections))
    result = {
        "verdict": final,
        "findings": [i for i in merged if i["state"] != "ok"],
        "criteria": verdict.summarize_criteria(merged),
        "kind": meta["kind"],
        "kinds": meta["kinds"],  # 그럴 만한 글 종류와 확률. 둘 이상이면 핵심 전달을 유리한 쪽으로 봤다는 뜻이다
        "core_kind": meta["core_kind"],
        "source_thin": meta["source_enough"] < verdict.DEFAULT.low,
        "seconds": rule["seconds"],
        "in_target": rule["in_target"],
        "no_punctuation": rule["no_punctuation"],
        "format_ok": not rule["format"],
        "models": {"decision": decision_model or gemini.DECISION_MODEL, "writer": writer},
        "note": note,
        "elapsed": round(time.time() - started, 2),
        # 아래 셋은 다시 계산하거나 화면에서 질문별 확률을 보여 줄 때 쓴다
        "probs": {k: _rounded(v) for k, v in probs.items()},
        "rule": {k: rule[k] for k in ("numbers", "foreign", "symbols", "repeat")},
        "opinions": opinions,
        "tokens": (raw.get("usage") or {}).get("total_input_tokens"),
        "fresh": gemini.stats["calls"] - calls == 1 + bool(suspects and with_reasons),  # 저장된 응답 없이 모두 새로 불렀는가
        "version": VERSION,
    }
    result["label"] = LABEL[result["verdict"]]
    result["headline"] = headline(result)
    return result


def judge_rules_only(source, sections):
    """비교용 기준선. 규칙이 확정한 문제가 있으면 재작성, 없으면 통과."""
    rule = rules.run(sections, f"{source.get('title', '')}\n{source['body']}")
    found = verdict.rule_findings(rule)
    return {"verdict": "rewrite" if found else "pass", "findings": found, "seconds": rule["seconds"], "in_target": rule["in_target"]}
