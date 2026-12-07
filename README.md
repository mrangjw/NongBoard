<p align="center"><img src="assets/social-preview.png" alt="NongBoard" width="640"></p>

# NongBoard

> 제작일: 2026-10-26

농산물 도매시장 가격이 「어떤 가격인지」를 실제 거래 데이터로 보여주는 에이전트.

- 어젯밤 경매 브리핑 + 평소와 다를 때만 알리는 이상 신호
- 내가 산 값 판정 — 같은 단위·같은 품종의 기준(KAMIS 도매 중품~상품, 경락가, KAMIS 소매) 대비 위치 (LLM 사용)
- 가격 뉴스 확인 — 기사 속 가격이 어느 유통 단계의 값인지 가려 실제 데이터와 대조 (LLM 사용)

가격 예측은 하지 않는다.

**품목 40개** — KAMIS 도매에 있고 가락시장 국산 경매에도 있는 품목 (`nongboard/catalog.py`)
- 채소 28: 배추·무·양파·대파·양배추·당근·가지·건고추·풋고추·홍고추·피망·파프리카·마늘·생강·오이·호박·토마토·방울토마토·수박·멜론·상추·시금치·깻잎·부추·미나리·얼갈이배추·열무·브로콜리
- 식량 2: 감자·고구마 / 특용 4: 땅콩·느타리버섯·새송이버섯·팽이버섯 / 과일 6: 사과·배·감귤·단감·포도·키위
- 뺀 것: 쌀 등 곡물(경매 없음), 콩·팥·참깨 등(경매 물량 미미), 바나나·망고 등(수입이라 국산 경매 없음)
- 경매·KAMIS 이름이 다른 품목은 품목표가 잇는다(경매 「참다래(키위)」 = KAMIS 「키위」). 「애호박」「샤인머스켓」처럼 품종으로 말해도 품목과 품종을 알아듣는다

로고의 사다리 칸은 유통 단계(경락·도매·소매), 빨간 칸은 내 값이 있는 단계다.

## 데이터
- 공공데이터포털 aT 도매시장 실시간 경매정보 (`katRealTime2`) — 어젯밤 경매
- 공공데이터포털 aT 경매원천정보 (`katOrigin`, 2020-01~) — 일별 패널(평소 범위·이상 신호)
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
| Memory | 대화는 LangGraph 체크포인터(thread_id, 서버는 SQLite), 구매 단가는 `PurchaseMemory`(SQLite, 사용자별) |
| RAG | `nongboard/agent/knowledge/*.md` 를 소제목 단위로 잘라 FAISS 검색 |

- 로컬은 Claude(`claude-opus-5-5`), AOAI 환경변수(`AOAI_ENDPOINT` 등)가 있으면 Azure OpenAI 로 자동 전환
- 임베딩: 플랫폼은 AOAI 임베딩, 로컬은 문자 n-gram 해시 + IDF(Anthropic 은 임베딩 API 가 없고 지식 조각이 21개뿐이라 내려받는 모델 없이 처리)
- Opus 5.5 는 강제 tool_choice 를 거절하고 LangChain `with_structured_output` 이 내부에서 그것을 써서, 구조화 출력은 SDK 구조화 출력(`llm.extract`)으로 받는다

## 내가 산 값 판정
- 단계를 건너 단위를 환산하지 않는다. KAMIS 도매 규격(10kg 3포기)으로 1포기를 환산하면 6,933원인데 KAMIS 소매 1포기는 4,533원이었다(2026-10-23) — 소매 조사 포기가 더 작다
- 망·kg 으로 샀으면 KAMIS 도매(중도매인 판매가) 중품~상품 범위·어젯밤 경락가와, 포기·개로 샀으면 같은 낱개 단위의 KAMIS 소매와 비교한다
- 낱개 묶음은 개당으로 나눈다(KAMIS 사과 소매 「10개」 → 1개). 애호박(도매 「20개」)처럼 도매도 낱개로 공시되는 품목은 거래처 구매를 도매 개당과 비교한다
- KAMIS 에 국산·수입 품종이 같이 오면 국산을 고른다(경매와 비교하므로)
- KAMIS 품종은 산 것의 품종, 없으면 어젯밤 경매 주력 품종에 맞춰 고른다 (같은 날 여름(고랭지)·가을이 함께 공시되는 시기가 있다)
- 품목별 지난 구매 단가를 사용자별로 `data/nongboard.db`(SQLite) 에 기억해 「지난번 대비」를 보여준다 (git 제외). 화면은 주소의 `?u=` 로 사용자를 구분한다(로그인 없음)

## 화면·서버
```bash
.venv/bin/streamlit run app/streamlit_app.py           # 화면 (API_URL 이 없으면 FastAPI 를 같은 프로세스에서 띄운다)
.venv/bin/uvicorn nongboard.api:app --port 8000        # 서버만 따로 띄울 때 → API_URL=http://127.0.0.1:8000
```
| 엔드포인트 | 내용 |
|---|---|
| `GET /brief/{item}` | 어젯밤 경매(낙찰 건별 점 포함)·이상 신호·KAMIS 기준선·단계별 평년 대비 |
| `POST /price` | 내가 산 값 판정 `{"text": ..., "user_id": ...}` |
| `POST /news` | 가격 뉴스 확인 `{"text": ...}` |
| `POST /ask` | 에이전트 `{"question": ..., "session_id": ..., "user_id": ...}` — 세션별 대화 기억 |
| `GET /items` | 품목 40개와 일별 패널 유무 |

