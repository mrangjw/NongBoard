"""경매 원천(katOrigin 주 단위 파일)을 일별 패널로 처음 만든다. 그 뒤 갱신은 scripts/update_panels.py.

  python3 scripts/build_daily_panel.py <원천 폴더> [품목] [시장코드]
  python3 scripts/build_daily_panel.py --all <원천 루트>   — 루트 아래 <경매 품목명>_<시장>/ 를 품목표대로 전부

원천 폴더 = 주 단위 JSON({"rows": [...]}) 파일들. 새벽장 수집기(collect_origin.py)가 만든 형식.
접는 규칙은 nongboard/panel.py.
"""
import glob
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from nongboard import catalog, panel  # noqa: E402


def rows(src: str):
    for f in sorted(glob.glob(f"{src}/*.json")):
        yield from json.load(open(f, encoding="utf-8"))["rows"]


def build(src: str, item: str, market: str) -> None:
    days, stats = panel.fold(rows(src))
    m = panel.write(item, days, market, **stats)
    print(f"{m['item']}: {m['days']}일 {m['first']}~{m['last']} (원본 {m['rows_raw']:,}행 중 {m['rows_kept']:,}행)")


if __name__ == "__main__":
    if sys.argv[1] == "--all":
        root, market = Path(sys.argv[2]), "110001"
        for it in catalog.ITEMS:
            src = root / f"{it.auction_name}_{market}"
            if not src.is_dir() or not any(src.glob("*.json")):
                print(f"{it.name}: 원천 없음 — 건너뜀")
                continue
            build(str(src), it.name, market)
    else:
        item = catalog.canonical(sys.argv[2]) if len(sys.argv) > 2 else "배추"
        build(sys.argv[1], item, sys.argv[3] if len(sys.argv) > 3 else "110001")
