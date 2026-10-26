"""LLM 호출은 이 모듈 하나로 모은다.

호출하는 쪽은 `extract(system, text, schema) -> dict` 만 안다. 로컬은 Claude, 부트캠프
플랫폼은 Azure OpenAI 처럼 구현체만 바꿔 끼운다. 테스트는 가짜 구현체를 넣는다.
"""
import json
from typing import Protocol

from . import config

MODEL = "claude-opus-5-5"


class LLM(Protocol):
    def extract(self, system: str, text: str, schema: dict) -> dict: ...


class Refused(RuntimeError):
    pass


class ClaudeLLM:
    def __init__(self, model: str = MODEL, effort: str = "low"):
        import anthropic

        config.load_env()
        self.client = anthropic.Anthropic()
        self.model = model
        self.effort = effort

    def extract(self, system: str, text: str, schema: dict) -> dict:
        # 거절되면 서버가 같은 요청을 대체 모델로 다시 돌린다(fallbacks="default")
        response = self.client.beta.messages.create(
            model=self.model,
            max_tokens=16000,
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
            system=system,
            messages=[{"role": "user", "content": text}],
            output_config={"effort": self.effort, "format": {"type": "json_schema", "schema": schema}},
        )
        if response.stop_reason == "refusal":
            raise Refused(getattr(response.stop_details, "explanation", None) or "거절됨")
        body = next(b.text for b in response.content if b.type == "text")
        return json.loads(body)
