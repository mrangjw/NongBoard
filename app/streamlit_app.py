"""NongBoard 화면.

    streamlit run app/streamlit_app.py

API_URL 이 있으면 그 FastAPI 를 쓰고, 없으면 같은 프로세스 안에서 FastAPI 를 띄운다
(플랫폼의 STREAMLIT 실행 버튼은 Streamlit 만 띄우기 때문).

화면 원칙: 설명 문구 없이 라벨·숫자·단위 / 신호색 하나 / 탭마다 지배적 그림 하나 / 실측으로만 그린다.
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
INK, MUTED, FAINT, RULE = "#111111", "#7a7a7a", "#e9e9e9", "#dcdcdc"
FONT = "Gothic A1"
EMBED_PORT = 8765

ASSETS = Path(__file__).resolve().parent.parent / "assets"
st.set_page_config(page_title="NongBoard", page_icon=str(ASSETS / "logo.png"), layout="wide")
st.markdown(f"""
<style>
@import url('https://fonts.googleapis.com/css2?family=Gothic+A1:wght@400;600;700;800&family=Azeret+Mono:wght@500;700&family=Montserrat:wght@800&display=swap');
/* 아이콘 글꼴(Material Symbols)까지 덮지 않도록 글자 요소에만 */
html, body, p, li, h1, h2, h3, label, button, input, textarea, .stMarkdown {{font-family: '{FONT}', sans-serif;}}
.block-container {{padding-top: 1.6rem; max-width: 1180px;}}
.mark {{display: flex; align-items: center; gap: .55rem; font-family: 'Montserrat', sans-serif; font-weight: 800;
        font-size: 1.35rem; letter-spacing: -.02em;}}
.mark svg {{height: 1.5rem; width: 1.5rem;}}
.mark i {{font-style: normal; color: {SIGNAL};}}
.sub {{color: {MUTED}; font-size: .82rem; margin: .1rem 0 1.1rem;}}
.mono {{font-family: 'Azeret Mono', monospace;}}
.nums {{display: flex; gap: 3.6rem; margin: .2rem 0 1.6rem; align-items: flex-end;}}
.num b {{font-family: 'Azeret Mono', monospace; font-size: 2.6rem; font-weight: 700; line-height: 1; letter-spacing: -.03em;}}
.num span {{color: {MUTED}; font-size: .82rem; margin-left: .3rem;}}
.num div {{color: {MUTED}; font-size: .76rem; margin-top: .45rem;}}
.num.on b {{color: {SIGNAL};}}
.sec {{border-top: 1px solid {INK}; padding-top: .45rem; margin: 1.4rem 0 .7rem;
       font-size: .78rem; font-weight: 700; display: flex; justify-content: space-between;}}
.sec span {{color: {MUTED}; font-weight: 400;}}
dl.spec {{display: grid; grid-template-columns: 6.4rem 1fr; row-gap: .5rem; font-size: .86rem; margin: .2rem 0 0;}}
dl.spec dt {{color: {MUTED};}} dl.spec dd {{margin: 0;}} dl.spec dd.on {{color: {SIGNAL}; font-weight: 700;}}
dl.spec dd .mono {{font-size: .84rem;}}
.off {{color: {MUTED}; font-size: .82rem; padding: 1.2rem 0;}}
.verdict {{font-size: 1.5rem; font-weight: 800; margin: 1rem 0 .2rem; letter-spacing: -.01em;}}
.verdict.on {{color: {SIGNAL};}}
.quote {{color: {MUTED}; font-size: .86rem; border-left: 2px solid {RULE}; padding-left: .7rem; margin-top: 1.2rem;}}
.tag {{display: inline-block; border: 1px solid {INK}; font-size: .72rem; padding: .05rem .4rem; margin-right: .4rem;
       vertical-align: middle;}}
