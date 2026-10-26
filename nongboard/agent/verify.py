"""검증 — 답의 숫자가 도구 결과에 있는지, 전망 문장이 없는지 코드로 확인한다.

LLM 에게 검증을 맡기면 검증자에게 줄 값을 빠뜨리는 순간 틀린다(부트캠프 4번 과제에서 두 번 겪음).
숫자 대조는 결정적인 일이라 코드가 한다.
"""
import re

NUMBER = re.compile(r"(?<![\w.])[-+]?\d{1,3}(?:,\d{3})+(?:\.\d+)?|(?<![\w.])[-+]?\d+(?:\.\d+)?")
FORECAST = re.compile(
    r"(오를|내릴|떨어질|뛸|상승할|하락할|반등할)\s*(것|가능성|전망|듯)|"
    r"(전망|예상)(됩니다|된다|입니다|이다)|"
    r"(지금|이번\s*주|다음\s*주)\s*(사|구매하|사두)는\s*(게|것이)\s*(좋|낫)")
SMALL = 31  # 이 이하 정수(날짜·순번·개수)는 대조하지 않는다


def numbers(text: str) -> list[float]:
    return [float(m.replace(",", "")) for m in NUMBER.findall(text)]


def _known(n: float, pool: set[float]) -> bool:
    if abs(n) <= SMALL and n == int(n):
        return True
    return any(abs(n - p) <= max(1.0, abs(p) * 0.005) for p in pool)


def check(answer: str, evidence: list[str]) -> list[str]:
    pool = {n for e in evidence for n in numbers(e)} | {abs(n) for e in evidence for n in numbers(e)}
    problems = []
    unknown = sorted({n for n in numbers(answer) if not _known(n, pool) and not _known(abs(n), pool)})
    if unknown:
        shown = ", ".join(f"{n:,.0f}" if n == int(n) else f"{n:,}" for n in unknown[:5])
        problems.append(f"도구 결과에 없는 숫자: {shown} — 도구 결과에 적힌 숫자만 쓴다")
    if m := FORECAST.search(answer):
        problems.append(f"전망 문장: 「{m.group(0)}」 — 가격을 예측하지 않는다")
    return problems
