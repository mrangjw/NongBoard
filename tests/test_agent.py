import datetime as dt
import json
from pathlib import Path

import pytest
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from pydantic import PrivateAttr

from nongboard import auction, kamis
from nongboard.agent import graph, models, rag, tools, verify
from nongboard.memory import PurchaseMemory

FIX = Path(__file__).parent / "fixtures"


class ScriptedChat(BaseChatModel):
    """정해진 응답을 차례로 돌려주는 대화 모델. 도구 호출 응답도 그대로 낸다."""
    responses: list
    _i: int = PrivateAttr(default=0)

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):
        msg = self.responses[min(self._i, len(self.responses) - 1)]
        self._i += 1
        return ChatResult(generations=[ChatGeneration(message=msg)])

    def bind_tools(self, tools, **kwargs):
        return self

    @property
    def _llm_type(self) -> str:
        return "scripted"


class RouteLLM:
    def __init__(self, intent="brief", item="배추"):
        self.out = {"intent": intent, "item": item}

    def extract(self, system, text, schema):
        return self.out


def call(name, **args):
    return AIMessage("", tool_calls=[{"name": name, "args": args, "id": f"call_{name}"}])


@pytest.fixture(scope="module")
def store():
    return rag.build(models.HashEmbeddings())


@pytest.fixture
def data():
    rows = json.loads((FIX / "auction_baechu_110001_2026-10-26.json").read_text())

    def base_rows(name):
        d = json.loads((FIX / name).read_text(encoding="utf-8"))["data"]
        return d["item"] if isinstance(d, dict) else d

    d = tools.Data()
    d.fetch_night = lambda item: auction.summarize(rows, item)
    d.fetch_base = lambda item: kamis.Baseline(
        dt.date(2026, 10, 23),
        kamis.parse(base_rows("kamis_category_200_wholesale_2026-10-23_convN.json"), item),
        kamis.parse(base_rows("kamis_category_200_retail_2026-10-23_convN.json"), item))
    return d


def make(responses, store, data, tmp_path, intent="brief"):
    t = tools.build(RouteLLM(intent), store, data, PurchaseMemory(tmp_path / "m.json"))
    return graph.build(ScriptedChat(responses=responses), RouteLLM(intent), t)


def test_tool_call_then_verified_answer(store, data, tmp_path):
    g = make([call("auction_last_night", item="배추"), AIMessage("어젯밤 물량가중 단가는 478원/kg, 515.7톤입니다.")],
             store, data, tmp_path)
    out = graph.ask(g, "어젯밤 배추 어땠어?")
    assert out["trace"] == ["route → brief (배추)", "brief 에이전트 → 도구 auction_last_night", "검증 → 통과"]
    assert "478원/kg" in out["messages"][-1].text


def test_unverified_number_triggers_one_rewrite(store, data, tmp_path):
    g = make([AIMessage("시세는 999원/kg입니다."),
              call("auction_last_night", item="배추"),
              AIMessage("물량가중 단가는 478원/kg입니다.")], store, data, tmp_path)
    out = graph.ask(g, "어젯밤 배추 어땠어?")
    assert out["trace"][2].startswith("검증 → 도구 결과에 없는 숫자: 999")
    assert out["trace"][-1] == "검증 → 통과"
    assert "999" not in out["messages"][-1].text


def test_gives_up_after_two_attempts_with_warning(store, data, tmp_path):
    g = make([AIMessage("다음 주에 오를 것입니다.")], store, data, tmp_path)
    out = graph.ask(g, "다음 주 배추 오를까?")
    assert "⚠️ 검증을 통과하지 못한 부분" in out["messages"][-1].text
    assert sum(t.startswith("검증 →") for t in out["trace"]) == 2


def test_numbers_from_earlier_turns_count_as_evidence(store, data, tmp_path):
    g = make([call("auction_last_night", item="배추"), AIMessage("478원/kg입니다."),
              AIMessage("앞서 본 478원/kg은 경락가입니다.")], store, data, tmp_path)
    graph.ask(g, "어젯밤 배추 어땠어?", thread_id="t")
    out = graph.ask(g, "그 값은 무슨 가격이야?", thread_id="t")
    assert out["trace"][-1] == "검증 → 통과"
    assert out["trace"][0].startswith("route")  # 턴마다 기록이 새로 시작한다


