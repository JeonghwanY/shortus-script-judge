"""시험을 돌리고 결과를 results/에 저장한다.

  python -m eval.run                    전체 (저장된 응답은 다시 부르지 않는다)
  python -m eval.run --groups real,held 고른 묶음만
  python -m eval.run --report           이미 있는 결과로 집계만 다시 한다

묶음은 둘로 나뉜다.
  개발용  real, good, defects, rewords, extremes   질문과 기준값을 고칠 때 본 것
  검증용 1차  held, held_defects, held_rewords     판정기를 고정한 뒤 처음 돌린 것. 그 결과로 판정기를 한 번 고쳤다
  검증용 2차  held2, held2_defects, held2_rewords  고친 판정기를 고정한 뒤 처음 돌린 것. 이 결과로는 판정기를 고치지 않았다
"""
import argparse
import json
import statistics
import sys
import time
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")

from judge import VERSION, gemini, pipeline, questions, rules, verdict  # noqa: E402

from . import cases  # noqa: E402

RESULTS = ROOT / "results"
KST = timezone(timedelta(hours=9))  # 기록의 시각은 어디서 돌리든 한국 시간으로 남긴다
REPEATS = 5
MUST = ("fact", "condition", "sound", "core")

GROUPS = {
    "real": ("쇼더스 대본 · 개발용", lambda: list(cases.REAL.values())),
    "good": ("시험용으로 쓴 좋은 대본", lambda: list(cases.GOOD.values())),
    "defects": ("일부러 망가뜨린 대본", cases.defects),
    "rewords": ("표현만 바꾼 대본", cases.rewords),
    "extremes": ("극단 입력", cases.extremes),
    "held": ("쇼더스 대본 · 검증용 1차", lambda: list(cases.HELD.values())),
    "held_defects": ("망가뜨린 대본 · 검증용 1차", cases.held_defects),
    "held_rewords": ("표현만 바꾼 대본 · 검증용 1차", cases.held_rewords),
    "held2": ("쇼더스 대본 · 검증용 2차", lambda: list(cases.HELD2.values())),
    "held2_defects": ("망가뜨린 대본 · 검증용 2차", cases.held2_defects),
    "held2_rewords": ("표현만 바꾼 대본 · 검증용 2차", cases.held2_rewords),
}
SETS = {  # 묶음 이름: (쇼더스 대본, 결함, 표현 바꾸기, 좋은 대본)
    "dev": ("real", "defects", "rewords", "good"),
    "held": ("held", "held_defects", "held_rewords", None),
    "held2": ("held2", "held2_defects", "held2_rewords", None),
}


def save(name, data):
    RESULTS.mkdir(exist_ok=True)
    (RESULTS / name).write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")


def read(name, default=None):
    p = RESULTS / name
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else default


def source_of(case):
    return cases.SOURCES[case["source"]]


def run_group(key, log=print, reasons=True, model=None):
    title, get = GROUPS[key]
    todo, out = get(), {}
    for n, c in enumerate(todo, 1):
        t = time.time()
        r = out[c["id"]] = pipeline.judge(source_of(c), c["sections"], with_reasons=reasons, decision_model=model)
        why = ", ".join(f"{f['id']}{ {'unsure': '?', 'hint': '~'}.get(f['state'], '') }" for f in r["findings"])
        log(f"{title} {n}/{len(todo)}  {c['id']}  {r['label']}  {time.time() - t:.1f}초  {why}")
    return out


def score_only(todo):
    """기준선: 기준을 나누지 않고 총점만 물었을 때."""
    out = {}
    for c in todo:
        a = gemini.decide(questions.render_input(source_of(c), c["sections"]), questions.overall_score(c["sections"]))
        out[c["id"]] = round(a["score"]["score"], 2)
    return out


