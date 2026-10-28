from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage

from nongboard.api import create_app


class FakeGraph:
    def __init__(self):
        self.calls = []

    def invoke(self, state, config):
        self.calls.append((state["messages"][-1].text, config["configurable"]["thread_id"]))
        return {"messages": [AIMessage("478원/kg입니다.")], "trace": ["route → brief (배추)", "검증 → 통과"],
                "intent": "brief"}


def client(**kw):
    return TestClient(create_app(**kw))


def test_health():
    assert client().get("/health").json() == {"ok": True}


def test_brief_uses_injected_function():
    c = client(brief=lambda item: {"item": item, "night": {"weighted": 478}})
    assert c.get("/brief/배추").json() == {"item": "배추", "night": {"weighted": 478}}


def test_ask_passes_session_as_thread():
    g = FakeGraph()
    r = client(graph_factory=lambda: g).post("/ask", json={"question": "어젯밤 배추?", "session_id": "s1"})
    assert r.status_code == 200
    assert r.json()["answer"] == "478원/kg입니다."
    assert r.json()["intent"] == "brief"
    assert g.calls == [("어젯밤 배추?", "s1")]


def test_graph_is_built_once():
    built = []

    def factory():
        built.append(1)
        return FakeGraph()

    c = client(graph_factory=factory)
    c.post("/ask", json={"question": "a"})
    c.post("/ask", json={"question": "b"})
    assert built == [1]


def test_empty_text_rejected():
    assert client().post("/price", json={"text": ""}).status_code == 422
    assert client().post("/ask", json={"question": ""}).status_code == 422


def test_brief_falls_back_to_last_good(tmp_path, monkeypatch):
    from nongboard import briefing
    monkeypatch.setattr(briefing, "LAST", tmp_path)
    good = {"item": "배추", "night": {"weighted": 478}, "stages": []}
    monkeypatch.setattr(briefing, "_fetch", lambda item: dict(good))
    assert briefing.fetch("배추")["night"] == {"weighted": 478}

    def down(item):
        raise TimeoutError
    monkeypatch.setattr(briefing, "_fetch", down)
    out = briefing.fetch("배추")
    assert out["night"] == {"weighted": 478} and out["stale"]["reason"] == "TimeoutError"