.notes {{color: {MUTED}; font-size: .8rem; line-height: 1.7; margin-top: .3rem;}}
div[data-testid="stTabs"] button p {{font-size: .92rem; font-weight: 600;}}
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
    if method != "GET":  # LLM 을 부르는 요청은 사용자 IP 별 하루 상한이 있다 — 실제 접속 IP 를 넘긴다
        kw["headers"] = {"X-Client-IP": st.context.ip_address or "unknown"}
    r = httpx.request(method, f"{backend()}{path}", timeout=300, **kw)
    if r.status_code == 429:
        html(f'<div class="off">{r.json()["detail"]}</div>')
        st.stop()
    r.raise_for_status()
    return r.json()


@st.cache_data(ttl=600, show_spinner=False)
def brief(item: str) -> dict:
    return api("GET", f"/brief/{item}")


@st.cache_data(ttl=3600, show_spinner=False)
def items() -> list[dict]:
    return api("GET", "/items")["items"]


def html(s: str) -> None:
    st.markdown(s, unsafe_allow_html=True)


def sec(title: str, note: str = "") -> None:
    html(f'<div class="sec">{title}<span>{note}</span></div>')


def num(value: str, unit: str, label: str, on: bool = False) -> str:
    return f'<div class="num {"on" if on else ""}"><b>{value}</b><span>{unit}</span><div>{label}</div></div>'


def spec(rows: list[tuple[str, str, bool]]) -> str:
    return '<dl class="spec">' + "".join(
        f'<dt>{k}</dt><dd class="{"on" if on else ""}">{v}</dd>' for k, v, on in rows) + "</dl>"


def signed(v: float | None) -> str:
    return "–" if v is None else f"{v:+.0f}".replace("-", "−")


def styled(chart, height: int):
    return chart.properties(height=height).configure(font=FONT).configure_axis(
        grid=False, labelColor=MUTED, titleColor=MUTED, domainColor=RULE, tickColor=RULE,
        labelFontSize=11, titleFontSize=11, titleFontWeight="normal").configure_view(strokeWidth=0)


# ── 그림 ─────────────────────────────────────────────────────────────

def lot_chart(lots: list[dict], weighted: int, simple: int):
    df = pd.DataFrame(lots)
    dots = alt.Chart(df).mark_circle(color=MUTED, opacity=.4, size=30).encode(
        x=alt.X("price:Q", scale=alt.Scale(type="log"), title="원/kg"),
        y=alt.Y("kg:Q", scale=alt.Scale(type="log"), title="kg", axis=alt.Axis(titleAngle=0, titleY=-8, titleX=-4)),
        tooltip=[alt.Tooltip("price:Q", title="원/kg", format=","), alt.Tooltip("kg:Q", title="kg", format=","),
                 alt.Tooltip("variety:N", title="품종")])
    marks = pd.DataFrame([{"price": weighted, "label": f"물량가중 {weighted:,}", "c": SIGNAL, "dash": 0},
                          {"price": simple, "label": f"단순평균 {simple:,}", "c": INK, "dash": 1}])
    rules = alt.Chart(marks).mark_rule(strokeWidth=1.6).encode(
        x="price:Q", color=alt.Color("c:N", scale=None),
        strokeDash=alt.StrokeDash("dash:N", scale=alt.Scale(domain=[0, 1], range=[[1, 0], [4, 3]]), legend=None))
    # 두 선이 가까우면(사과·수박) 이름표가 겹친다 → 값이 작은 쪽은 선 왼쪽, 큰 쪽은 오른쪽에 붙인다
    text = None
    for i, row in marks.iterrows():
        right = row["price"] >= marks["price"].max() and not (i == 1 and weighted == simple)
        t = alt.Chart(marks.iloc[[i]]).mark_text(align="left" if right else "right", dx=5 if right else -5,
                                                 fontSize=11, fontWeight="bold").encode(
            x="price:Q", y=alt.value(8), text="label:N", color=alt.Color("c:N", scale=None))
        text = t if text is None else text + t
    return styled(dots + rules + text, 360)


