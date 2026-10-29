"""매일 한 번: ① 정식 패널이 있는 품목은 최근 2주를 다시 받아 덮어쓰고
② 정식 패널이 없는 품목은 2021년부터 이어 받는다(하루 호출 한도에 걸리면 멈추고 다음 날 이어서).

  python3 scripts/update_panels.py          # 전 품목
  python3 scripts/update_panels.py 배추 사과
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from nongboard import catalog, normal, panel  # noqa: E402

if __name__ == "__main__":
    names = [catalog.canonical(n) for n in sys.argv[1:]] or list(catalog.NAMES)
    ready = [n for n in names if normal.has_panel(n)]
    # 이어 받는 중인 품목(작성 중 파일이 있는 것)부터 끝낸다 — 오래 받은 것이 먼저 켜진다
    todo = sorted((n for n in names if n not in ready), key=lambda n: not panel.partial_path(n).exists())
    failed = []
    for name in ready:
        try:
            m = panel.update(name)
            print(f"{name}: {m['last']} 까지 ({m['days']}일)", flush=True)
        except Exception as e:  # 한 품목이 실패해도 나머지는 갱신한다
            failed.append(name)
            print(f"{name}: 갱신 실패 {type(e).__name__} {e}", flush=True)
    for name in todo:
        try:
            m = panel.backfill(name)
            print(f"{name}: 이어 받기 끝 — {m['first']}~{m['last']} ({m['days']}일)", flush=True)
        except panel.QuotaExceeded:
            print(f"{name}: 오늘 호출 한도 — 받은 데까지 저장, 내일 이어서 (남은 품목 {len(todo) - todo.index(name)}개)",
                  flush=True)
            break
        except Exception as e:
            failed.append(name)
            print(f"{name}: 이어 받기 실패 {type(e).__name__} {e}", flush=True)
    sys.exit(1 if failed else 0)