- 탭 4개: 브리핑 · 산 값 · 뉴스 · 묻기
- 브리핑의 그림은 어젯밤 낙찰 건별 kg당 단가 × 낙찰 물량(실측). 물량가중 단가(실선)와 건수 단순평균(점선)
- 브리핑은 경매·KAMIS 조회를 동시에 돌리고(29초 → 5초), 화면에서 10분 캐시한다
- 경매·KAMIS 조회가 실패하면 마지막으로 성공한 브리핑을 「몇 시 기준」과 함께 보여준다

## Docker
```bash
docker compose up -d --build    # 화면 http://localhost:8501 · API http://127.0.0.1:8000/docs
```
| 컨테이너 | 하는 일 |
|---|---|
| api | FastAPI (키는 `.env`) |
| ui | Streamlit, `API_URL=http://api:8000` |
| updater | 매일 06:30(KST) 일별 패널 갱신 — 최근 2주 경매 원천을 다시 받아 덮어쓴다 (`scripts/scheduler.py`) |

- 세 컨테이너가 볼륨 하나(`/app/data`)를 같이 쓴다: 패널·구매 기록·대화 기록·캐시. 처음 뜰 때 이미지에 든 패널을 볼륨에 깔아 둔다
- 대화 기록 SQLite 저장은 `requirements-deploy.txt`(플랫폼 고정 버전 위에 `langgraph-checkpoint-sqlite` 만 추가)

## 배포 (AWS Lightsail)
- 서버: Lightsail 서울 1GB(월 $7) · Ubuntu 24.04 · Docker · 스왑 2GB · 고정 IP · 열린 포트 22·80 (API 8000 은 서버 안에서만)
- `DEPLOY_HOST=ubuntu@<서버 IP> DEPLOY_KEY=<키 파일> sh scripts/deploy.sh` — 소스를 보내 서버에서 빌드하고 다시 띄운다
- 공개 서버라 LLM 을 쓰는 요청(/ask·/price·/news)은 IP 당 하루 30회, 전체 하루 300회로 막는다(`LIMIT_PER_IP`·`LIMIT_TOTAL`, KST 자정에 풀림). 브리핑은 제한 없음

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
- 일별 기준 패널 `data/panel/<품목>_110001_daily.json.gz`: 매일 `python3 scripts/update_panels.py` 가 ① 있는 패널은 최근 2주를 다시 받아 덮어쓰고 ② 없는 품목은 2021년부터 주 단위로 이어 받는다
  - 공공데이터포털 하루 호출 한도(응답 429, 코드 22)에 걸리면 받은 데까지 `*.partial.json.gz` 에 남기고 다음 날 이어서. 오늘까지 다 차야 정식 패널이 되고, 그 전엔 그 품목의 평소 범위·알림을 켜지 않는다(몇 년치로는 「평소」가 아니다)
  - 받아 둔 원천 파일이 있으면 `python3 scripts/build_daily_panel.py --all <katOrigin 원천 루트>` 로 한 번에 만들거나 이어 받기 출발점을 깔아 둔다
- 알림 빈도 측정: `python3 scripts/backtest_signals.py 배추 2025-01-01 2025-12-31`

## 평가 (LLM 이 맡은 부분의 정확도)
```bash
.venv/bin/python evals/run.py              # 실제 LLM·API 호출 → evals/results/<시각>.md
```
숫자 환산·판정은 결정적이라 테스트가 맡고, 평가는 LLM 이 하는 일만 잰다. 문항은 `evals/cases/*.jsonl`(정답 포함, 40품목에 걸쳐 다른 이름·묶음 단위·단계 없는 기사 같은 까다로운 문장 포함).

| 평가 | 문항 | 결과 (2026-10-28, claude-opus-5-5) |
|---|---|---|
| 질문 분류 — 의도·품목 | 40 | 100% (3회 반복 모두) |
| 구매 문장 — 품목·비교 단위·단가·소매처 | 40 | 100% (3회 반복 모두) |
| 기사 문장 — 품목·가격·단계 | 20 | 100% (3회 반복 모두) |
| 에이전트 전체 — 도구 선택·검증 통과·예측 거절(별도 LLM 채점) | 12 | 100%, 응답 시간 중앙값 19초 |

- 첫 실행에서 잡은 것: 「수박 한 통」을 포기로 읽던 코드 버그(통 = 배추·양배추는 포기, 수박·멜론·호박은 개), 「4천원대」「5천원에 육박」 같은 표현을 가격으로 안 옮기던 추출 규칙 → 고친 뒤 3회 반복
- 한계: 문항은 직접 만든 것이고 실제 사용자 문장이 아니다. 플랫폼(AOAI) 모델로는 아직 돌리지 않았다

## 테스트
```bash
python3.12 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
.venv/bin/python -m pytest
```
네트워크·LLM 없이(가짜 모델 주입) `tests/fixtures/`의 실제 응답(키는 지움)으로 돈다.

## 라이선스
[MIT](LICENSE)