def history_chart(hist: list[dict]):
    df = pd.DataFrame([{"x": f'{h["date"][5:].replace("-", "/")} {h["weekday"]}', "price": h["price"],
                        **({"low": h["band"]["low"], "mid": h["band"]["mid"], "high": h["band"]["high"]}
                           if h.get("band") else {})} for h in hist])
    order = list(df["x"])
    x = alt.X("x:N", sort=order, title=None, axis=alt.Axis(labelAngle=0))
    layers = []
    if "low" in df:
        layers.append(alt.Chart(df).mark_area(color=FAINT, opacity=1).encode(
            x=x, y=alt.Y("low:Q", title="원/kg", axis=alt.Axis(titleAngle=0, titleY=-8, titleX=-4)), y2="high:Q"))
        layers.append(alt.Chart(df).mark_line(color=MUTED, strokeDash=[3, 3], strokeWidth=1).encode(x=x, y="mid:Q"))
    layers.append(alt.Chart(df).mark_line(color=INK, strokeWidth=1.8).encode(
        x=x, y=alt.Y("price:Q", title="원/kg", axis=alt.Axis(titleAngle=0, titleY=-8, titleX=-4))))
    layers.append(alt.Chart(df).mark_circle(color=INK, size=26).encode(
        x=x, y="price:Q", tooltip=[alt.Tooltip("x:N", title="날짜"), alt.Tooltip("price:Q", title="원/kg", format=",")]))
    last = df.tail(1)
    layers.append(alt.Chart(last).mark_circle(color=SIGNAL, size=90).encode(x=x, y="price:Q"))
    layers.append(alt.Chart(last).mark_text(align="left", dx=8, fontWeight="bold", color=SIGNAL).encode(
        x=x, y="price:Q", text=alt.Text("price:Q", format=",")))
    return styled(alt.layer(*layers), 260)


def ladder_chart(ladder: dict):
    rng, points, mine = ladder.get("range"), ladder.get("points", []), ladder.get("mine")
    values = [p["value"] for p in points] + ([rng["low"], rng["high"]] if rng else []) + ([mine["value"]] if mine else [])
    if not values:
        return None
    lo, hi = min(values), max(values)
    pad = max((hi - lo) * .18, hi * .06)
    scale = alt.Scale(domain=[max(0, lo - pad), hi + pad], nice=False)
    x = alt.X("v:Q", scale=scale, axis=None)  # 점마다 값 라벨이 붙어 축은 뺀다
    layers = []
    if rng:
        r = pd.DataFrame([{"v": rng["low"], "v2": rng["high"], "mid": (rng["low"] + rng["high"]) / 2,
                           "label": rng["label"]}])
        layers.append(alt.Chart(r).mark_bar(height=14, color=FAINT).encode(x=x, x2="v2:Q", y=alt.value(52)))
        ends = pd.DataFrame([{"v": rng["low"], "t": f'{rng["low"]:,}'}, {"v": rng["high"], "t": f'{rng["high"]:,}'}])
        layers.append(alt.Chart(ends).mark_tick(color=MUTED, thickness=1.5, size=14).encode(x=x, y=alt.value(52)))
        layers.append(alt.Chart(ends).mark_text(fontSize=11, color=MUTED, dy=-17).encode(x=x, y=alt.value(52), text="t:N"))
        layers.append(alt.Chart(r).mark_text(fontSize=11, color=MUTED, dy=36).encode(
            x=alt.X("mid:Q", scale=scale, axis=None), y=alt.value(52), text="label:N"))
    if points:
        p = pd.DataFrame([{"v": q["value"], "t": f'{q["label"]} {q["value"]:,}'} for q in points])
        layers.append(alt.Chart(p).mark_circle(color=INK, size=60).encode(x=x, y=alt.value(52)))
        layers.append(alt.Chart(p).mark_text(fontSize=11, color=INK, dy=20).encode(x=x, y=alt.value(52), text="t:N"))
    if mine:
        m = pd.DataFrame([{"v": mine["value"], "t": f'{mine["label"]} {mine["value"]:,}'}])
        layers.append(alt.Chart(m).mark_point(shape="triangle-down", filled=True, color=SIGNAL, size=150).encode(
            x=x, y=alt.value(34)))
        layers.append(alt.Chart(m).mark_text(fontSize=12, fontWeight="bold", color=SIGNAL, dy=-14).encode(
            x=x, y=alt.value(34), text="t:N"))
    return styled(alt.layer(*layers), 100)