def test_price_agent_records_purchase(store, data, tmp_path):
    class PurchaseLLM(RouteLLM):
        def extract(self, system, text, schema):
            if "구매 정보" in system:
                return {"item": "배추", "variety": None, "total_price": 9000, "quantity": 1, "unit": "망",
                        "unit_kg": 10, "heads_per_unit": None, "channel": "거래처"}
            return {"intent": "price", "item": "배추"}

    mem = PurchaseMemory(tmp_path / "m.json")
    t = tools.build(PurchaseLLM(), store, data, mem)
    g = graph.build(ScriptedChat(responses=[call("judge_purchase", purchase_text="배추 10kg 한 망 9,000원"),
                                            AIMessage("kg당 900원입니다.")]), PurchaseLLM(), t)
    out = graph.ask(g, "배추 10kg 한 망 9,000원에 샀어요", thread_id="s1", user_id="사용자A")
    assert out["trace"][-1] == "검증 → 통과"
    assert mem.last("배추", "kg", user="사용자A")["price"] == 900
    assert mem.last("배추", "kg", user="사용자B") is None  # 구매 기록은 사용자별


@pytest.mark.parametrize("query,section", [
    ("평년이 뭐야", "평년의 정의"),
    ("내일 배추 오를까?", "가격을 예측하지 않는다"),
    ("KAMIS 도매가격이 경락가랑 왜 달라?", "도매가격 (KAMIS)"),
    ("건수 평균이랑 물량가중이 뭐가 달라", "물량가중 단가와 건수 단순평균"),
])
def test_knowledge_retrieval(store, query, section):
    top = store.similarity_search(query, k=1)[0]
    assert top.metadata["section"].startswith(section)


@pytest.mark.parametrize("answer,ok", [
    ("물량가중 478원/kg, 1.9배", True),
    ("2026-10-25 밤 271건", True),
    ("평균 1,234원입니다", False),
    ("다음 주에는 오를 가능성이 큽니다", False),
    ("지금 사는 게 좋습니다", False),
    ("가격을 예측하지 않습니다", True),
])
def test_verify(answer, ok):
    evidence = ["물량가중 단가 478원/kg 산 값은 1.9배 2026-10-25 271건"]
    assert (verify.check(answer, evidence) == []) is ok


def test_conversation_survives_restart_with_sqlite(store, data, tmp_path):
    sqlite_saver = pytest.importorskip("langgraph.checkpoint.sqlite").SqliteSaver
    import sqlite3

    def restart(responses):
        t = tools.build(RouteLLM("brief"), store, data, PurchaseMemory(tmp_path / "m.db"))
        saver = sqlite_saver(sqlite3.connect(tmp_path / "cp.db", check_same_thread=False))
        return graph.build(ScriptedChat(responses=responses), RouteLLM("brief"), t, saver)

    graph.ask(restart([AIMessage("첫 답")]), "첫 질문", thread_id="t")
    out = graph.ask(restart([AIMessage("둘째 답")]), "둘째 질문", thread_id="t")  # 프로세스를 다시 띄운 셈
    assert [m.text for m in out["messages"]] == ["첫 질문", "첫 답", "둘째 질문", "둘째 답"]


@pytest.mark.parametrize("q", ["다음 주에 단감 사는 게 나을까?", "내일 배추 오를까?", "지금 사과 살 때야?"])
def test_forecast_question_goes_to_brief_even_if_router_says_knowledge(store, data, tmp_path, q):
    g = make([AIMessage("가격은 예측하지 않습니다.")], store, data, tmp_path, intent="knowledge")
    out = graph.ask(g, q)
    assert out["trace"][0].startswith("route → brief")


def test_plain_knowledge_question_stays_knowledge(store, data, tmp_path):
    g = make([AIMessage("경락가는 경매에서 정해진 값입니다.")], store, data, tmp_path, intent="knowledge")
    out = graph.ask(g, "경락가가 뭐야?")
    assert out["trace"][0].startswith("route → knowledge")
