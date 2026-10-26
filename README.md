# NongBoard

> 제작일: 2026-10-26

농산물 도매시장 가격이 「어떤 가격인지」를 실제 거래 데이터로 보여주는 에이전트.

- 어젯밤 경매 브리핑 + 평소와 다를 때만 알리는 이상 신호
- 내가 산 값 판정 — 같은 단위·같은 품종의 기준(KAMIS 도매 중품~상품, 경락가, KAMIS 소매) 대비 위치 (LLM 사용)
- 가격 뉴스 확인 — 기사 속 가격이 어느 유통 단계의 값인지 가려 실제 데이터와 대조 (LLM 사용)

가격 예측은 하지 않는다.

## 데이터
- 공공데이터포털 aT 도매시장 실시간 경매정보 (`katRealTime2`)
- KAMIS Open API (도매·소매·평년 기준선)

## 실행
```bash
cp .env.example .env
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python -m nongboard 배추                       # 어젯밤 경매 + 이상 신호 + KAMIS 기준선
.venv/bin/python -m nongboard news "<기사 문장>"          # 기사 속 가격이 어느 단계 값인지 대조
.venv/bin/python -m nongboard price "<구매 문장>"         # 내가 산 값이 같은 날 시세 대비 어디쯤인지
```

## 내가 산 값 판정
- 단계를 건너 단위를 환산하지 않는다. KAMIS 도매 규격(10kg 3포기)으로 1포기를 환산하면 6,933원인데 KAMIS 소매 1포기는 4,533원이었다(2026-10-23) — 소매 조사 포기가 더 작다
- 망·kg 으로 샀으면 KAMIS 도매(중도매인 판매가) 중품~상품 범위·어젯밤 경락가와, 포기로 샀으면 KAMIS 소매와 비교한다
- KAMIS 품종은 산 것의 품종, 없으면 어젯밤 경매 주력 품종에 맞춰 고른다 (같은 날 여름(고랭지)·가을이 함께 공시되는 시기가 있다)
- 품목별 지난 구매 단가를 `data/memory/purchases.json` 에 기억해 「지난번 대비」를 보여준다 (git 제외)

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
python3 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
.venv/bin/python -m pytest
```
네트워크 없이 `tests/fixtures/`의 실제 응답(키는 지움)으로 돈다.
