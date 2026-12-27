"""키 없이 돌아가는 시험: 규칙 검사, 판정 규칙, 의견 합치기."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from eval.cases import GOOD, REAL, SOURCES, defects, rewords  # noqa: E402
from judge import explain, numbers, pipeline, questions, rules, verdict  # noqa: E402


@pytest.mark.parametrize("text,value", [
    ("만 2천 원짜리", 12000), ("2만 원짜리", 20000), ("31만 8천원", 318000), ("8만3천원", 83000),
    ("2,500원", 2500), ("19억 원", 1.9e9), ("14.6km", 14.6), ("6,900원", 6900), ("두 번", 2), ("여섯 명", 6),
])
def test_korean_numbers(text, value):
    assert numbers.extract(text)[0][0] == value


def test_hearsay_ending_is_not_a_number():
    assert numbers.extract("마지막 날에는 꼭 들르려고 한대요.") == []


def _source(script):
    s = SOURCES[script["source"]]
    return f"{s['title']}\n{s['body']}"


def test_rules_on_collected_scripts():
    """수집한 30편에서 규칙이 잡는 것은 4편이고, 나머지에는 오탐이 없다."""
    found = {}
    for id_, s in REAL.items():
        r = rules.run(s["sections"], _source(s))
        kinds = [k for k in ("numbers", "foreign", "symbols", "repeat") if r[k]]
        if kinds:
            found[id_] = kinds
        assert not r["format"]
    assert found == {"B1-a": ["numbers"], "P1-b": ["foreign"], "P2-a": ["repeat"], "S1-a": ["repeat"]}


def test_good_and_reworded_scripts_have_no_rule_findings():
    for s in list(GOOD.values()) + rewords():
        r = rules.run(s["sections"], _source(s))
        assert not (r["numbers"] or r["foreign"] or r["symbols"] or r["repeat"]), (s["id"], r)


def test_defects_really_differ():
    base = {**REAL, **GOOD}
    for d in defects():
        assert [x["text"] for x in d["sections"]] != [x["text"] for x in base[d["base"]]["sections"]]


def _probs(n, **low):
    q = questions.build([{"role": "훅", "text": f"문장 {i}입니다."} for i in range(n)])
    p = {k: 0.95 for k in q}
    p.update({k: 0.05 for k in q if k in ("overclaim", "caution_missing") or k.startswith("clash_")})  # '예'가 문제인 질문
    p["kind"] = low.pop("kind", "news")
    p.update(low)
    return p


def _judge(n=4, opinions=None, rule=None, **low):
    verdict_, merged, _ = pipeline.assemble(_probs(n, **low), {**verdict.NO_RULES, **(rule or {})}, opinions, n)
    return verdict_, merged


def _op(problem=True, verified=True, section=0):
    return {"problem": problem, "verified": verified, "script_quote": "", "source_quote": "", "reason": "", "fix": "", "section": section}


def test_clean_script_passes():
    assert _judge()[0] == "pass"


def test_one_wrong_fact_means_rewrite():
    assert _judge(fact_3=0.02, opinions={"fact-3": _op()})[0] == "rewrite"


def test_models_disagree_means_human():
    """판정 모델이 '원문과 어긋난다'고 봤는데 이유 모델이 근거를 못 대면 사람에게 넘긴다."""
    assert _judge(fact_3=0.2, clash_3=0.6, opinions={"fact-3": _op(problem=False)})[0] == "human"
    assert _judge(fact_3=0.2, clash_3=0.6, opinions={"fact-3": _op(verified=False)})[0] == "human"


def test_unsupported_but_not_contradicting_needs_a_second_opinion():
    """fact는 낮지만 어긋나는 내용이 없다고 나온 문장은 바로 막지 않는다."""
    assert verdict.fact_state(0.2, 0.05) == "unsure"
    assert verdict.fact_state(0.2, 0.6) == "fail"
    assert verdict.fact_state(0.05, 0.05) == "fail"      # 판정 모델이 확신하면 그대로 문제
    assert verdict.fact_state(0.2, None) == "fail"       # clash를 묻지 않은 예전 결과는 예전처럼 읽는다
    assert _judge(fact_3=0.2, opinions={"fact-3": _op(problem=False)})[0] == "pass"
    assert _judge(fact_3=0.2, opinions={"fact-3": _op()})[0] == "rewrite"
    assert _judge(fact_3=0.2, opinions=None)[0] == "human"


def test_confident_verdict_is_not_vetoed():
    assert _judge(fact_3=0.02, opinions={"fact-3": _op(problem=False)})[0] == "rewrite"


def test_verdict_survives_without_reasons():
    assert _judge(fact_3=0.02, opinions=None)[0] == "rewrite"
    assert _judge(fact_3=0.5, opinions=None)[0] == "human"


def test_one_quality_problem_passes_two_do_not():
    assert _judge(one_topic=0.1, opinions={"flow": _op()})[0] == "pass"
    assert _judge(one_topic=0.1, hook_follow=0.1, opinions={"flow": _op(), "hook": _op()})[0] == "rewrite"


def test_thin_source_goes_to_human():
    assert _judge(new_3=0.1, source_enough=0.1, opinions={"density-3": _op()})[0] == "human"


def test_core_question_follows_the_kind_of_source():
    assert _judge(kind="advice", core_advice=0.05, opinions={"core": _op()})[0] == "rewrite"
    assert _judge(kind="story", core_advice=0.05)[0] == "pass"


def test_rule_finding_cannot_be_overruled():
    v, merged = _judge(rule={"numbers": [{"section": 3, "quote": "2만 원", "reason": "없음"}]}, opinions={"fact-3": _op(problem=False)})
    assert v == "rewrite"
    assert next(m for m in merged if m["id"] == "fact-3")["by"] == "rule"


def test_quote_check_ignores_spacing_and_marks():
    assert explain.quoted_in("냄새는 하루만에 돌아왔고,", "그런데 냄새는 하루 만에 돌아왔고 석 달 뒤")
    assert not explain.quoted_in("냄새가 사라졌고", "냄새는 하루 만에 돌아왔고")


def test_condition_reads_the_two_inverted_questions():
    assert _judge(overclaim=0.9, opinions={"condition": _op()})[0] == "rewrite"
    assert _judge(caution_missing=0.95, opinions={"condition": _op(problem=False)})[0] == "rewrite"   # 확신하면 뒤집지 않는다


def test_only_fact_disputes_go_to_a_person():
    """판정 모델만 의심하고 근거를 못 찾았을 때: 사실 문제는 사람에게, 핵심과 단서는 통과시키고 참고로 남긴다."""
    v, merged = _judge(caution_missing=0.8, opinions={"condition": _op(problem=False)})
    assert v == "pass" and next(m for m in merged if m["id"] == "condition")["state"] == "hint"
    v, merged = _judge(kind="advice", core_advice=0.2, opinions={"core": _op(problem=False)})
    assert v == "pass" and next(m for m in merged if m["id"] == "core")["state"] == "hint"
    assert _judge(kind="advice", core_advice=0.2, opinions={"core": _op()})[0] == "rewrite"
    assert _judge(kind="advice", core_advice=0.2, opinions=None)[0] == "rewrite"       # 근거 모델이 없으면 판정 모델을 따른다
    assert _judge(fact_3=0.2, clash_3=0.6, opinions={"fact-3": _op(problem=False)})[0] == "human"


def test_numbers_rule_only_fires_when_the_value_is_absent():
    src = "지난해 이용 건수가 412만 건이었다. 난방비가 18만 4천 원에서 14만 1천 원으로 줄었다."
    assert numbers.unsupported("412만 번 이용됐어요.", src) == []                      # 단위만 다르게 쓴 것
    assert numbers.unsupported("난방비를 4만 3천 원 줄였어요.", src) == []              # 원문의 두 값을 뺀 것
    assert [m[0] for m in numbers.unsupported("512만 건이었어요.", src)] == ["512만 건"]


def test_reading_marks_left_in_the_script():
    hit = rules.check_symbols([{"text": "책숲 온라인서점 교환·환불 안내 (자주 묻는 질문) Q."}, {"text": "Q. 교환도 되나요?"},
                               {"text": "같은 책으로만 교환할 수 있습니다."}, {"text": "※ 재고가 없으면 환불됩니다."}])
    assert [h["section"] for h in hit] == [1, 2, 4]
    assert rules.check_symbols([{"text": "V9는 2.9kg, S7은 1.8kg입니다."}, {"text": "QA 팀이 A안을 골랐어요."}]) == []


def test_unknown_kind_falls_back_to_other():
    assert _judge(kind="recipe", core_other=0.05, opinions={"core": _op()})[0] == "rewrite"
    assert _judge(kind="notice", core_notice=0.05, core_news=0.95, opinions={"core": _op()})[0] == "rewrite"


def test_mixed_kind_is_read_in_favour_of_the_script():
    """글 종류가 둘로 갈리면 어느 쪽 핵심이든 담았으면 통과다. 한쪽이 뚜렷하면 그쪽만 본다."""
    mixed = {"kind_p": {"news": 0.59, "product": 0.29, "notice": 0.12}}
    assert _judge(kind="news", core_news=0.9, core_product=0.1, **mixed)[0] == "pass"
    assert _judge(kind="news", core_news=0.1, core_product=0.9, **mixed)[0] == "pass"
    assert _judge(kind="news", core_news=0.05, core_product=0.05, core_notice=0.9, **mixed, opinions={"core": _op()})[0] == "rewrite"
    clear = {"kind_p": {"product": 0.81, "notice": 0.12}}
    assert _judge(kind="product", core_product=0.05, core_notice=0.9, **clear, opinions={"core": _op()})[0] == "rewrite"
    _, _, meta = pipeline.assemble(_probs(4, kind="news", **mixed), verdict.NO_RULES, None, 4)
    assert [k for k, _ in meta["kinds"]] == ["news", "product"]


def test_flatten_keeps_choice_probabilities():
    flat = verdict.flatten({"kind": {"type": "choice", "choice": "news", "probabilities": {"news": 0.9, "story": 0.1}},
                            "fact_1": {"type": "noul", "noul": 0.8}})
    assert flat == {"kind": "news", "kind_p": {"news": 0.9, "story": 0.1}, "fact_1": 0.8}


def test_long_scripts_get_a_question_per_sentence():
    q = questions.build([{"role": "포인트", "text": f"문장 {i}입니다."} for i in range(16)])
    assert sum(k.startswith("fact_") for k in q) == 16 and sum(k.startswith("new_") for k in q) == 15
    assert len(q) < 1000  # Decisions API가 한 번에 받는 질문 수


def test_thresholds_can_be_swapped_without_calling_a_model():
    probs = _probs(4, fact_3=0.3, clash_3=0.6)
    assert pipeline.assemble(probs, verdict.NO_RULES, None, 4)[0] == "rewrite"
    assert pipeline.assemble(probs, verdict.NO_RULES, None, 4, verdict.DEFAULT._replace(low=0.25))[0] == "human"


def test_extreme_inputs_are_built():
    from eval.cases import extremes
    assert [x["id"] for x in extremes()] == ["X1", "X2", "X3", "X4", "X5"]


def test_every_disagreement_with_the_labels_has_been_reread():
    """판정과 Claude 라벨이 어긋난 대본마다 다시 읽은 기록이 있어야 한다. 저장된 결과가 지금 판정기의 것일 때만 본다."""
    import json

    from eval import cases
    from judge import VERSION

    files = [Path(__file__).resolve().parent.parent / "results" / f"{k}.json" for k in ("real", "held", "held2")]
    if not all(f.exists() for f in files) or cases.ADJUDICATION.get("version") != VERSION:
        pytest.skip("저장된 결과가 없거나 판정기가 바뀌었다")
    results = {i: r for f in files for i, r in json.loads(f.read_text(encoding="utf-8")).items()}
    differ = {i for i, r in results.items() if (cases.FIRST_PASS[i]["label"] == "통과") != (r["verdict"] == "pass")}
    assert differ == set(cases.ADJUDICATION["cases"])
    for c in cases.ADJUDICATION["cases"].values():
        assert c["kind"] in cases.ADJUDICATION["kinds"] and c["final"] in ("통과", "보류") and c["note"]


def test_every_collected_script_has_a_label():
    from eval import cases

    for i in [*cases.REAL, *cases.HELD, *cases.HELD2]:
        assert cases.FIRST_PASS[i]["label"] in ("통과", "보류") and cases.FIRST_PASS[i]["labeled"]


def test_a_public_deployment_does_not_wait_for_the_free_quota(monkeypatch):
    from judge import gemini

    slept = []
    monkeypatch.setattr(gemini.time, "sleep", slept.append)
    monkeypatch.setattr(gemini, "MAX_WAIT", 8)
    with pytest.raises(gemini.GeminiError) as e:
        gemini._wait(30, "gemini-decision-2")
    assert e.value.kind == "busy" and not slept
    gemini._wait(3, "gemini-decision-2")
    monkeypatch.setattr(gemini, "MAX_WAIT", 0)  # 내 컴퓨터에서는 기다린다
    gemini._wait(30, "gemini-decision-2")
    assert slept == [3, 30]