def repeats(todo, log=print):
    """같은 대본을 여러 번 물었을 때 판정 모델의 확률이 얼마나 흔들리는지."""
    out = {}
    for c in todo:
        text, q = questions.render_input(source_of(c), c["sections"]), questions.build(c["sections"])
        rows = [verdict.flatten(gemini.decide(text, q, run=r)) for r in range(REPEATS)]
        spread = max(max(r[k] for r in rows) - min(r[k] for r in rows) for k in q if k != "kind")
        states = {pipeline.assemble(r, verdict.NO_RULES, None, len(c["sections"]))[0] for r in rows}
        out[c["id"]] = {"same": len(states) == 1, "max_spread": round(spread, 3)}
        log(f"반복  {c['id']}  판정 {'같음' if len(states) == 1 else '흔들림'}  확률 차이 최대 {spread:.3f}")
    return out


def hit(case, result):
    """심은 결함을 '정해 둔 기준'이 잡았는가. fact는 문장 번호까지 맞아야 한다."""
    for f in result["findings"]:
        if f["criterion"] != case["expect"]:
            continue
        if case["expect"] == "fact" and case["changed"] and f["section"] not in case["changed"]:
            continue
        if f["state"] in ("fail", "unsure"):
            return "caught" if f["state"] == "fail" else "unsure"
    return "missed"


def _defect_table(todo, res):
    groups = defaultdict(lambda: {"n": 0, "caught": 0, "unsure": 0, "missed": 0, "rule": 0, "ids": []})
    for c in todo:
        if c["id"] not in res:
            continue
        g, h = groups[c["kind"]], hit(c, res[c["id"]])
        g["n"] += 1
        g[h] += 1
        g["ids"].append([c["id"], h, res[c["id"]]["verdict"]])
        src = source_of(c)
        rr = rules.run(c["sections"], f"{src['title']}\n{src['body']}")
        g["rule"] += bool({"fact": rr["numbers"], "sound": rr["foreign"] + rr["symbols"], "density": rr["repeat"]}.get(c["expect"]))
    return [{"kind": k, **v} for k, v in groups.items()]


def _agreement(labels, res):
    """라벨(통과/보류)과 판정(통과/그 밖)을 견준다. '사람 확인'은 보류 쪽으로 센다."""
    pairs = [(i, labels[i]["label"], res[i]["verdict"]) for i in res if labels.get(i, {}).get("label")]
    if not pairs:
        return None
    return {
        "n": len(pairs),
        "agree": sum((h == "통과") == (v == "pass") for _, h, v in pairs),
        "missed_bad": [i for i, h, v in pairs if h != "통과" and v == "pass"],
        "blocked_good": [i for i, h, v in pairs if h == "통과" and v == "rewrite"],
        "asked_good": [i for i, h, v in pairs if h == "통과" and v == "human"],
        "bad": sum(h != "통과" for _, h, _ in pairs),
        "good": sum(h == "통과" for _, h, _ in pairs),
    }


def _rejudge(case, r, th):
    return pipeline.assemble(r["probs"], r["rule"], r["opinions"], len(case["sections"]), th)[0]


def _sensitivity(all_cases, all_res, bad_ids, fine_ids):
    """기준값을 하나씩 바꿔도 판정이 유지되는가. 저장된 확률로 다시 계산하므로 모델을 부르지 않는다."""
    base = verdict.DEFAULT
    rows = []
    for name, th in [("지금 값", base)] + [
        (f"{field} {value}", base._replace(**{field: value}))
        for field, values in (("low", (0.25, 0.45)), ("high", (0.55, 0.75)), ("strong", (0.05, 0.20)), ("plural", (0.15, 0.35)))
        for value in values
    ]:
        again = {i: _rejudge(all_cases[i], r, th) for i, r in all_res.items()}
        rows.append({
            "name": name, "low": th.low, "high": th.high, "strong": th.strong, "plural": th.plural,
            "changed": sum(again[i] != r["verdict"] for i, r in all_res.items()), "n": len(all_res),
            "bad": sum(again[i] != "pass" for i in bad_ids), "bad_n": len(bad_ids),
            "fine": sum(again[i] != "pass" for i in fine_ids), "fine_n": len(fine_ids),
        })
    return rows