def show(chart) -> None:
    if chart is not None:
        st.altair_chart(chart, use_container_width=True)


# ── 탭 ──────────────────────────────────────────────────────────────

def tab_brief(item: str) -> None:
    with st.spinner(""):
        b = brief(item)
    if stale := b.get("stale"):  # 조회 실패 — 마지막 브리핑을 보여준다
        html(f'<div class="notes">{(stale.get("at") or "").replace("T", " ")} 기준</div>')
    n = b.get("night")
    if not n:
        html('<div class="off">어젯밤 경매 없음</div>')
        return
    sig = b.get("signals") or {}
    alerts = {x["kind"] for x in sig.get("alerts", [])}
    d = pd.Timestamp(n["last_bid"][:10])
    html(f'<div class="sub">{n["market"]} · {d:%Y-%m-%d} ({"월화수목금토일"[d.weekday()]}) '
         f'{n["first_bid"][11:]}–{n["last_bid"][11:]} · 낙찰 {n["count"]:,}건</div>')
    auction_stage = next((s for s in b["stages"] if s["stage"] == "경락"), {})
    html('<div class="nums">'
         + num(f'{n["weighted"]:,}', "원/kg", "물량가중 단가", "price" in alerts)
         + num(f'{n["tons"]:,.0f}', "톤", "반입량", "volume" in alerts)
         + num(signed(auction_stage.get("vs_normal")), "%", "평년 대비")
         + "</div>")

    sec("어젯밤 낙찰", "낙찰 1건 = 점 1개 · 가로 원/kg · 세로 낙찰 물량")
    left, right = st.columns([2.4, 1], gap="large")
    with left:
        show(lot_chart(b["lots"], n["weighted"], n["simple"]))
    with right:
        html(spec([(g["name"], f'<span class="mono">{g["price"]:,}</span> 원/kg · {g["share"]}%', False)
                   for g in n["by_size"]]))
        html("<div style='height:1.1rem'></div>")
        html(spec([(g["name"], f'{g["share"]}% · <span class="mono">{g["price"]:,}</span>', False)
                   for g in n["by_variety"][:3]]))
        html("<div style='height:1.1rem'></div>")
        html(spec([(g["name"].split()[-1], f'{g["share"]}%', False) for g in n["by_origin"][:3]]))

    sec("평소 범위", "같은 시기 · 같은 요일 · 직전 5년 하위 5%~상위 5%")
    left, right = st.columns([2.4, 1], gap="large")
    with left:
        if b.get("history") and any(h.get("band") for h in b["history"]):
            show(history_chart(b["history"]))
        elif b.get("history"):
            show(history_chart(b["history"]))
            html('<div class="off">일별 기준 없음</div>')
        else:
            html('<div class="off">일별 기준 없음</div>')
    with right:
        if sig:
            names = {"volume": "반입량", "price": "단가", "variety": "품종 비중", "origin": "주산지"}
            html(spec([(names[x["kind"]], x["state"] if x["kind"] != "origin" else x["detail"].split(" · ")[0],
                        x["kind"] in alerts) for x in sig["states"]]))
        else:
            html('<div class="off">이상 신호 · 일별 기준 없음</div>')

    k = b.get("kamis")
    sec("단계", f'KAMIS {k["regday"] if k else "–"} · 경락 {d:%m-%d}')
    left, right = st.columns([2.4, 1], gap="large")
    with left:
        show(ladder_chart(b["ladder"]) if b.get("ladder") else None)
    with right:
        html(spec([(s["stage"], f'<span class="mono">{s["value"]:,}</span> {s["unit"]} · {signed(s["vs_normal"])}%', False)
                   for s in b["stages"]]))


