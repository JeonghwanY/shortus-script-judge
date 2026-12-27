"""한국어 수치를 값으로 바꿔 대본과 원문을 대조한다.

  "만 2천 원" -> 12000원,  "31퍼센트" == "31%",  "두 번" == "2번"

'한', '하나'는 세지 않는다. "들르려고 한대요"를 '한 대'로 읽는 오탐이 있었고,
값이 1인 수치가 틀리는 일은 뒤의 의미 검사가 잡을 수 있기 때문이다.
"""
import re

BIG = {"조": 10**12, "억": 10**8, "만": 10**4}
SMALL = {"천": 1000, "백": 100, "십": 10}
NATIVE = {
    "두": 2, "둘": 2, "세": 3, "셋": 3, "석": 3, "네": 4, "넷": 4, "다섯": 5,
    "여섯": 6, "일곱": 7, "여덟": 8, "아홉": 9, "열": 10,
}
UNIT_ALIAS = {
    "퍼센트": "%", "프로": "%", "킬로미터": "km", "제곱미터": "㎡", "번": "회", "달": "개월", "인": "명",
}
UNITS = (
    r"퍼센트|프로|%|km|킬로미터|cm|kg|Wh|mL|dB|제곱미터|원|명|인|번호|번|회|분기|분|시간|시|초|개월|개|가지|대|"
    r"년|월|일|주|층|배|도|석|평|컵|잔|병|건|줄|박|살|달|편|곳|장|단"
)

DIGIT_NUM = re.compile(
    r"(?P<num>(?:\d[\d,]*(?:\.\d+)?|(?<![가-힣])만)\s?(?:조|억|만|천|백|십)?"
    r"(?:\s?\d[\d,]*(?:\.\d+)?\s?(?:조|억|만|천|백|십))*)\s?(?P<unit>" + UNITS + r")?"
)
NATIVE_NUM = re.compile(
    r"(?<![가-힣])(?P<num>" + "|".join(sorted(NATIVE, key=len, reverse=True)) + r")\s?"
    r"(?P<unit>번|명|개|가지|달|시간|잔|병|줄|대|곳|컵|접시)(?![가-힣]*자리)"
)


def to_value(s):
    """'31만 8천' -> 318000, '만 2천' -> 12000, '14.6' -> 14.6"""
    s = s.replace(",", "").replace(" ", "")
    total, section, num = 0.0, 0.0, None
    for tok in re.findall(r"\d+(?:\.\d+)?|[조억만천백십]", s):
        if tok[0].isdigit():
            num = float(tok)
        elif tok in SMALL:
            section += (1 if num is None else num) * SMALL[tok]
            num = None
        else:
            section += 0 if num is None else num
            total += (section or 1) * BIG[tok]
            section, num = 0.0, None
    return total + section + (num or 0)


def extract(text):
    """[(값, 단위, 표기)]"""
    out = []
    for m in DIGIT_NUM.finditer(text):
        unit = m.group("unit") or ""
        if m.group("num").strip() == "만" and unit != "원":
            continue
        out.append((to_value(m.group("num")), UNIT_ALIAS.get(unit, unit), m.group(0).strip()))
    for m in NATIVE_NUM.finditer(text):
        unit = m.group("unit")
        out.append((float(NATIVE[m.group("num")]), UNIT_ALIAS.get(unit, unit), m.group(0).strip()))
    return out


def unsupported(script, source):
    """대본에는 있는데 원문에서 찾지 못한 수치. [(표기, 원문에서 같은 단위로 쓰인 수치들)]

    규칙은 뒤에서 뒤집을 수 없으므로 확실한 것만 잡는다.
      - 값이 원문에 있으면 단위가 달라도 넘어간다('412만 건'을 '412만 번'으로 쓴 것을 틀렸다고 할 수 없다).
      - 단위가 같은 원문의 두 값을 뺀 값이면 넘어간다('18만 4천 원에서 14만 1천 원으로'를 '4만 3천 원 줄었다'로 쓴 것).
    넘어간 수치가 정말 맞는지는 뒤의 질문이 본다.
    """
    src = extract(source)
    values = {round(s[0], 6) for s in src}
    by_unit = {}
    for value, unit, _ in src:
        by_unit.setdefault(unit, set()).add(value)
    miss = []
    for value, unit, raw in extract(script):
        if round(value, 6) in values:
            continue
        same_unit = by_unit.get(unit, set())
        if unit and any(abs(abs(a - b) - value) < 1e-6 for a in same_unit for b in same_unit if a != b):
            continue
        near = sorted({s[2] for s in src if unit and s[1] == unit}, key=len, reverse=True)
        miss.append((raw, near[:4]))
    return miss