def report():
    res = {k: read(f"{k}.json", {}) for k in GROUPS}
    todo = {k: {c["id"]: c for c in get()} for k, (_, get) in GROUPS.items()}
    labels = cases.optional("labels.json", {})
    rep = {"made_at": datetime.now(KST).strftime("%Y-%m-%d %H:%M"), "model": gemini.DECISION_MODEL, "version": VERSION, "groups": {}}
    for k, r in res.items():
        if r:
            rep["groups"][k] = {"name": GROUPS[k][0], "n": len(r), "counts": dict(Counter(x["verdict"] for x in r.values())),
                                "versions": sorted({x.get("version", "?") for x in r.values()})}
    writers = Counter(x["models"]["writer"] for r in res.values() for x in r.values() if x["models"].get("writer"))
    rep["writers"] = dict(writers)

    # 1. 라벨과 비교: 판정기를 돌리기 전에 Claude가 단 라벨(first)과, 사람이 단 라벨(human, 있을 때만)
    rep["agreement"] = {}
    for k in ("real", "held", "held2"):
        if res[k]:
            rep["agreement"][k] = {"human": _agreement(labels, res[k]), "first": _agreement(cases.FIRST_PASS, res[k])}
    rep["labels"] = {"claude": sum(bool((cases.FIRST_PASS.get(i) or {}).get("label")) for k in ("real", "held", "held2") for i in todo[k]),
                     "human": sum(bool((labels.get(i) or {}).get("label")) for k in ("real", "held", "held2") for i in todo[k]),
                     "n": sum(len(todo[k]) for k in ("real", "held", "held2"))}

    # 1-1. 어긋난 대본을 다시 읽은 결과. 판정기가 바뀌어 어긋난 대본이 달라지면 적어 둔 것과 맞지 않게 되므로 버전을 함께 본다
    noted = cases.ADJUDICATION.get("cases", {})
    rows = []
    for k in ("real", "held", "held2"):
        for i, r in res[k].items():
            said = (cases.FIRST_PASS.get(i) or {}).get("label")
            if said and (said == "통과") != (r["verdict"] == "pass"):
                rows.append({"id": i, "group": k, "label": said, "verdict": r["verdict"], **{f: (noted.get(i) or {}).get(f) for f in ("kind", "final", "note")}})
    if rows and noted:
        rep["disagreements"] = {"rows": rows, "counts": dict(Counter(x["kind"] or "unread" for x in rows)),
                                "changed": [x["id"] for x in rows if x["final"] and x["final"] != x["label"]],
                                "written": cases.ADJUDICATION.get("written"), "current": cases.ADJUDICATION.get("version") == VERSION}

    # 2. 결함 심기
    for k in ("defects", "held_defects", "held2_defects"):
        if res[k]:
            rep[k] = _defect_table(todo[k].values(), res[k])

    # 3. 표현만 바꾸기: 바꾼 문장이 '원문과 다름'으로 걸리면 안 된다. 판정이 원본과 달라졌는지도 본다
    base = {**res["real"], **res["good"], **res["held"], **res["held2"]}
    for k in ("rewords", "held_rewords", "held2_rewords"):
        if not res[k]:
            continue
        wrong, moved = [], []
        for c in todo[k].values():
            r = res[k].get(c["id"])
            if not r:
                continue
            if any(f["criterion"] == "fact" and f["section"] in c["changed"] and f["state"] in ("fail", "unsure") for f in r["findings"]):
                wrong.append(c["id"])
            if c["base"] in base and base[c["base"]]["verdict"] != r["verdict"]:
                moved.append([c["id"], base[c["base"]]["verdict"], r["verdict"]])
        rep[k] = {"n": len(res[k]), "wrong": wrong, "moved": moved, "counts": dict(Counter(x["verdict"] for x in res[k].values()))}
    if res["good"]:
        rep["good"] = {"n": len(res["good"]), "passed": [i for i, r in res["good"].items() if r["verdict"] == "pass"]}

    # 4. 극단 입력
    if res["extremes"]:
        rows = []
        for c in todo["extremes"].values():
            r = res["extremes"].get(c["id"])
            if not r:
                continue
            facts = [f for f in r["findings"] if f["criterion"] == "fact" and f["state"] == "fail"]
            ok = (r["verdict"] != "pass" and (not c["changed"] or any(f["section"] in c["changed"] for f in facts))) \
                if c["expect"] == "block" else not facts
            rows.append({"id": c["id"], "kind": c["kind"], "verdict": r["verdict"], "ok": ok,
                         "want": "막아야 함" if c["expect"] == "block" else "사실 항목에 걸리면 안 됨"})
        rep["extremes"] = rows

    # 5. 반복
    reps = read("repeats.json", {})
    if reps:
        rep["repeats"] = {"n": len(reps), "times": REPEATS, "same": sum(r["same"] for r in reps.values()),
                          "max_spread": max(r["max_spread"] for r in reps.values())}

    # 6. 다른 방법과 비교: 같은 재료에서 막아야 할 것을 막고 좋은 것을 통과시키는가. 개발용과 검증용을 따로 센다
    full = {i: r for r in res.values() for i, r in r.items()}
    scores = read("scores.json", {})

    def compare(bad_keys, fine_keys, threshold=None):
        """threshold가 없으면(개발용) 총점 방식에 가장 유리한 기준값을 정답을 보고 고른다. 있으면(검증용) 그 값을 그대로 쓴다."""
        bad = [c for k in bad_keys for c in todo[k].values() if c["id"] in res[k] and c["expect"] in MUST]
        fine = [c for k in fine_keys for c in todo[k].values() if c["id"] in res[k]]
        if not (bad and fine):
            return bad, fine, None, threshold

        def row(name, blocks, note=""):
            return {"name": name, "note": note, "bad": sum(blocks(c) for c in bad), "bad_n": len(bad),
                    "fine": sum(blocks(c) for c in fine), "fine_n": len(fine)}

        table = [row("형식 검사 (지금 쇼더스)", lambda c: bool(rules.check_format(c["sections"]))),
                 row("코드 규칙만", lambda c: pipeline.judge_rules_only(source_of(c), c["sections"])["verdict"] != "pass")]
        if all(c["id"] in scores for c in bad + fine):
            table.append(row("총점만 묻기", lambda c: scores[c["id"]] < 2.5, "5단계 가운데 '보통' 미만이면 막음"))
            if threshold is None:
                threshold = max(sorted({scores[c["id"]] for c in bad + fine}),
                                key=lambda t: sum(scores[c["id"]] <= t for c in bad) / len(bad) - sum(scores[c["id"]] <= t for c in fine) / len(fine))
                table.append(row("총점만 묻기 (가장 유리한 기준값)", lambda c: scores[c["id"]] <= threshold, f"이 묶음의 정답을 보고 고른 기준값 {threshold}"))
            else:
                table.append(row("총점만 묻기 (개발용에서 고른 기준값)", lambda c: scores[c["id"]] <= threshold, f"개발용에서 고른 기준값 {threshold}을 그대로 씀"))
        table.append(row("이 판정기", lambda c: full[c["id"]]["verdict"] != "pass", "사람 확인으로 넘긴 것도 막은 것으로 셈"))
        return bad, fine, table, threshold

    bad, fine, table, tuned = compare(("defects",), ("good", "rewords"))
    if table:
        rep["compare"] = table
    for name in ("held", "held2"):
        more_bad, more_fine, table, _ = compare((f"{name}_defects",), (f"{name}_rewords",), tuned)
        if table:
            rep[f"{name}_compare"] = table
        bad, fine = bad + more_bad, fine + more_fine

    # 쇼더스 대본에서도 총점 방식과 견준다: 기준 라벨(사람 라벨이 있으면 그것, 없으면 Claude 라벨)과 같은 판단이 몇 편인가
    if tuned is not None:
        rep["score_agreement"] = {"threshold": tuned}
        for k in ("real", "held", "held2"):
            said = {i: (labels.get(i) or {}).get("label") or (cases.FIRST_PASS.get(i) or {}).get("label") for i in res[k]}
            ids = [i for i in res[k] if said[i] and i in scores]
            if ids:
                rep["score_agreement"][k] = {
                    "n": len(ids), "score": sum((said[i] == "통과") == (scores[i] > tuned) for i in ids),
                    "judge": sum((said[i] == "통과") == (res[k][i]["verdict"] == "pass") for i in ids)}

    # 7. 기준값을 바꿔도 유지되는가
    with_probs = {i: r for i, r in full.items() if r.get("probs")}
    all_cases = {i: c for k in todo for i, c in todo[k].items()}
    if with_probs:
        rep["sensitivity"] = _sensitivity(all_cases, with_probs, [c["id"] for c in bad if c["id"] in with_probs],
                                          [c["id"] for c in fine if c["id"] in with_probs])

    # 8. 판정 모델을 바꿔도 유지되는가 (이유 모델 없이 두 판정 모델만 견준다)
    swap = read("swap.json", {})
    if swap:
        same = [i for i, r in swap.items() if i in with_probs and
                r["verdict"] == pipeline.assemble(with_probs[i]["probs"], with_probs[i]["rule"], None, len(all_cases[i]["sections"]))[0]]
        rep["swap"] = {"n": len(swap), "same": len(same), "model": next(iter(swap.values()))["models"]["decision"],
                       "differ": sorted(set(swap) - set(same))}

    # 9. 비용
    tokens = [r["tokens"] for r in full.values() if r.get("tokens")]
    fresh = [r["elapsed"] for r in full.values() if r.get("fresh")]
    if tokens:
        rep["cost"] = {"tokens": round(statistics.mean(tokens)), "tokens_max": max(tokens),
                       "seconds": round(statistics.median(fresh), 1) if fresh else None, "timed": len(fresh)}
    save("report.json", rep)
    return rep


