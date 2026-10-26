# NongBoard

> 제작일: 2026-10-26

농산물 도매시장 가격이 「어떤 가격인지」를 실제 거래 데이터로 보여주는 에이전트.

- 어젯밤 경매 브리핑 + 평소와 다를 때만 알리는 이상 신호
- 내가 산 값 판정 — 경락가·KAMIS 도매가·소매가 기준선 대비 위치
- 가격 뉴스 확인 — 기사 속 가격이 어느 유통 단계의 값인지 가려 실제 데이터와 대조

가격 예측은 하지 않는다.

## 데이터
- 공공데이터포털 aT 도매시장 실시간 경매정보 (`katRealTime2`)
- KAMIS Open API (도매·소매·평년 기준선)

## 실행
```bash
cp .env.example .env        # 키 입력
python3 -m nongboard 배추   # 어젯밤 경매 분포 + KAMIS 기준선
```

## 테스트
```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
.venv/bin/python -m pytest
```
네트워크 없이 `tests/fixtures/`의 실제 응답(키는 지움)으로 돈다.
