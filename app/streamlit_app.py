"""NongBoard 화면.

    streamlit run app/streamlit_app.py

API_URL 이 있으면 그 FastAPI 를 쓰고, 없으면 같은 프로세스 안에서 FastAPI 를 띄운다
(플랫폼의 STREAMLIT 실행 버튼은 Streamlit 만 띄우기 때문).

화면 원칙: 설명 문장 없이 라벨·숫자·단위만 / 흰 바탕, 신호색 하나 / 지배적 그림 하나.
"""
import os
import sys
import threading
import time
import uuid
from pathlib import Path

import altair as alt
import httpx
import pandas as pd
import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

SIGNAL = "#d0211c"
EMBED_PORT = 8765
DAYS = "월화수목금토일"

st.set_page_config(page_title="NongBoard", layout="wide")
st.markdown("""
<style>
.block-container {padding-top: 2.2rem; max-width: 1180px;}
h1 {font-size: 1.35rem !important; font-weight: 700; margin-bottom: 0 !important;}
.sub {color: #777; font-size: .85rem; margin-bottom: 1.4rem;}
.nums {display: flex; gap: 3.2rem; margin: .4rem 0 1.2rem;}
.num b {font-size: 2.4rem; font-weight: 700; line-height: 1;}
.num span {color: #777; font-size: .85rem; margin-left: .25rem;}
.num div {color: #777; font-size: .78rem; margin-top: .35rem;}
.neg b {color: #111;} .alert b {color: #d0211c;}
dl.spec {display: grid; grid-template-columns: 6.6rem 1fr; row-gap: .45rem; font-size: .9rem; margin: 0;}
dl.spec dt {color: #777;} dl.spec dd {margin: 0;}
dl.spec dd.on {color: #d0211c; font-weight: 600;}
.verdict {font-size: 1.6rem; font-weight: 700; margin: .6rem 0 .4rem;}
.verdict.on {color: #d0211c;}
.lines {color: #333; font-size: .88rem; white-space: pre-wrap; line-height: 1.6;}
</style>
""", unsafe_allow_html=True)


@st.cache_resource
def backend() -> str:
    url = os.environ.get("API_URL")
    if url:
        return url.rstrip("/")
    import uvicorn

    from nongboard.api import app

    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=EMBED_PORT, log_level="warning"))
    threading.Thread(target=server.run, daemon=True).start()
    url = f"http://127.0.0.1:{EMBED_PORT}"
    for _ in range(100):
        try:
            if httpx.get(f"{url}/health", timeout=1).status_code == 200:
                break
        except httpx.HTTPError:
            time.sleep(0.1)
    return url


def api(method: str, path: str, **kw) -> dict:
    r = httpx.request(method, f"{backend()}{path}", timeout=300, **kw)
    r.raise_for_status()
    return r.json()


@st.cache_data(ttl=600, show_spinner=False)
def brief(item: str) -> dict:
    return api("GET", f"/brief/{item}")


def num(value, unit: str, label: str, cls: str = "") -> str:
    return f'<div class="num {cls}"><b>{value}</b><span>{unit}</span><div>{label}</div></div>'


def signed(v: float | None) -> str:
    return "–" if v is None else f"{v:+.0f}".replace("-", "−")


def lot_chart(lots: list[dict], weighted: int, simple: int) -> alt.LayerChart:
    df = pd.DataFrame(lots)
    base = alt.Chart(df).mark_circle(color="#8a8a8a", opacity=.45, size=34).encode(
        x=alt.X("price:Q", scale=alt.Scale(type="log"), title="원/kg"),
        y=alt.Y("kg:Q", scale=alt.Scale(type="log"), title="낙찰 물량 kg"),
        tooltip=[alt.Tooltip("price:Q", title="원/kg", format=","), alt.Tooltip("kg:Q", title="kg", format=","),
                 alt.Tooltip("variety:N", title="품종")])
    marks = pd.DataFrame([{"price": weighted, "label": f"물량가중 {weighted:,}", "color": SIGNAL},
                          {"price": simple, "label": f"단순평균 {simple:,}", "color": "#111111"}])
    rules = alt.Chart(marks).mark_rule(strokeWidth=2).encode(
        x="price:Q", color=alt.Color("color:N", scale=None), strokeDash=alt.condition(
            alt.datum.color == SIGNAL, alt.value([1, 0]), alt.value([5, 4])))
    text = alt.Chart(marks).mark_text(align="left", dx=6, dy=-6, fontSize=12, fontWeight="bold").encode(
        x="price:Q", y=alt.value(12), text="label:N", color=alt.Color("color:N", scale=None))
    return (base + rules + text).properties(height=420).configure_axis(
        grid=False, labelColor="#777", titleColor="#777", domainColor="#ccc", tickColor="#ccc"
    ).configure_view(strokeWidth=0)


def spec(rows: list[tuple[str, str, bool]]) -> str:
    return '<dl class="spec">' + "".join(
        f"<dt>{k}</dt><dd class=\"{'on' if on else ''}\">{v}</dd>" for k, v, on in rows) + "</dl>"


