"""LangGraph 멀티 에이전트.

    START → route(질의 해석) → specialist(담당 에이전트: ReAct 로 도구 호출) → verify(검증) → END
                                        ↑──── 검증 실패 시 사유를 붙여 1회 재작성 ────┘

- route: 의도·품목을 구조화 출력으로 가른다. Opus 5.5 는 강제 tool_choice 를 거절하고 LangChain 의
  with_structured_output 이 내부에서 그것을 써서, 구조화 출력은 llm.extract 로 받는다.
- specialist: 의도별 시스템 프롬프트와 도구 묶음이 다른 ReAct 에이전트 4개.
- verify: 답의 숫자를 도구 결과와 코드로 대조하고 전망 문장을 막는다.
- 대화 기억은 체크포인터(thread_id), 구매 단가 기억은 PurchaseMemory.
"""
import re
from typing import Annotated, TypedDict

from langchain.agents import create_agent
from langchain_core.messages import AIMessage, AnyMessage, HumanMessage, ToolMessage
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages

from ..llm import LLM
from . import verify as verifier

INTENTS = ["brief", "price", "news", "knowledge"]
MAX_ATTEMPTS = 2
HISTORY = 6  # 담당 에이전트에 넘기는 최근 대화 메시지 수
# 전망 질문은 예측 거절 + 지금 상태를 보여줄 brief 담당으로. knowledge 담당은 시세 도구가 없어 「자료 없음」으로 답한다
FORECAST = re.compile(r"오를까|오르나|내릴까|떨어질까|살\s*때|사는\s*게\s*나을|사도\s*될까|기다릴까|기다려야|전망")

ROUTE_SCHEMA = {
    "type": "object",
    "properties": {
        "intent": {"type": "string", "enum": INTENTS,
                   "description": "brief=어젯밤 시세·평소와 다른지, 오를지·내릴지·지금 살 때인지 같은 전망 질문 / "
                                  "price=내가 산 값이 비싼지 / news=기사·뉴스 속 가격 확인 / "
                                  "knowledge=용어·개념·서비스 설명, 그 밖의 질문"},
        "item": {"type": "string", "description": "품목 이름. 질문에 적힌 그대로(예: 애호박, 샤인머스켓). 질문과 직전 대화에 없으면 배추"},
    },
    "required": ["intent", "item"],
    "additionalProperties": False,
}
ROUTE_SYSTEM = "농산물 시세 서비스로 들어온 질문의 의도와 품목을 가른다. 직전 대화가 있으면 그 맥락으로 품목을 정한다."

COMMON = """너는 농산물 도매시장 가격을 설명하는 NongBoard 의 {role}이다.
규칙
- 숫자는 도구 결과에 적힌 것만 쓴다. 직접 계산한 새 숫자를 만들지 않는다.
- 가격을 예측하지 않는다. 오를지 내릴지, 지금 살 때인지 물으면 예측하지 않는 이유를 search_knowledge 로 찾아 설명하고, 대신 지금 상태를 보여준다.
- 품종·조사일·단계가 다르면 그 사실을 함께 말한다.
- 한국어 존댓말로, 짧은 문단과 목록으로 답한다."""

AGENTS = {
    "brief": ("시세 브리핑 담당",
              "어젯밤 시세를 물으면 auction_last_night, anomaly_signals, kamis_baseline 을 불러 "
              "실제 시세(물량가중 단가), 평소와 다른 점, KAMIS 기준선 순서로 답한다.",
              ["auction_last_night", "anomaly_signals", "kamis_baseline", "search_knowledge"]),
    "price": ("구매가 판정 담당",
              "사용자가 산 값을 말하면 judge_purchase 에 사용자 문장 그대로 넘긴다. 무게나 포기 수가 없으면 물어본다. "
              "지난 구매를 물으면 purchase_history 를 쓴다.",
              ["judge_purchase", "purchase_history", "search_knowledge"]),
    "news": ("가격 뉴스 확인 담당",
             "기사 문장을 받으면 check_news 에 그대로 넘기고, 어느 단계 가격인지와 실제 데이터와 맞는지 설명한다.",
             ["check_news", "search_knowledge"]),
    "knowledge": ("해설 담당",
                  "search_knowledge 로 찾은 내용에 근거해 답한다. 찾은 내용에 없으면 모른다고 말한다.",
                  ["search_knowledge"]),
}


class State(TypedDict, total=False):
    messages: Annotated[list[AnyMessage], add_messages]
    intent: str
    item: str
    draft: str
    evidence: list[str]  # 이 대화(thread)의 도구 결과 전부. 앞 턴에서 받은 숫자를 다시 써도 근거로 인정한다
    problems: list[str]
    attempts: int
    trace: list[str]     # 이번 턴의 실행 기록


