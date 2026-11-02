"""KAMIS 기준선 — 도매(중도매인 판매가)·소매 가격과 1개월 전·1년 전·평년.

실측으로 알아낸 것:
  - KAMIS 「도매가격」은 경락가가 아니라 중도매인이 소매상·실수요자에게 파는 가격이다.
  - kg 환산 옵션(p_convert_kg_yn=Y)은 칸마다 적용이 다르다. 2026-10-23 응답에선 평년만
    원래 단위로 남았고, 10/13엔 1개월 전이 남았다. 그래서 옵션을 쓰지 않고 단위 문자열에서
    kg 을 직접 계산한다.
  - 1개월 전·1년 전·평년은 5일 이동평균이고 당일은 그날 값이다(KAMIS 안내).
  - 조사 전에는 「당일」 칸에 전일 값이 들어온다. 당일 == 1일전이면 표시한다.
  - 주말은 빈 응답, 공휴일은 품목은 오고 가격만 빈 값이다. 최근 영업일을 거슬러 찾는다.
"""
import datetime as dt
import json
import re
import time
import urllib.parse
from dataclasses import dataclass, field
from pathlib import Path

from . import catalog, config, http

BASE = "https://www.kamis.or.kr/service/price/xml.do"
CACHE = config.ROOT / "data" / "cache" / "kamis"
WHOLESALE, RETAIL = "02", "01"
ITEMS = catalog.NAMES
PIECE_WORDS = ("포기", "개", "통", "단", "송이")
FOREIGN = ("수입", "중국", "인도", "페루", "호주", "미국")  # 국산 경매와 비교하므로 국산 품종을 먼저 고른다
LABELS = ("당일", "1일전", "1주일전", "2주일전", "1개월전", "1년전", "평년")
MOVING_AVG = {"1개월전", "1년전", "평년"}


def to_int(s: str | None) -> int | None:
    s = (s or "").replace(",", "").strip()
    return int(s) if s.isdigit() else None


def unit_kg(unit: str) -> float | None:
    """'10kg(그물망 3포기)' → 10.0, '500g' → 0.5, '1포기' → None"""
    m = re.search(r"(\d+(?:\.\d+)?)\s*(kg|g)\b", unit or "", re.I)
    if not m:
        return None
    v = float(m.group(1))
    return v if m.group(2).lower() == "kg" else v / 1000


def unit_pieces(unit: str) -> tuple[float, str] | None:
    """'10개' → (10, '개'), '1포기' → (1, '포기'). 무게 단위('10kg(그물망 3포기)')면 None."""
    if unit_kg(unit) is not None:
        return None
    m = re.fullmatch(r"\s*(\d+(?:\.\d+)?)?\s*(포기|개|통|단|송이)\s*", unit or "")
    return (float(m.group(1) or 1), m.group(2)) if m else None


def _fetch(regday: dt.date, cls: str, category: str, use_cache: bool = True) -> list[dict]:
    path = CACHE / f"{category}_{cls}_{regday}.json"
    if use_cache and path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    params = {
        "action": "dailyPriceByCategoryList",
        "p_product_cls_code": cls,
        "p_country_code": "1101",
        "p_regday": regday.isoformat(),
        "p_convert_kg_yn": "N",
        # 부류코드 파라미터명은 문서마다 다르게 적혀 있어 둘 다 보낸다
        "p_item_category_code": category,
        "p_itemcategorycode": category,
        "p_cert_key": config.require("KAMIS_CERT_KEY"),
        "p_cert_id": config.require("KAMIS_CERT_ID"),
        "p_returntype": "json",
    }
    data = http.get_json(f"{BASE}?{urllib.parse.urlencode(params)}", timeout=40).get("data")
    # 값이 없는 날은 data 가 ["001"] 같은 오류 코드 목록으로 온다
    rows = data.get("item", []) if isinstance(data, dict) else (data or [])
    rows = [r for r in rows if isinstance(r, dict)] if isinstance(rows, list) else []
    if regday < dt.date.today():  # 오늘 값은 조사 중에 바뀌므로 캐시하지 않는다
        CACHE.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(rows, ensure_ascii=False), encoding="utf-8")
    return rows


@dataclass
class Entry:
    item: str
    kind: str
    rank: str
    unit: str
    unit_kg: float | None
    date_label: str
    prices: dict[str, int | None] = field(default_factory=dict)

    def per_kg(self, label: str) -> float | None:
        p = self.prices.get(label)
        return p / self.unit_kg if p is not None and self.unit_kg else None

    @property
    def piece(self) -> str | None:
        """낱개 단위 이름(포기·개…). 무게 단위면 None."""
        hit = unit_pieces(self.unit)
        return catalog.whole_piece(self.item) if hit and hit[1] == "통" else hit[1] if hit else None

    @property
    def unit_pieces_n(self) -> float:
        hit = unit_pieces(self.unit)
        return hit[0] if hit else 1

    def per_piece(self, label: str) -> float | None:
        """낱개 하나 값. KAMIS 소매 '10개' 단위는 10으로 나눈다."""
        p, hit = self.prices.get(label), unit_pieces(self.unit)
        return p / hit[0] if p is not None and hit else None

    @property
    def today_equals_prev(self) -> bool:
        return self.prices.get("당일") is not None and self.prices.get("당일") == self.prices.get("1일전")


