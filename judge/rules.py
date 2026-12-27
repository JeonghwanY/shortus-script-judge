"""1단계. 코드만으로 확인할 수 있는 검사. 비용이 없고 결과가 항상 같다.

'문제'로 확정하는 것은 수치, 외국 문자, 읽을 수 없는 기호, 반복 네 가지다.
길이와 문장부호는 참고로만 남긴다. 30초 미만을 막으면 수집한 대본 30편 중 24편이 막힌다.
"""
import itertools
import re

from .numbers import unsupported

# 쇼더스가 보여 주는 예상 시간은 글자 수에 정확히 비례한다(대본 30편, 문장 139개에서 오차 0.05초 이내).
SECONDS_PER_CHAR = 1 / 7
TARGET_SECONDS = (30, 45)

FOREIGN = re.compile(r"[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\u0400-\u04ff\u0600-\u06ff\u0e00-\u0e7f]+")
# 나레이션으로 읽을 수 없는 기호. '원문 그대로' 방식에서 문답의 'Q.'나 목록 기호가 대본에 그대로 들어오는 일이 있었다.
SYMBOL = re.compile(r"(?:(?<=\s)|^)[QA]\s?[.:](?=\s|$)|[※▶▷►■□◆◇●○★☆→←↑↓✔✓]|^\s*[-•·]\s")
PARTICLE = re.compile(r"(은|는|이|가|을|를|의|에|에서|으로|로|와|과|도|만|까지|부터|이라|라)$")


def seconds_of(section):
    return section.get("sec") or round(len(section["text"]) * SECONDS_PER_CHAR, 1)


def _bigrams(text):
    t = re.sub(r"[^가-힣0-9A-Za-z]", "", text)
    return {t[i:i + 2] for i in range(len(t) - 1)}


def _words(text):
    words = re.sub(r"[^가-힣0-9A-Za-z ]", "", text).split()
    return {PARTICLE.sub("", w) if len(w) > 2 else w for w in words}


def _containment(a, b):
    return len(a & b) / max(1, min(len(a), len(b)))


def check_format(sections):
    """쇼더스가 대본 확정 전에 보는 것과 같은 형식 검사. 비교 기준선으로도 쓴다."""
    problems = []
    if any(not 5 <= len(s["text"]) <= 300 for s in sections):
        problems.append("5~300자를 벗어난 문장이 있습니다")
    if not sections or sections[0].get("role") != "훅":
        problems.append("첫 문장이 훅이 아닙니다")
    if sum(seconds_of(s) for s in sections) > 100:
        problems.append("나레이션이 100초를 넘습니다")
    return problems


def check_numbers(sections, source_text):
    out = []
    for i, s in enumerate(sections, 1):
        for raw, near in unsupported(s["text"], source_text):
            hint = f" 원문에서 단위가 같은 값: {', '.join(near)}" if near else ""
            out.append({"section": i, "quote": raw, "reason": f"원문에 없는 값입니다.{hint}"})
    return out


def check_foreign(sections, source_text):
    out = []
    for i, s in enumerate(sections, 1):
        for m in FOREIGN.finditer(s["text"]):
            if m.group(0) not in source_text:
                out.append({"section": i, "quote": m.group(0), "reason": "원문에 없는 외국 문자가 섞였습니다."})
    return out


def check_symbols(sections):
    out = []
    for i, s in enumerate(sections, 1):
        m = SYMBOL.search(s["text"])
        if m:
            out.append({"section": i, "quote": m.group(0).strip(), "reason": "소리 내어 읽을 수 없는 기호가 문장에 남아 있습니다."})
    return out


def check_repeat(sections):
    """두 문장이 거의 같은 말인지 글자 단위와 낱말 단위로 함께 본다."""
    out = []
    for (i, a), (j, b) in itertools.combinations(enumerate(sections, 1), 2):
        chars = _containment(_bigrams(a["text"]), _bigrams(b["text"]))
        words = _containment(_words(a["text"]), _words(b["text"]))
        if chars >= 0.33 and words >= 0.40:
            out.append({"section": j, "quote": b["text"], "reason": f"{i}번 문장과 거의 같은 말입니다."})
    return out


def check_punctuation(sections):
    return [i for i, s in enumerate(sections, 1) if not re.search(r"[.!?…]['\"”’)]?$", s["text"].strip())]


def run(sections, source_text):
    total = round(sum(seconds_of(s) for s in sections), 1)
    return {
        "format": check_format(sections),
        "numbers": check_numbers(sections, source_text),
        "foreign": check_foreign(sections, source_text),
        "symbols": check_symbols(sections),
        "repeat": check_repeat(sections),
        "no_punctuation": check_punctuation(sections),
        "seconds": total,
        "in_target": TARGET_SECONDS[0] <= total <= TARGET_SECONDS[1],
    }
