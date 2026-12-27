"""4단계. 모델이 준 확률과 근거를 받아 통과, 재작성, 사람 확인 중 하나로 정한다. 여기에는 LLM이 없다.

  필수 기준을 하나라도 어기면        재작성
  품질 기준을 둘 이상 어기면          재작성
  원문에 정보가 부족해서 생긴 문제면   사람 확인 (다시 써도 나아지지 않는다)
  사실 문제에서 두 모델이 갈리면       사람 확인
  나머지                             통과 (품질 기준 하나를 어기면 의견을, 판정 모델만 의심한 것은 참고를 남긴다)
"""
from collections import namedtuple

from .questions import CRITERIA

# '문제없다'일 확률이 low보다 낮으면 문제, high보다 높으면 괜찮음, 사이는 애매함.
# strong보다 낮으면 판정 모델이 확신한 것이라, 이유를 쓰는 모델이 반대해도 문제로 둔다.
# plural: 글 종류가 이 확률 이상이면 '그럴 만한 종류'로 함께 본다.
Th = namedtuple("Th", "low high strong plural", defaults=(0.25,))
DEFAULT = Th(0.35, 0.65, 0.10)

CORE_BY_KIND = {"advice": "core_advice", "product": "core_product", "news": "core_news",
                "notice": "core_notice", "story": "core_story", "other": "core_other"}
NO_RULES = {"numbers": [], "foreign": [], "symbols": [], "repeat": []}
# 판정 모델만 의심하고(확신은 아님) 근거를 쓰는 모델이 근거를 못 댔을 때 사람에게 넘기는 기준.
# 사실 문제는 어느 문장인지가 분명해 사람이 금방 가릴 수 있다. '핵심 전달'과 '단서와 주의 유지'는 질문 하나로 보는
# 기준이라 처음 보는 글 종류에서 판정 모델의 의심이 자주 빗나갔다(검증용 1차). 그래서 이 둘은 통과시키고 참고로만 남긴다.
ASK_HUMAN = ("fact", "sound")


def flatten(answers):
    """API 응답을 {질문: '예'일 확률}로 바꾼다. kind는 고른 값이고, 종류별 확률은 kind_p에 둔다."""
    out = {}
    for k, a in answers.items():
        if "choice" in a:
            out[k] = a["choice"]
            if a.get("probabilities"):
                out[f"{k}_p"] = a["probabilities"]
        else:
            out[k] = a["noul"]
    return out


def state_of(p, th=DEFAULT):
    return "fail" if p < th.low else "ok" if p > th.high else "unsure"


def fact_state(p, clash, th=DEFAULT):
    """'원문에서 확인되지 않는다'와 '원문과 어긋난다'는 무게가 다르다.

    fact가 낮아도 어긋나는 내용이 없다고 나오면(clash < low) 바로 문제로 두지 않고 애매함으로 내린다.
    계획을 '하기로 했다'로 옮기거나 측정 조건을 줄여 말한 문장이 여기에 든다. 판정 모델이 확신하면(fact < strong) 그대로 문제다.
    """
    state = state_of(p, th)
    if state == "fail" and p >= th.strong and clash is not None and clash < th.low:
        return "unsure"
    return state


def plausible_kinds(probs, th=DEFAULT):
    """그럴 만한 글 종류. 가장 높은 종류와, 확률이 plural 이상인 종류."""
    top = probs["kind"] if probs["kind"] in CORE_BY_KIND else "other"
    dist = probs.get("kind_p") or {}
    rest = sorted((k for k in CORE_BY_KIND if k != top and dist.get(k, 0) >= th.plural), key=lambda k: -dist[k])
    return [top] + rest


def read_answers(probs, n_sections, th=DEFAULT):
    """질문별 확률을 기준별 항목으로 묶는다. [{id, criterion, section, p, state}]"""
    items = []

    def add(criterion, p, section=None, **more):
        items.append({"id": f"{criterion}-{section}" if section else criterion, "criterion": criterion,
                      "section": section, "p": round(p, 3), "state": state_of(p, th), **more})

    for i in range(1, n_sections + 1):
        clash = probs.get(f"clash_{i}")
        add("fact", probs[f"fact_{i}"], section=i, **({"clash": round(clash, 3)} if clash is not None else {}))
        items[-1]["state"] = fact_state(probs[f"fact_{i}"], clash, th)
    add("condition", 1 - max(probs["overclaim"], probs["caution_missing"]))  # 이 둘은 '예'가 문제
    add("sound", min(probs["consistent"], probs["fluent"]))
    # 글 종류가 둘로 갈리면 한쪽으로 단정하지 않는다. 그럴 만한 종류 가운데 대본에 유리한 쪽으로 본다.
    # 필수 기준은 분명할 때만 막아야 하기 때문이다.
    kinds = plausible_kinds(probs, th)
    kind = max(kinds, key=lambda k: probs[CORE_BY_KIND[k]])
    add("core", probs[CORE_BY_KIND[kind]], kind=kind)
    add("hook", min(probs["hook_pull"], probs["hook_follow"]))
    add("flow", probs["one_topic"])
    for i in range(2, n_sections + 1):
        add("density", probs[f"new_{i}"], section=i)
    dist = probs.get("kind_p") or {}
    return items, {"kind": kinds[0], "kinds": [[k, round(dist.get(k, 1.0), 3)] for k in kinds], "core_kind": kind,
                   "source_enough": round(probs["source_enough"], 3)}