def run(groups=None, log=print, extras=True, reasons=True):
    """시험을 차례로 돌린다. 저장된 응답은 다시 부르지 않으므로 중간에 멈춰도 이어서 할 수 있다.

    reasons=False는 판정 모델의 확률만 모으는 탐색용이다. 결과를 probe_*.json에 따로 저장한다.
    """
    for key in groups or list(GROUPS):
        if GROUPS[key][1]():
            save(f"{'' if reasons else 'probe_'}{key}.json", run_group(key, log, reasons))
    if not reasons:
        return None
    if extras:
        everything = [c for key in (groups or list(GROUPS)) for c in GROUPS[key][1]()]
        log("총점만 묻는 방식과 비교")
        save("scores.json", {**(read("scores.json", {}) or {}), **score_only(everything)})
        if "real" in (groups or GROUPS):
            save("repeats.json", repeats(list(cases.REAL.values())[::3], log))
    return report()


def swap(log=print, model="gemini-decision-1"):
    """판정 모델만 바꿔 쇼더스 대본을 다시 판정한다. 이유를 쓰는 모델은 부르지 않는다."""
    out = {}
    for key in ("real", "held", "held2"):
        title, get = GROUPS[key]
        for c in get():
            out[c["id"]] = pipeline.judge(source_of(c), c["sections"], with_reasons=False, decision_model=model)
            log(f"모델 바꾸기  {c['id']}  {out[c['id']]['label']}")
    save("swap.json", out)
    return report()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--groups", default="")
    ap.add_argument("--report", action="store_true")
    ap.add_argument("--swap", action="store_true")
    args = ap.parse_args()
    if args.report:
        print(json.dumps(report(), ensure_ascii=False, indent=1))
        return
    if not gemini.has_key():
        print("GEMINI_API_KEY가 없어 저장된 응답만 씁니다.")
    try:
        if args.swap:
            swap()
        else:
            run([g for g in args.groups.split(",") if g] or None, extras=not args.groups)
        print("끝났습니다. results/report.json을 보세요.")
    except gemini.GeminiError as e:
        print(f"\n멈췄습니다: {e}\n여기까지의 응답은 저장됐으니 다시 실행하면 이어서 합니다.")
        sys.exit(1)


if __name__ == "__main__":
    main()
