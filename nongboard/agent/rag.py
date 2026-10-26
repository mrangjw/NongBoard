"""지식 문서 검색 — `knowledge/*.md` 를 소제목(##) 단위로 잘라 FAISS 에 넣는다."""
import re
from pathlib import Path

from langchain_community.vectorstores import FAISS
from langchain_core.documents import Document
from langchain_core.embeddings import Embeddings

KNOWLEDGE = Path(__file__).parent / "knowledge"


def chunks(folder: Path = KNOWLEDGE) -> list[Document]:
    docs = []
    for path in sorted(folder.glob("*.md")):
        text = path.read_text(encoding="utf-8")
        title = (re.search(r"^# (.+)$", text, re.M) or [None, path.stem])[1]
        for section in re.split(r"^## ", text, flags=re.M)[1:]:
            heading, _, body = section.partition("\n")
            docs.append(Document(
                page_content=f"{heading.strip()}\n{body.strip()}",
                metadata={"source": path.name, "title": title, "section": heading.strip()},
            ))
    return docs


def build(embeddings: Embeddings, folder: Path = KNOWLEDGE) -> FAISS:
    return FAISS.from_documents(chunks(folder), embeddings)


def search(store: FAISS, query: str, k: int = 3) -> str:
    hits = store.similarity_search(query, k=k)
    return "\n\n".join(f"[{d.metadata['source']} · {d.metadata['section']}]\n{d.page_content}" for d in hits)
