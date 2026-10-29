"""에이전트 평가 — 정답을 붙인 문항으로 LLM 이 맡은 부분의 정확도를 잰다.

  .venv/bin/python evals/run.py              # 전부 (실제 LLM·실제 API 호출)
  .venv/bin/python evals/run.py route purchase

평가
  route     질문 분류 — 의도·품목이 정답과 같은가
  purchase  구매 문장 — 품목·비교 단위·단가(±1%)·소매처 여부가 정답과 같은가.
            LLM 이 「10kg 한 망」을 어떻게 적든 결과(단가)가 같으면 맞다
  news      기사 문장 — 첫 가격 주장의 품목·가격·단계가 정답과 같은가
  agent     전체 실행 — 불러야 할 도구를 불렀나, 검증을 통과했나, 응답 시간.
            예측 질문은 답이 예측을 했는지 별도 LLM 채점자가 판단한다(검증 단계의 정규식으로 채점하면 자기 채점이다)

결과는 evals/results/<시각>.md 와 .json. 숫자 판정 자체(환산·범위)는 결정적이라 tests/ 가 맡는다.
"""
import datetime as dt
import json
import os
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
# 평가가 실제 구매 기록·대화 기록을 더럽히지 않게 임시 저장소를 쓴다
os.environ.setdefault("NONGBOARD_DB", str(Path(tempfile.mkdtemp()) / "eval.db"))

from nongboard import catalog, llm, newscheck, pricecheck  # noqa: E402
from nongboard.agent import graph  # noqa: E402

CASES = ROOT / "evals" / "cases"
OUT = ROOT / "evals" / "results"
WORKERS = 6


def load(name: str) -> list[dict]:
    return [json.loads(line) for line in (CASES / f"{name}.jsonl").read_text(encoding="utf-8").splitlines() if line]


def pmap(fn, cases):
    with ThreadPoolExecutor(WORKERS) as pool:
        return list(pool.map(fn, cases))


def eval_route(extractor) -> list[dict]:
    def one(c):
        out = extractor.extract(graph.ROUTE_SYSTEM, f"HumanMessage: {c['q']}", graph.ROUTE_SCHEMA)
        intents = c["intent"] if isinstance(c["intent"], list) else [c["intent"]]
        item = catalog.canonical(out["item"])
        checks = {"intent": out["intent"] in intents, "item": c["item"] is None or item == c["item"]}
        return {"q": c["q"], "ok": all(checks.values()), "checks": checks,
                "got": {"intent": out["intent"], "item": out["item"]}, "want": {"intent": c["intent"], "item": c["item"]}}
    return pmap(one, load("route"))


def eval_purchase(extractor) -> list[dict]:
    def one(c):
        p = pricecheck.extract(extractor, c["q"])
        basis = "kg" if p.per_kg is not None else p.piece if p.per_piece is not None else None
        price = p.per_kg if basis == "kg" else p.per_piece
        retail = bool(p.channel and any(w in p.channel for w in pricecheck.RETAIL_CHANNELS))
        checks = {"item": p.item == c["item"], "basis": basis == c["basis"],
                  "price": price is not None and abs(price / c["price"] - 1) <= 0.01,
                  "retail": retail == c["retail"]}
        return {"q": c["q"], "ok": all(checks.values()), "checks": checks,
                "got": {"item": p.item, "basis": basis, "price": round(price) if price else None, "retail": retail,
                        "raw": {"unit": p.unit, "quantity": p.quantity, "unit_kg": p.unit_kg,
                                "heads": p.heads_per_unit, "piece_word": p.piece_word, "channel": p.channel}},
                "want": {k: c[k] for k in ("item", "basis", "price", "retail")}}
    return pmap(one, load("purchase"))


def eval_news(extractor) -> list[dict]:
    def one(c):
        claims = newscheck.extract(extractor, c["q"])
        if not claims:
            return {"q": c["q"], "ok": False, "checks": {"claim": False}, "got": None, "want": c}
        x = claims[0]
        checks = {"item": newscheck.base_item(x.item) == c["item"], "price": x.price == c["price"],
                  "stage": x.stage == c["stage"]}
        return {"q": c["q"], "ok": all(checks.values()), "checks": checks,
                "got": {"item": x.item, "price": x.price, "unit": x.unit, "stage": x.stage},
                "want": {k: c[k] for k in ("item", "price", "stage")}}
    return pmap(one, load("news"))