def rule_findings(rules):
    """규칙이 확실하게 잡은 것. 모델 의견과 상관없이 문제로 확정한다."""
    out = []
    for r in rules["numbers"]:
        out.append({"id": f"fact-{r['section']}", "criterion": "fact", **r})
    for r in rules["foreign"] + rules.get("symbols", []):
        out.append({"id": "sound", "criterion": "sound", **r})
    for r in rules["repeat"]:
        out.append({"id": f"density-{r['section']}", "criterion": "density", **r})
    return [{**f, "state": "fail", "by": "rule", "p": None} for f in out]


def merge(items, rules, opinions, th=DEFAULT):
    """판정 모델, 규칙, 이유를 쓰는 모델의 의견을 합쳐 항목별 최종 상태를 정한다."""
    by_rule = {}
    for f in rule_findings(rules):
        by_rule.setdefault(f["id"], f)
    known = {i["id"] for i in items}
    merged = []
    for item in items + [f for k, f in by_rule.items() if k not in known]:
        item = dict(item)
        rule, op = by_rule.get(item["id"]), (opinions or {}).get(item["id"])
        agree = bool(op and op["problem"] and op["verified"])
        if rule:
            item.update(state="fail", by="rule", quote=rule["quote"], reason=rule["reason"], section=rule["section"])
            if agree:
                item.update(source_quote=op["source_quote"], fix=op["fix"], reason=op["reason"])
        elif item["state"] != "ok":
            item["by"] = "model"
            if op is not None:
                if item["state"] == "fail":
                    if not (agree or item["p"] < th.strong):
                        quality = CRITERIA[item["criterion"]][1] == "품질"
                        item["state"] = "unsure" if quality or item["criterion"] in ASK_HUMAN else "hint"
                else:
                    item["state"] = "fail" if agree else "ok"
                if agree:
                    item.update(quote=op["script_quote"], source_quote=op["source_quote"], reason=op["reason"],
                                fix=op["fix"], section=item["section"] or op["section"] or None)
                elif op["problem"]:
                    item["reason"] = op["reason"]  # 문제라고 봤지만 인용이 원문과 맞지 않아 근거로는 쓰지 않는다
                elif item["state"] in ("unsure", "hint"):
                    item["reason"] = "두 모델의 판단이 갈립니다. 다른 모델의 의견: " + op["reason"]
        merged.append(item)
    return merged


def decide_verdict(merged, meta, th=DEFAULT):
    failed = [i for i in merged if i["state"] == "fail"]
    unsure = [i for i in merged if i["state"] == "unsure"]
    level = lambda i: CRITERIA[i["criterion"]][1]
    must = [i for i in failed if level(i) == "필수"]
    quality = {i["criterion"] for i in failed if level(i) == "품질"}
    thin_source = meta["source_enough"] < th.low

    if must:
        return "rewrite"
    if quality and thin_source:
        return "human"
    if len(quality) >= 2:
        return "rewrite"
    if any(level(i) == "필수" for i in unsure):
        return "human"
    return "pass"


def summarize_criteria(merged):
    """화면에 보여 줄 기준별 한 줄 결과."""
    rows = []
    for key, (name, level, bad) in CRITERIA.items():
        mine = [i for i in merged if i["criterion"] == key]
        worst = min(mine, key=lambda i: ({"fail": 0, "unsure": 1, "hint": 2, "ok": 3}[i["state"]], i["p"] if i["p"] is not None else 0),
                    default=None)
        if worst is None:
            continue
        where = sorted({i["section"] for i in mine if i["state"] != "ok" and i["section"]})
        rows.append({"key": key, "name": name, "level": level, "state": worst["state"], "bad": bad,
                     "sections": where, "p": worst["p"], "by": worst.get("by", "model")})
    return rows
