<p align="center"><img src="assets/social-preview.png" alt="NongBoard" width="640"></p>

# NongBoard

> 제작일: 2026-10-26

농산물 도매시장 가격이 「어떤 가격인지」를 실제 거래 데이터로 보여주는 에이전트.

- 어젯밤 경매 브리핑 + 평소와 다를 때만 알리는 이상 신호
- 내가 산 값 판정 — 같은 단위·같은 품종의 기준(KAMIS 도매 중품~상품, 경락가, KAMIS 소매) 대비 위치 (LLM 사용)
- 가격 뉴스 확인 — 기사 속 가격이 어느 유통 단계의 값인지 가려 실제 데이터와 대조 (LLM 사용)

가격 예측은 하지 않는다.

로고의 사다리 칸은 유통 단계(경락·도매·소매), 빨간 칸은 내 값이 있는 단계다.

## 데이터
- 공공데이터포털 aT 도매시장 실시간 경매정보 (`katRealTime2`)
- KAMIS Open API (도매·소매·평년 기준선)

## 문서
- 부트캠프 최종과제 기획서: [`docs/bootcamp/기획서.md`](docs/bootcamp/기획서.md) — 그림 원본(Mermaid)은 `docs/bootcamp/diagrams/`, 다시 그리기 `sh docs/bootcamp/diagrams/render.sh`

## 실행
```bash
cp .env.example .env
python3.12 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python -m nongboard 배추                       # 어젯밤 경매 + 이상 신호 + KAMIS 기준선
.venv/bin/python -m nongboard news "<기사 문장>"          # 기사 속 가격이 어느 단계 값인지 대조
.venv/bin/python -m nongboard price "<구매 문장>"         # 내가 산 값이 같은 날 시세 대비 어디쯤인지
.venv/bin/python -m nongboard ask "<질문>"                # 에이전트에게 자연어로 묻기
```

## 에이전트 구조 (LangGraph)
```
질문 → [질의 해석] → [브리핑 | 구매가 판정 | 뉴스 확인 | 해설] 에이전트 → [검증] → 답
                              (ReAct 로 도구 호출)            ↑ 실패 시 사유를 붙여 1회 재작성
```
| 구성 | 내용 |
|---|---|
| 질의 해석 | 의도(brief/price/news/knowledge)·품목을 구조화 출력으로 가른다 |
| 담당 에이전트 4개 | 역할별 시스템 프롬프트와 도구 묶음이 다른 ReAct 에이전트 (`langchain.agents.create_agent`) |
| 도구 7개 | 어젯밤 경매 · KAMIS 기준선 · 이상 신호 · 구매 판정 · 구매 기록 · 뉴스 확인 · 지식 검색 |
| 검증 | 답의 숫자가 이 대화의 도구 결과나 사용자 말에 있는지 코드로 대조, 전망 문장 차단 |
| Memory | 대화는 LangGraph 체크포인터(thread_id), 구매 단가는 `PurchaseMemory` |
| RAG | `nongboard/agent/knowledge/*.md` 를 소제목 단위로 잘라 FAISS 검색 |

- 로컬은 Claude(`claude-opus-5-5`), AOAI 환경변수(`AOAI_ENDPOINT` 등)가 있으면 Azure OpenAI 로 자동 전환
- 임베딩: 플랫폼은 AOAI 임베딩, 로컬은 문자 n-gram 해시 + IDF(Anthropic 은 임베딩 API 가 없고 지식 조각이 21개뿐이라 내려받는 모델 없이 처리)
- Opus 5.5 는 강제 tool_choice 를 거절하고 LangChain `with_structured_output` 이 내부에서 그것을 써서, 구조화 출력은 SDK 구조화 출력(`llm.extract`)으로 받는다

## 내가 산 값 판정
- 단계를 건너 단위를 환산하지 않는다. KAMIS 도매 규격(10kg 3포기)으로 1포기를 환산하면 6,933원인데 KAMIS 소매 1포기는 4,533원이었다(2026-10-23) — 소매 조사 포기가 더 작다
- 망·kg 으로 샀으면 KAMIS 도매(중도매인 판매가) 중품~상품 범위·어젯밤 경락가와, 포기로 샀으면 KAMIS 소매와 비교한다
- KAMIS 품종은 산 것의 품종, 없으면 어젯밤 경매 주력 품종에 맞춰 고른다 (같은 날 여름(고랭지)·가을이 함께 공시되는 시기가 있다)
- 품목별 지난 구매 단가를 `data/memory/purchases.json` 에 기억해 「지난번 대비」를 보여준다 (git 제외)

## 화면·서버
```bash
.venv/bin/streamlit run app/streamlit_app.py           # 화면 (API_URL 이 없으면 FastAPI 를 같은 프로세스에서 띄운다)
.venv/bin/uvicorn nongboard.api:app --port 8000        # 서버만 따로 띄울 때 → API_URL=http://127.0.0.1:8000
```
| 엔드포인트 | 내용 |
|---|---|
| `GET /brief/{item}` | 어젯밤 경매(낙찰 건별 점 포함)·이상 신호·KAMIS 기준선·단계별 평년 대비 |
| `POST /price` | 내가 산 값 판정 `{"text": ...}` |
| `POST /news` | 가격 뉴스 확인 `{"text": ...}` |
| `POST /ask` | 에이전트 `{"question": ..., "session_id": ...}` — 세션별 대화 기억 |

- 탭 4개: 브리핑 · 산 값 · 뉴스 · 묻기
- 브리핑의 그림은 어젯밤 낙찰 건별 kg당 단가 × 낙찰 물량(실측). 물량가중 단가(실선)와 건수 단순평균(점선)
- 브리핑은 경매·KAMIS 조회를 동시에 돌리고(29초 → 5초), 화면에서 10분 캐시한다

## 가격 뉴스 확인
- LLM(`claude-opus-5-5`)은 기사에 **적힌 것만** 뽑는다: 품목·가격·단위·단계를 가리키는 말·등락률과 기준
- 단계 보정·단위 환산·대조·판정은 코드가 한다. LLM 은 숫자를 만들거나 판정하지 않는다
- 기사가 단계를 밝히지 않으면 단위로 추정하고, 도매로 추정한 경우 경락가로 읽은 결과도 함께 보여준다
- 같은 날 소매·도매·경락을 평년 대비로 나란히 보여준다 (단계마다 방향이 다를 수 있다)
- LLM 호출은 `nongboard/llm.py` 하나로 모여 있어 구현체를 바꿔 끼울 수 있다

## 이상 신호의 기준
- 비교 대상: 직전 5개 연도, 같은 날짜 ±3주, **같은 요일** 영업일 (토요일 밤은 경매가 거의 없고 일요일 밤은 큰 경매라 요일을 맞춘다)
- 평년: 연도별 평균 5개에서 최고·최저를 뺀 3개 평균 (KAMIS 평년과 같은 방식)
- 상태: 같은 시기 분포의 하위 5% 밖이면 「낮음」, 상위 5% 밖이면 「높음」
- 알림: 최근 3영업일에 없던 상태가 나타난 날만 (2024~2025 적용 시 영업일의 15~18%)
- 일별 기준 패널: `python3 scripts/build_daily_panel.py <katOrigin 원천 폴더>` → `data/panel/`
- 알림 빈도 측정: `python3 scripts/backtest_signals.py 배추 2025-01-01 2025-12-31`

## 테스트
```bash
python3.12 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
.venv/bin/python -m pytest
```
네트워크·LLM 없이(가짜 모델 주입) `tests/fixtures/`의 실제 응답(키는 지움)으로 돈다.