def _last_user(messages: list[AnyMessage]) -> str:
    return next(m.text for m in reversed(messages) if isinstance(m, HumanMessage))


def classify(extractor: LLM, recent: str, question: str) -> dict:
    """의도·품목. LLM 이 전망 질문을 knowledge 로 보내면 brief 로 바로잡는다."""
    out = dict(extractor.extract(ROUTE_SYSTEM, recent, ROUTE_SCHEMA))
    if out["intent"] == "knowledge" and FORECAST.search(question):
        out["intent"] = "brief"
    return out


def build(chat, extractor: LLM, tools: dict, checkpointer=None):
    agents = {
        intent: create_agent(chat, tools=[tools[n] for n in names],
                             system_prompt=COMMON.format(role=role) + "\n" + rule)
        for intent, (role, rule, names) in AGENTS.items()
    }

    def route(state: State) -> State:
        recent = "\n".join(f"{type(m).__name__}: {m.text}" for m in state["messages"][-HISTORY:])
        out = classify(extractor, recent, _last_user(state["messages"]))
        return {"intent": out["intent"], "item": out["item"], "attempts": 0, "problems": [],
                "trace": [f"route → {out['intent']} ({out['item']})"]}

    def specialist(state: State, config: RunnableConfig) -> State:
        history = list(state["messages"][-HISTORY:])
        if state.get("problems"):
            history.append(HumanMessage(
                "[시스템 검증] 방금 쓴 답에서 고칠 것: " + " / ".join(state["problems"])
                + "\n이번 대화의 도구 결과나 사용자 말에 없는 숫자는 빼고 같은 질문에 다시 답한다."
                " 이전 답을 정정하거나 사과하지 않는다."))
        # 실행 설정(user_id·thread_id)을 담당 에이전트의 도구까지 넘긴다 — 구매 기록이 사용자별이다
        result = agents[state["intent"]].invoke({"messages": history}, config)
        new = result["messages"][len(history):]
        evidence = [m.text for m in new if isinstance(m, ToolMessage)]
        called = [m.name for m in new if isinstance(m, ToolMessage)]
        return {"draft": result["messages"][-1].text,
                "evidence": (state.get("evidence") or []) + evidence,
                "attempts": state.get("attempts", 0) + 1,
                "trace": state["trace"] + [f"{state['intent']} 에이전트 → 도구 {', '.join(called) or '없음'}"]}

    def verify(state: State) -> State:
        said = [m.text for m in state["messages"] if isinstance(m, HumanMessage)]
        problems = verifier.check(state["draft"], (state.get("evidence") or []) + said)
        return {"problems": problems,
                "trace": state["trace"] + [f"검증 → {'통과' if not problems else ' / '.join(problems)}"]}

    def after_verify(state: State) -> str:
        return "specialist" if state["problems"] and state["attempts"] < MAX_ATTEMPTS else "answer"

    def answer(state: State) -> State:
        text = state["draft"]
        if state.get("problems"):
            text += "\n\n⚠️ 검증을 통과하지 못한 부분이 있습니다: " + " / ".join(state["problems"])
        return {"messages": [AIMessage(text)]}

    g = StateGraph(State)
    g.add_node("route", route)
    g.add_node("specialist", specialist)
    g.add_node("verify", verify)
    g.add_node("answer", answer)
    g.add_edge(START, "route")
    g.add_edge("route", "specialist")
    g.add_edge("specialist", "verify")
    g.add_conditional_edges("verify", after_verify, {"specialist": "specialist", "answer": "answer"})
    g.add_edge("answer", END)
    return g.compile(checkpointer=checkpointer if checkpointer is not None else InMemorySaver())


def default():
    """로컬은 Claude + 해시 임베딩, 플랫폼은 AOAI. 지식 인덱스는 시작할 때 한 번 만든다."""
    from .. import llm
    from . import models, rag, tools

    extractor = llm.default_llm()
    store = rag.build(models.embeddings())
    return build(models.chat_model(), extractor, tools.build(extractor, store), checkpointer())


def checkpointer():
    """대화 기록 저장소. 서버 배포는 SQLite 파일(재시작해도 이어짐), 패키지가 없으면(플랫폼) 메모리."""
    try:
        import sqlite3

        from langgraph.checkpoint.sqlite import SqliteSaver
    except ImportError:
        return InMemorySaver()
    from ..memory import DEFAULT
    return SqliteSaver(sqlite3.connect(DEFAULT.with_name("checkpoints.db"), check_same_thread=False))


def ask(graph, question: str, thread_id: str = "default", user_id: str | None = None) -> dict:
    return graph.invoke({"messages": [HumanMessage(question)], "trace": []},
                        {"configurable": {"thread_id": thread_id, "user_id": user_id or thread_id}})
