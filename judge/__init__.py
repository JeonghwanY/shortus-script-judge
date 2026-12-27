"""대본 판정 엔진.

VERSION은 판정에 영향을 주는 코드(질문, 기준값, 규칙)의 지문이다.
시험 결과마다 함께 저장해서, 어떤 결과가 어떤 판정기로 나온 것인지 뒤섞이지 않게 한다.
"""
import hashlib
from pathlib import Path

_FILES = ("questions.py", "verdict.py", "rules.py", "numbers.py", "explain.py")


def _version():
    h = hashlib.sha256()
    for name in _FILES:
        h.update((Path(__file__).parent / name).read_bytes())
    return h.hexdigest()[:8]


VERSION = _version()
