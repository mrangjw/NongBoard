"""경매 원천(katOrigin 주 단위 파일)을 일별 패널로 접는다.

  python3 scripts/build_daily_panel.py <원천 폴더> [품목] [시장코드]

원천 폴더 = 주 단위 JSON({"rows": [...]}) 파일들. 새벽장 수집기(collect_origin.py)가 만든 형식.

교정 규칙 (전부 실측 근거가 있다)
  - 날짜는 낙찰일 scsbd_dt. 비어 있으면 정산일-1 (실측상 95% 가 D-1).
  - 수입·비경매 제외.
  - 물량은 unit_tot_qty, 없으면 qty × unit_qty. 금액은 totprc.
  - 휴장일은 행이 없을 뿐 0 을 넣지 않는다(평년이 눌리지 않게).
"""
import datetime as dt
import glob
import gzip
import json
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from nongboard import auction, catalog, regions  # noqa: E402

OUT = Path(__file__).resolve().parent.parent / "data" / "panel"
TOP_COUNTIES = 10


def bid_date(r: dict) -> str | None:
    if r.get("scsbd_dt"):
        return r["scsbd_dt"][:10]
    if r.get("trd_clcln_ymd"):
        return (dt.date.fromisoformat(r["trd_clcln_ymd"]) - dt.timedelta(days=1)).isoformat()
    return None


def row_kg(r: dict) -> float:
    return float(r.get("unit_tot_qty") or 0) or auction.kg(r)


def build(src: str, item: str, market: str) -> dict:
    days: dict[str, dict] = defaultdict(lambda: {
        "kg": 0.0, "amt": 0.0, "lots": 0,
        "variety": defaultdict(float), "province": defaultdict(float), "county": defaultdict(float)})
    raw = kept = estimated = 0
    for f in sorted(glob.glob(f"{src}/*.json")):
        for r in json.load(open(f, encoding="utf-8"))["rows"]:
            raw += 1
            if r.get("trd_se") != "경매" or not auction.is_domestic(r):
                continue
            d, q = bid_date(r), row_kg(r)
            if not d or q <= 0:
                continue
            kept += 1
            estimated += not r.get("scsbd_dt")
            c = days[d]
            c["kg"] += q
            c["amt"] += float(r.get("totprc") or 0) or auction.amount(r)
            c["lots"] += 1
            c["variety"][r.get("gds_sclsf_nm") or "(미상)"] += q
            c["province"][regions.province(r.get("plor_nm"))] += q
            c["county"][regions.county(r.get("plor_nm"))] += q

    out = {}
    for d, c in sorted(days.items()):
        counties = sorted(c["county"].items(), key=lambda x: -x[1])[:TOP_COUNTIES]
        out[d] = {
            "kg": round(c["kg"]), "amt": round(c["amt"]), "lots": c["lots"],
            "variety": {k: round(v) for k, v in sorted(c["variety"].items(), key=lambda x: -x[1])},
            "province": {k: round(v) for k, v in sorted(c["province"].items(), key=lambda x: -x[1])},
            "county": {k: round(v) for k, v in counties},
        }
    meta = {"item": item, "market": market, "rows_raw": raw, "rows_kept": kept,
            "bid_date_estimated": estimated, "days": len(out),
            "first": min(out), "last": max(out),
            "built_at": dt.datetime.now().isoformat(timespec="seconds")}
    return {"meta": meta, "days": out}


def write(src: str, item: str, market: str) -> None:
    panel = build(src, item, market)
    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / f"{item}_{market}_daily.json.gz"
    with gzip.open(path, "wt", encoding="utf-8") as f:
        json.dump(panel, f, ensure_ascii=False, separators=(",", ":"))
    m = panel["meta"]
    print(f"{item}: {m['days']}일 {m['first']}~{m['last']} → {path.name} ({path.stat().st_size / 1e6:.1f}MB)")


if __name__ == "__main__":
    # python3 scripts/build_daily_panel.py --all <원천 루트>   — 루트 아래 <경매 품목명>_<시장>/ 폴더를 품목표대로 전부
    if sys.argv[1] == "--all":
        root, market = Path(sys.argv[2]), "110001"
        for it in catalog.ITEMS:
            src = root / f"{it.auction_name}_{market}"
            if not src.is_dir() or not any(src.glob("*.json")):
                print(f"{it.name}: 원천 없음 — 건너뜀")
                continue
            write(str(src), it.name, market)
    else:
        item = catalog.canonical(sys.argv[2]) if len(sys.argv) > 2 else "배추"
        write(sys.argv[1], item, sys.argv[3] if len(sys.argv) > 3 else "110001")