def notes(lines: list[str]) -> None:
    keep = [ln.strip().lstrip("※⚠️ ").strip() for ln in lines if ln.strip().startswith(("※", "⚠️", "지난번", "품종"))]
    if keep:
        html('<div class="notes">' + "<br>".join(keep) + "</div>")


def verdict(text: str) -> None:
    on = "비쌈" in text or "다름" in text
    html(f'<div class="verdict {"on" if on else ""}">{text}</div>')


def tab_price() -> None:
    with st.form("price", border=False):
        c1, c2 = st.columns([6, 1])
        text = c1.text_input("산 값", placeholder="거래처 · 배추 10kg 1망 · 9,000원", label_visibility="collapsed")
        go = c2.form_submit_button("판정", use_container_width=True)
    if go and text.strip():
        with st.spinner(""):
            r = api("POST", "/price", json={"text": text, "user_id": user_id()})
        verdict(r["verdict"])
        if r.get("ladder"):
            show(ladder_chart(r["ladder"]))
        notes(r["lines"])


def tab_news() -> None:
    with st.form("news", border=False):
        text = st.text_area("기사", height=96, placeholder="기사 문장", label_visibility="collapsed")
        go = st.form_submit_button("확인")
    if go and text.strip():
        with st.spinner(""):
            r = api("POST", "/news", json={"text": text})
        for c in r["checks"]:
            claim = c["claim"]
            stage = claim["stage"] + (" 추정" if claim["stage_guessed"] else "")
            html(f'<div class="quote">{claim["quote"]}</div>')
            html(f'<div class="verdict {"on" if "다름" in c["verdict"] else ""}">'
                 f'<span class="tag">{stage}</span>{c["verdict"]}</div>')
            if c.get("ladder"):
                show(ladder_chart(c["ladder"]))
            change = [ln.strip() for ln in c["lines"] if ln.strip().startswith(("등락률", "경락가로 읽으면"))]
            if change:
                html('<div class="notes">' + "<br>".join(change) + "</div>")
            notes(c["lines"])


def user_id() -> str:
    """구매 기록 주인. 주소의 ?u= 로 남겨 다시 열어도 같은 기록을 본다(로그인 없음)."""
    if "u" not in st.query_params:
        st.query_params["u"] = uuid.uuid4().hex[:12]
    return st.query_params["u"]


def tab_ask() -> None:
    st.session_state.setdefault("session_id", uuid.uuid4().hex)
    st.session_state.setdefault("chat", [])
    icons = {"user": ":material/person:", "assistant": ":material/eco:"}
    for role, text, trace in st.session_state.chat:
        with st.chat_message(role, avatar=icons[role]):
            st.markdown(text)
            if trace:
                st.caption(" → ".join(trace))
    if q := st.chat_input("질문"):
        st.session_state.chat.append(("user", q, None))
        with st.chat_message("user", avatar=icons["user"]):
            st.markdown(q)
        with st.chat_message("assistant", avatar=icons["assistant"]), st.spinner(""):
            r = api("POST", "/ask", json={"question": q, "session_id": st.session_state.session_id,
                                          "user_id": user_id()})
            st.markdown(r["answer"])
            st.caption(" → ".join(r["trace"]))
        st.session_state.chat.append(("assistant", r["answer"], r["trace"]))


head, pick = st.columns([5, 1])
head.markdown(f'<div class="mark">{(ASSETS / "logo.svg").read_text()}<span>Nong<i>Board</i></span></div>',
              unsafe_allow_html=True)
item = pick.selectbox("품목", [i["name"] for i in items()], label_visibility="collapsed")
t1, t2, t3, t4 = st.tabs(["브리핑", "산 값", "뉴스", "묻기"])
with t1:
    tab_brief(item)
with t2:
    tab_price()
with t3:
    tab_news()
with t4:
    tab_ask()
