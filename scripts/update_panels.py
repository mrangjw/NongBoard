"""매일 한 번: 패널이 있는 품목마다 최근 2주 경매 원천을 다시 받아 덮어쓴다.

  python3 scripts/update_panels.py          # 전 품목
  python3 scripts/update_panels.py 배추 사과
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from nongboard import catalog, normal, panel  # noqa: E402

if __name__ == "__main__":
    names = [catalog.canonical(n) for n in sys.argv[1:]] or [n for n in catalog.NAMES if normal.has_panel(n)]
    failed = []
    for name in names:
        try:
            m = panel.update(name)
            print(f"{name}: {m['last']} 까지 ({m['days']}일)")
        except Exception as e:  # 한 품목이 실패해도 나머지는 갱신한다
            failed.append(name)
            print(f"{name}: 실패 {type(e).__name__} {e}")
    sys.exit(1 if failed else 0)
