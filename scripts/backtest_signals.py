"""과거 영업일에 신호 규칙을 적용해 얼마나 자주 울리는지 잰다.

  python3 scripts/backtest_signals.py [품목] [시작일] [종료일]

각 날짜를 「어젯밤」으로 보고, 그 날보다 앞선 연도들만으로 평소 범위를 만든다.
알림은 최근 3영업일에 없던 상태가 나타난 날만 센다.
"""
import datetime as dt
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from nongboard import normal, signals  # noqa: E402


def run(item: str, start: str, end: str) -> None:
    days = normal.load(item)
    judged = alert_days = abnormal_days = 0
    kinds = Counter()
    examples = []
    recent: list = []
    for d in (x for x in sorted(days) if start <= x <= end):
        day = dt.date.fromisoformat(d)
        groups = normal.comparable_days(days, day)
        pool = [x["kg"] for v in groups.values() for x in v]
        if not pool or days[d]["kg"] < min(pool) * 0.5:  # 경매가 안 열린 날의 잔여분
            continue
        judged += 1
        rep = signals.evaluate(days[d], day, days, recent)
        recent = (recent + [rep.states])[-signals.RECENT:]
        abnormal_days += bool(rep.alerts or rep.ongoing)
        if rep.alerts:
            alert_days += 1
            kinds.update(s.kind for s in rep.alerts)
            if len(examples) < 6:
                examples.append((d, [signals.describe(s) for s in rep.alerts]))
    print(f"{item} {start} ~ {end}: 영업일 {judged}일")
    print(f"  평소 아닌 상태가 하나라도 있던 날 {abnormal_days}일 ({abnormal_days / judged * 100:.0f}%)")
    print(f"  새 알림이 뜬 날 {alert_days}일 ({alert_days / judged * 100:.0f}%)")
    for k, v in kinds.most_common():
        print(f"    {k:<9}{v:>4}회")
    for d, msgs in examples:
        print(f"  예) {d}: " + " / ".join(msgs))


if __name__ == "__main__":
    a = sys.argv[1:] + [None] * 3
    run(a[0] or "배추", a[1] or "2025-01-01", a[2] or "2025-12-31")
