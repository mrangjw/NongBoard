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


def _env(*names: str, default: str | None = None) -> str | None:
    import os

    config.load_env()
    return next((os.environ[n] for n in names if os.environ.get(n)), default)


def on_azure() -> bool:
    """부트캠프 플랫폼처럼 AOAI 환경변수가 있으면 Azure, 아니면 로컬 Claude.
    NONGBOARD_LLM=anthropic|azure 로 고정할 수 있다(플랫폼엔 AOAI 변수가 미리 들어 있다)."""
    choice = (_env("NONGBOARD_LLM") or "").lower()
    if choice in ("anthropic", "azure"):
        return choice == "azure"
    return bool(_env("AOAI_ENDPOINT", "AZURE_OPENAI_ENDPOINT"))


def azure_deployment() -> str | None:
    """플랫폼 배포 모델. gpt-4.1 만 질문 분류까지 맞혔다(2026-11-02 플랫폼 실측, 4o·4o-mini·4.1-mini 는 시세 질문을 price 로 보냄)."""
    return _env("NONGBOARD_AZURE_DEPLOY", "AOAI_DEPLOY_GPT41", "AOAI_DEPLOY_GPT4O_MINI")


def azure_kwargs() -> dict:
    return {
        "azure_endpoint": _env("AOAI_ENDPOINT", "AZURE_OPENAI_ENDPOINT"),
        "api_key": _env("AOAI_API_KEY", "AZURE_OPENAI_API_KEY"),
        "api_version": _env("AOAI_API_VERSION", "OPENAI_API_VERSION", default="2024-10-21"),
    }


class AzureLLM:
    """플랫폼용. JSON Schema 구조화 출력은 AzureChatOpenAI 의 json_schema 방식으로 받는다."""

    def __init__(self, deployment: str | None = None):
        from langchain_openai import AzureChatOpenAI

        self.chat = AzureChatOpenAI(
            azure_deployment=deployment or azure_deployment(),
            **azure_kwargs())

    def extract(self, system: str, text: str, schema: dict) -> dict:
        structured = self.chat.with_structured_output(
            {"name": "extract", "schema": schema, "strict": True}, method="json_schema")
        return structured.invoke([("system", system), ("user", text)])


def default_llm() -> LLM:
    return AzureLLM() if on_azure() else ClaudeLLM()
