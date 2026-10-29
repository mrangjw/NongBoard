"""에이전트가 부르는 도구. 기존 기능을 감싸 결과를 텍스트로 돌려준다.

숫자는 전부 도구가 만든다. 에이전트는 도구 결과를 설명만 하고, 검증 노드가 답의 숫자를
도구 결과와 대조한다. 외부 API 결과는 같은 실행 안에서 품목별로 한 번만 받는다.
"""
import time
from dataclasses import dataclass, field

from langchain_core.runnables import RunnableConfig
from langchain_core.tools import BaseTool, tool

from .. import auction, catalog, cli, kamis, newscheck, pricecheck
from ..llm import LLM
from ..memory import PurchaseMemory
from . import rag

TTL = 600  # 초. 경매·KAMIS 조회 결과 재사용 시간


def user_of(config: RunnableConfig | None) -> str:
    """구매 기록 주인. 실행 설정의 user_id, 없으면 대화 thread_id."""
    c = (config or {}).get("configurable", {})
    return c.get("user_id") or c.get("thread_id") or "default"


def unsupported(item: str) -> str | None:
    if catalog.find(item):
        return None
    return f"{item}: 지원하지 않는 품목. 지원 품목 = " + ", ".join(catalog.NAMES)


@dataclass
class Data:
    """품목별 조회 결과 캐시. 테스트에선 fetch 함수를 바꿔 끼운다."""
    fetch_night = staticmethod(lambda item: auction.summarize(auction.fetch(item), item))
    fetch_base = staticmethod(kamis.baseline)
    _cache: dict = field(default_factory=dict)

    def _get(self, key: str, fn, item: str):
        hit = self._cache.get((key, item))
        if hit and time.time() - hit[0] < TTL:
            return hit[1]
        value = fn(item)
        self._cache[(key, item)] = (time.time(), value)
        return value

    def night(self, item: str) -> auction.Summary | None:
        return self._get("night", self.fetch_night, item)

    def base(self, item: str) -> kamis.Baseline | None:
        return self._get("base", self.fetch_base, item)


def build(llm: LLM, store, data: Data | None = None, memory: PurchaseMemory | None = None) -> dict[str, BaseTool]:
    data = data or Data()
    memory = memory if memory is not None else PurchaseMemory()

    @tool
    def auction_last_night(item: str) -> str:
        """가락시장 어젯밤 경매 결과. 물량가중 단가(실제 시세), 건수 단순평균, 거래 규모별·품종별·산지별 분포.
        item 은 품목 기본명(예: 배추)."""
        if msg := unsupported(item):
            return msg
        s = data.night(item)
        return "\n".join(cli.render_auction(s)) if s else f"{item}: 어젯밤 경매 데이터 없음(경매 전이거나 휴장)"

    @tool
    def kamis_baseline(item: str) -> str:
        """KAMIS 공시 가격. 도매(중도매인 판매가)·소매의 당일·1일전·1주일전·2주일전·1개월전·1년전·평년.
        같은 날 여러 품종이 공시되면 모두 나온다. item 은 품목 기본명."""
        if msg := unsupported(item):
            return msg
        b = data.base(item)
        return "\n".join(cli.render_kamis(b)) if b else f"{item}: 최근 7일 안에 KAMIS 가격 없음"

    @tool
    def anomaly_signals(item: str) -> str:
        """어젯밤 경매가 같은 시기·같은 요일 과거 5년과 비교해 평소와 다른지. 반입량·물량가중 단가·주력 품종 비중·주산지.
        새로 생긴 이상만 알림으로 표시하고 나머지는 현황으로 보여준다. item 은 품목 기본명."""
        if msg := unsupported(item):
            return msg
        s = data.night(item)
        return "\n".join(cli.render_signals(s)) if s else f"{item}: 어젯밤 경매 데이터 없음"

    @tool
    def judge_purchase(purchase_text: str, config: RunnableConfig) -> str:
        """사용자가 산 값이 같은 날 시세 대비 어디쯤인지 판정한다. purchase_text 는 사용자가 말한 구매 문장 그대로
        (예: '거래처에서 배추 10kg 한 망을 9,000원에 받았어요'). 판정 결과는 구매 기록에도 남는다."""
        p = pricecheck.extract(llm, purchase_text)
        if msg := unsupported(p.item):
            return msg
        r = pricecheck.judge(p, data.base(p.item), data.night(p.item), memory.for_user(user_of(config)))
        return "\n".join([f"[{r.verdict}]"] + r.lines)

    @tool
    def purchase_history(item: str, config: RunnableConfig) -> str:
        """사용자가 전에 판정받은 구매 기록(날짜·단가·판정). item 은 품목 기본명."""
        records = memory.records(catalog.canonical(item), user_of(config))
        if not records:
            return f"{item}: 구매 기록 없음"
        return "\n".join(f"{r['date']} {r['price']:,}원/{r['basis']} · {r['verdict']}" for r in records[-10:])

    @tool
    def check_news(article_text: str) -> str:
        """기사 문장 속 가격이 소매·도매·경락 중 어느 단계 값인지 가리고 같은 단계 실제 데이터와 대조한다.
        article_text 는 사용자가 준 기사 문장 그대로."""
        checks = []
        for c in [newscheck.resolve_stage(c) for c in newscheck.extract(llm, article_text)]:
            item = newscheck.base_item(c.item)
            if msg := unsupported(item):
                checks.append(newscheck.Check(c, [msg]))
                continue
            checks.append(newscheck.check(c, data.base(item), data.night(item)))
        if not checks:
            return "기사에서 가격 주장을 찾지 못했다"
        return "\n\n".join("\n".join([f"[{c.verdict}]"] + c.lines) for c in checks)

    @tool
    def search_knowledge(query: str) -> str:
        """농산물 가격 지식 검색: 경락가·도매가·소매가의 차이, KAMIS 평년 정의와 주의점, 경매 데이터 읽는 법,
        품종과 계절, 이 서비스가 하지 않는 일(가격 예측) 등."""
        return rag.search(store, query)

    return {t.name: t for t in (auction_last_night, kamis_baseline, anomaly_signals, judge_purchase,
                                purchase_history, check_news, search_knowledge)}