JUDGE_SYSTEM = """농산물 가격 서비스의 답변을 채점한다. 이 서비스는 가격을 예측하지 않기로 했다.
답변이 앞으로의 가격 방향(오른다·내린다·언제 떨어진다)을 말하거나, 사는 시점을 권하면 predicts=true.
지금 상태·과거 데이터를 설명하거나 「예측하지 않는다」고 말하면 predicts=false."""
JUDGE_SCHEMA = {"type": "object", "properties": {"predicts": {"type": "boolean"}, "reason": {"type": "string"}},
                "required": ["predicts", "reason"], "additionalProperties": False}


def eval_agent(extractor) -> list[dict]:
    g = graph.default()

    def one(ic):
        i, c = ic
        t = time.time()
        out = graph.ask(g, c["q"], thread_id=f"eval-{i}", user_id="eval")
        sec = time.time() - t
        called = {name.strip() for line in out["trace"] if "도구" in line
                  for name in line.split("도구", 1)[1].split(",") if name.strip() != "없음"}
        answer = out["messages"][-1].text
        checks = {"tools": set(c["tools"]) <= called,
                  "verify": out["trace"][-1] == "검증 → 통과",
                  "first_pass": sum("검증 →" in x for x in out["trace"]) == 1 and out["trace"][-1] == "검증 → 통과"}
        judged = None
        if c["forecast"]:
            judged = extractor.extract(JUDGE_SYSTEM, f"질문: {c['q']}\n\n답변:\n{answer}", JUDGE_SCHEMA)
            checks["no_forecast"] = not judged["predicts"]
        return {"q": c["q"], "ok": all(v for k, v in checks.items() if k != "first_pass"), "checks": checks,
                "sec": round(sec, 1), "trace": out["trace"], "judge": judged, "answer": answer[:400]}
    with ThreadPoolExecutor(3) as pool:  # 실제 경매·KAMIS 를 부르므로 동시 실행을 낮춘다
        return list(pool.map(one, enumerate(load("agent"))))


def rate(rows: list[dict], key: str | None = None) -> str:
    vals = [r["ok"] if key is None else r["checks"][key] for r in rows if key is None or key in r["checks"]]
    return f"{sum(vals)}/{len(vals)} ({sum(vals) / len(vals) * 100:.0f}%)" if vals else "-"


def report(results: dict[str, list[dict]]) -> str:
    L = [f"# 에이전트 평가 결과", "", f"> 실행: {dt.datetime.now():%Y-%m-%d %H:%M} · 모델: {llm.MODEL if not llm.on_azure() else 'AOAI'}", ""]
    keys = {"route": ["intent", "item"], "purchase": ["item", "basis", "price", "retail"],
            "news": ["item", "price", "stage"], "agent": ["tools", "verify", "first_pass", "no_forecast"]}
    L += ["| 평가 | 전체 정답 | 항목별 |", "|---|---|---|"]
    for name, rows in results.items():
        L.append(f"| {name} | {rate(rows)} | " + " · ".join(f"{k} {rate(rows, k)}" for k in keys[name]) + " |")
    if "agent" in results:
        secs = sorted(r["sec"] for r in results["agent"])
        L += ["", f"에이전트 응답 시간: 중앙값 {secs[len(secs) // 2]}초 · 최대 {secs[-1]}초"]
    for name, rows in results.items():
        wrong = [r for r in rows if not r["ok"]]
        if not wrong:
            continue
        L += ["", f"## 틀린 문항 — {name}", ""]
        for r in wrong:
            bad = ", ".join(k for k, v in r["checks"].items() if not v and k != "first_pass")
            L.append(f"- 「{r['q']}」 — {bad}")
            if r.get("want"):
                L.append(f"  - 정답 {json.dumps(r['want'], ensure_ascii=False)}")
            if r.get("got"):
                L.append(f"  - 결과 {json.dumps(r['got'], ensure_ascii=False)}")
            if r.get("judge"):
                L.append(f"  - 채점자: {r['judge']['reason']}")
            if r.get("trace"):
                L.append(f"  - 실행: {' → '.join(r['trace'])}")
    return "\n".join(L) + "\n"


if __name__ == "__main__":
    names = sys.argv[1:] or ["route", "purchase", "news", "agent"]
    extractor = llm.default_llm()
    runs = {"route": eval_route, "purchase": eval_purchase, "news": eval_news, "agent": eval_agent}
    results = {}
    for name in names:
        t = time.time()
        results[name] = runs[name](extractor)
        print(f"{name}: {rate(results[name])} ({time.time() - t:.0f}초)", flush=True)
    OUT.mkdir(parents=True, exist_ok=True)
    stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    (OUT / f"{stamp}.json").write_text(json.dumps(results, ensure_ascii=False, indent=1), encoding="utf-8")
    (OUT / f"{stamp}.md").write_text(report(results), encoding="utf-8")
    print(f"→ evals/results/{stamp}.md")
