"""공통 HTTP GET.

KAMIS 서버는 User-Agent 가 없거나 curl 기본값이면 응답하지 않고 연결을 붙잡아 둔다
(2026-10-26 실측: 타임아웃 → 프로그램 이름을 밝히자 0.9초 응답). 그래서 모든 요청에
이 클라이언트의 이름을 그대로 밝힌다.
"""
import json
import time
import urllib.error
import urllib.request

USER_AGENT = "NongBoard/0.1 (public agri-price data client)"


def get_json(url: str, timeout: float = 60, retry: int = 3) -> dict:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    for attempt in range(retry):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return json.load(r)
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError):
            if attempt == retry - 1:
                raise
            time.sleep(2**attempt)
    return {}
