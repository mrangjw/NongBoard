"""FastAPI 백엔드.

    uvicorn nongboard.api:app --port 8000

의존(브리핑 함수·LLM·에이전트 그래프)은 create_app 인자로 주입한다. 테스트는 가짜를 넣는다.
에이전트 그래프는 첫 /ask 때 한 번 만든다(지식 인덱스 생성 포함).
"""
from collections.abc import Callable
from dataclasses import asdict

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field


class TextIn(BaseModel):
    text: str = Field(min_length=1, max_length=4000)
    user_id: str = Field(default="default", max_length=100)  # 구매 기록 주인


class AskIn(BaseModel):
    question: str = Field(min_length=1, max_length=4000)
    session_id: str = Field(default="default", max_length=100)  # 대화
    user_id: str | None = Field(default=None, max_length=100)   # 구매 기록 주인. 없으면 session_id


def create_app(brief: Callable[[str], dict] | None = None, llm_factory: Callable | None = None,
               graph_factory: Callable | None = None, memory=None) -> FastAPI:
    app = FastAPI(title="NongBoard")
    cache: dict = {}

    def _llm():
        if "llm" not in cache:
            from . import llm
            cache["llm"] = (llm_factory or llm.default_llm)()
        return cache["llm"]

    def _graph():
        if "graph" not in cache:
            from .agent import graph
            cache["graph"] = (graph_factory or graph.default)()
        return cache["graph"]

    def _memory():
        if memory is not None:
            return memory
        from .memory import PurchaseMemory
        return PurchaseMemory()

    @app.get("/health")
    def health() -> dict:
        return {"ok": True}

    @app.get("/items")
    def items() -> dict:
        from . import kamis, normal
        return {"items": [{"name": i, "panel": normal.has_panel(i)}
                          for i in kamis.ITEMS]}

    @app.get("/brief/{item}")
    def get_brief(item: str) -> dict:
        from . import briefing
        return (brief or briefing.fetch)(item)

    @app.post("/price")
    def post_price(body: TextIn) -> dict:
        from . import auction, kamis, pricecheck
        p = pricecheck.extract(_llm(), body.text)
        r = pricecheck.judge(p, kamis.baseline(p.item), auction.summarize(auction.fetch(p.item), p.item),
                             _memory().for_user(body.user_id))
        return {"verdict": r.verdict, "lines": r.lines, "ladder": r.ladder, "purchase": asdict(p)}

    @app.post("/news")
    def post_news(body: TextIn) -> dict:
        from . import newscheck
        checks = newscheck.run(_llm(), body.text)
        if not checks:
            raise HTTPException(422, "가격 주장 없음")
        return {"checks": [{"verdict": c.verdict, "lines": c.lines, "ladder": c.ladder, "claim": asdict(c.claim)}
                           for c in checks]}

    @app.post("/ask")
    def post_ask(body: AskIn) -> dict:
        from .agent import graph
        out = graph.ask(_graph(), body.question, thread_id=body.session_id, user_id=body.user_id)
        return {"answer": out["messages"][-1].text, "trace": out["trace"], "intent": out.get("intent")}

    return app


app = create_app()