def tab_brief(item: str) -> None:
    with st.spinner(""):
        b = brief(item)
    n = b.get("night")
    if not n:
        st.markdown('<div class="sub">어젯밤 경매 없음</div>', unsafe_allow_html=True)
        return
    d = b["signals"]["date"] if b.get("signals") else n["last_bid"][:10]
    wd = DAYS[pd.Timestamp(d).weekday()]
    st.markdown(f'<div class="sub">{n["market"]} · {item} · {d} ({wd}) {n["first_bid"][11:]}–{n["last_bid"][11:]}'
                f' · {n["count"]:,}건</div>', unsafe_allow_html=True)

    states = {x["kind"]: x for x in (b.get("signals") or {}).get("states", [])}
    alerts = {x["kind"] for x in (b.get("signals") or {}).get("alerts", [])}
    auction_stage = next((s for s in b["stages"] if s["stage"] == "경락"), {})
    st.markdown('<div class="nums">'
                + num(f'{n["weighted"]:,}', "원/kg", "물량가중 단가", "alert" if "price" in alerts else "")
                + num(f'{n["tons"]:,.0f}', "톤", "반입량", "alert" if "volume" in alerts else "")
                + num(signed(auction_stage.get("vs_normal")), "%", "평년 대비")
                + "</div>", unsafe_allow_html=True)

    left, right = st.columns([2.3, 1], gap="large")
    with left:
        st.altair_chart(lot_chart(b["lots"], n["weighted"], n["simple"]), use_container_width=True)
    with right:
        rows = [(s["stage"], f'{s["value"]:,} {s["unit"]} · {signed(s["vs_normal"])}%', False)
                for s in b["stages"]]
        st.markdown(spec(rows), unsafe_allow_html=True)
        st.markdown("<div style='height:1.4rem'></div>", unsafe_allow_html=True)
        names = {"volume": "반입량", "price": "단가", "variety": "품종 비중", "origin": "주산지"}
        sig = [(names[x["kind"]],
                x["state"] if x["kind"] != "origin" else x["detail"].split(" · ")[0], x["kind"] in alerts)
               for x in states.values()]
        st.markdown(spec(sig), unsafe_allow_html=True)
        st.markdown("<div style='height:1.4rem'></div>", unsafe_allow_html=True)
        sizes = [(g["name"], f'{g["price"]:,} 원/kg · {g["share"]}%', False) for g in n["by_size"]]
        st.markdown(spec(sizes), unsafe_allow_html=True)
        k = b.get("kamis")
        st.markdown(f'<div class="sub" style="margin-top:1.2rem">KAMIS {k["regday"] if k else "–"}'
                    f' · 평년 = 같은 시기 같은 요일 5년</div>', unsafe_allow_html=True)


def result(verdict: str, lines: list[str]) -> None:
    on = "비쌈" in verdict or "다름" in verdict
    st.markdown(f'<div class="verdict {"on" if on else ""}">{verdict}</div>'
                f'<div class="lines">{"<br>".join(lines)}</div>', unsafe_allow_html=True)


def tab_price() -> None:
    with st.form("price", border=False):
        text = st.text_input("산 값", placeholder="거래처 · 배추 10kg 1망 · 9,000원", label_visibility="collapsed")
        go = st.form_submit_button("판정")
    if go and text.strip():
        with st.spinner(""):
            r = api("POST", "/price", json={"text": text})
        result(r["verdict"], r["lines"])


def tab_news() -> None:
    with st.form("news", border=False):
        text = st.text_area("기사", height=110, placeholder="기사 문장", label_visibility="collapsed")
        go = st.form_submit_button("확인")
    if go and text.strip():
        with st.spinner(""):
            r = api("POST", "/news", json={"text": text})
        for c in r["checks"]:
            result(c["verdict"], c["lines"])


def tab_ask() -> None:
    st.session_state.setdefault("session_id", uuid.uuid4().hex)
    st.session_state.setdefault("chat", [])
    for role, text, trace in st.session_state.chat:
        with st.chat_message(role):
            st.markdown(text)
            if trace:
                st.caption(" → ".join(trace))
    if q := st.chat_input("질문"):
        st.session_state.chat.append(("user", q, None))
        with st.chat_message("user"):
            st.markdown(q)
        with st.chat_message("assistant"), st.spinner(""):
            r = api("POST", "/ask", json={"question": q, "session_id": st.session_state.session_id})
            st.markdown(r["answer"])
            st.caption(" → ".join(r["trace"]))
        st.session_state.chat.append(("assistant", r["answer"], r["trace"]))


st.markdown("<h1>NongBoard</h1>", unsafe_allow_html=True)
item = "배추"
t1, t2, t3, t4 = st.tabs(["브리핑", "산 값", "뉴스", "묻기"])
with t1:
    tab_brief(item)
with t2:
    tab_price()
with t3:
    tab_news()
with t4:
    tab_ask()
