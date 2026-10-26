"""대화 모델·임베딩 선택. 플랫폼(AOAI 환경변수 있음)이면 Azure, 아니면 로컬 Claude + 해시 임베딩."""
import hashlib
import math
import re

from langchain_core.embeddings import Embeddings

from .. import llm

CLAUDE_MODEL = llm.MODEL


def chat_model(effort: str = "low"):
    if llm.on_azure():
        from langchain_openai import AzureChatOpenAI

        return AzureChatOpenAI(
            azure_deployment=llm._env("AOAI_DEPLOY_GPT4O_MINI", "AOAI_MODEL_GPT41"), **llm.azure_kwargs())
    from langchain_anthropic import ChatAnthropic

    llm.config.load_env()
    # 설치된 SDK 는 effort 인자를 받지 않아 output_config 로 넘긴다
    return ChatAnthropic(model=CLAUDE_MODEL, max_tokens=16000, model_kwargs={"output_config": {"effort": effort}})


class HashEmbeddings(Embeddings):
    """로컬 개발용 임베딩. 문자 2~3-gram 을 해시해 고정 차원 벡터로 만들고 IDF 로 가중한다.

    Anthropic 은 임베딩 API 가 없고, 지식 문서가 수십 조각뿐이라 모델을 내려받지 않고도
    키워드가 겹치는 문서를 찾는 데 충분하다. 「배추」처럼 모든 문서에 나오는 조각은 IDF 로
    눌러야 질문의 핵심어(평년·예측 등)가 산다. 플랫폼에선 AOAI 임베딩으로 바뀐다.
    """

    def __init__(self, dim: int = 4096):
        self.dim = dim
        self.idf: dict[int, float] = {}

    def _grams(self, text: str) -> list[int]:
        text = re.sub(r"\s+", " ", text.lower())
        out = []
        for n in (2, 3):
            for i in range(len(text) - n + 1):
                gram = text[i:i + n]
                if gram.strip() and " " not in gram:
                    out.append(int.from_bytes(hashlib.md5(gram.encode()).digest()[:4], "little") % self.dim)
        return out

    def _vec(self, grams: list[int]) -> list[float]:
        v = [0.0] * self.dim
        for g in grams:
            v[g] += self.idf.get(g, 1.0)
        norm = math.sqrt(sum(x * x for x in v)) or 1.0
        return [x / norm for x in v]

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        grams = [self._grams(t) for t in texts]
        df: dict[int, int] = {}
        for gs in grams:
            for g in set(gs):
                df[g] = df.get(g, 0) + 1
        self.idf = {g: math.log((1 + len(texts)) / (1 + c)) + 1 for g, c in df.items()}
        return [self._vec(gs) for gs in grams]

    def embed_query(self, text: str) -> list[float]:
        return self._vec(self._grams(text))


def embeddings() -> Embeddings:
    if llm.on_azure():
        from langchain_openai import AzureOpenAIEmbeddings

        return AzureOpenAIEmbeddings(
            azure_deployment=llm._env("AOAI_DEPLOY_EMBED_3_LARGE", "AOAI_DEPLOY_EMBED_3_SMALL", "AOAI_DEPLOY_EMBED_ADA"),
            **llm.azure_kwargs())
    return HashEmbeddings()