def parse(rows: list[dict], item: str) -> list[Entry]:
    out = []
    item = catalog.canonical(item)
    name = catalog.get(item).kamis_name
    for r in rows:
        if r.get("item_name") != name:
            continue
        prices = {LABELS[i]: to_int(r.get(f"dpr{i + 1}")) for i in range(len(LABELS))}
        if prices["당일"] is None:  # 공휴일·미조사
            continue
        kind = r.get("kind_name") or ""
        # '여름(고랭지)(10kg(그물망 3포기))' 처럼 끝에 단위가 붙어 온다 — 품종 괄호는 남긴다
        for suffix in (f"({r.get('unit')})", "(1kg)"):
            kind = kind.removesuffix(suffix)
        out.append(Entry(
            item=item,
            kind=kind.strip(),
            rank=r.get("rank") or "",
            unit=r.get("unit") or "",
            unit_kg=unit_kg(r.get("unit") or ""),
            date_label=re.sub(r"^당일\s*", "", r.get("day1") or "").strip("() "),
            prices=prices,
        ))
    return out


def kind_matches(kind: str, hint: str | None) -> bool:
    """'가을' ↔ '가을(김장)배추', '여름(고랭지)' ↔ '고랭지' 처럼 이름 조각이 겹치면 같은 품종으로 본다."""
    if not hint:
        return False
    parts = [x for x in re.split(r"[()\s]+", kind) if x]
    return any(x in hint for x in parts) or hint in kind


def select(entries: list[Entry], hint: str | None) -> list[Entry]:
    """같은 날 품종이 여럿이면(가을배추 공시 시작 등) hint 에 맞는 품종만. 없으면 첫 품종."""
    if not entries:
        return []
    kinds = list(dict.fromkeys(e.kind for e in entries))
    domestic = [k for k in kinds if not any(f in k for f in FOREIGN)] or kinds
    chosen = next((k for k in domestic if kind_matches(k, hint)), domestic[0])
    return [e for e in entries if e.kind == chosen]


def rank_span(entries: list[Entry]) -> str:
    """범위 이름. 보통 「중품~상품」, 감귤처럼 다른 등급 이름이면 그 이름들."""
    ranks = list(dict.fromkeys(e.rank for e in entries))
    if {"중품", "상품"} & set(ranks):
        return "중품~상품"
    return "~".join(reversed(ranks)) if ranks else ""


def top(entries: list[Entry]) -> Entry | None:
    return next((e for e in entries if e.rank == "상품"), entries[0] if entries else None)


@dataclass
class Baseline:
    regday: dt.date
    wholesale: list[Entry]
    retail: list[Entry]


def baseline(item: str, today: dt.date | None = None, lookback: int = 7, pause: float = 0.3) -> Baseline | None:
    """가장 최근에 가격이 있는 날의 도매·소매 기준선."""
    category = catalog.get(item).category
    day = today or dt.date.today()
    if not (config.get("KAMIS_CERT_KEY") and config.get("KAMIS_CERT_ID")):
        return cached_baseline(item)
    for _ in range(lookback):
        try:
            wholesale = parse(_fetch(day, WHOLESALE, category), item)
            if wholesale:
                time.sleep(pause)
                return Baseline(day, wholesale, parse(_fetch(day, RETAIL, category), item))
        except (OSError, ValueError):  # KAMIS 가 응답하지 않거나 HTML 을 주면 저장해 둔 전날 값으로 내려간다
            pass
        day -= dt.timedelta(days=1)
        time.sleep(pause)
    return cached_baseline(item)


def cached_baseline(item: str) -> Baseline | None:
    """KAMIS 에 닿지 않는 환경(부트캠프 플랫폼)에서는 저장해 둔 가장 최근 조사일 값을 쓴다.
    Baseline.regday 에 그 날짜가 들어가 화면·답변에 조사일로 표시된다."""
    category = catalog.get(item).category
    for path in sorted(CACHE.glob(f"{category}_{WHOLESALE}_*.json"), reverse=True):
        day = dt.date.fromisoformat(path.stem.rsplit("_", 1)[1])
        wholesale = parse(json.loads(path.read_text(encoding="utf-8")), item)
        if wholesale:
            retail = CACHE / f"{category}_{RETAIL}_{day}.json"
            rows = json.loads(retail.read_text(encoding="utf-8")) if retail.exists() else []
            return Baseline(day, wholesale, parse(rows, item))
    return None
