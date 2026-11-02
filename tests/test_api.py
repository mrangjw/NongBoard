import pytest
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


class NoLimit:
    def take(self, ip):
        return None


def client(**kw):
    return TestClient(create_app(**({"limit": NoLimit()} | kw)))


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


def test_llm_endpoints_are_capped_per_ip(tmp_path):
    from nongboard.limits import DailyLimit
    g = FakeGraph()
    c = client(graph_factory=lambda: g, brief=lambda item: {"item": item},
               limit=DailyLimit(tmp_path / "l.db", per_ip=2, total=3))
    ask = lambda ip: c.post("/ask", json={"question": "배추?"}, headers={"X-Client-IP": ip}).status_code  # noqa: E731
    assert [ask("1.1.1.1"), ask("1.1.1.1"), ask("1.1.1.1")] == [200, 200, 429]
    assert [ask("2.2.2.2"), ask("2.2.2.2")] == [200, 429]  # 전체 3회를 다 썼다
    assert c.get("/brief/배추").status_code == 200  # 브리핑은 LLM 을 안 써서 세지 않는다


def test_limit_resets_next_day(tmp_path):
    import datetime as dt
    from nongboard.limits import DailyLimit
    lim = DailyLimit(tmp_path / "l.db", per_ip=1, total=10)
    assert lim.take("ip", dt.date(2026, 10, 28)) is None
    assert lim.take("ip", dt.date(2026, 10, 28))
    assert lim.take("ip", dt.date(2026, 10, 29)) is None


@pytest.mark.parametrize("choice,endpoint,azure", [
    ("", "https://x", True), ("", "", False), ("anthropic", "https://x", False), ("azure", "", True),
])
def test_llm_choice_overrides_aoai_env(monkeypatch, choice, endpoint, azure):
    from nongboard import config, llm
    monkeypatch.setattr(config, "load_env", lambda *a, **k: None)
    for k in ("NONGBOARD_LLM", "AOAI_ENDPOINT", "AZURE_OPENAI_ENDPOINT"):
        monkeypatch.delenv(k, raising=False)
    if choice:
        monkeypatch.setenv("NONGBOARD_LLM", choice)
    if endpoint:
        monkeypatch.setenv("AOAI_ENDPOINT", endpoint)
    assert llm.on_azure() is azure
