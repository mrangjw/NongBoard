"""`.env` 읽기. 외부 의존성 없이 KEY=VALUE 만 파싱한다."""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def load_env(path: Path = ROOT / ".env") -> None:
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


def require(name: str) -> str:
    load_env()
    v = os.environ.get(name, "")
    if not v:
        raise SystemExit(f"{name} 가 비어 있다 — .env 를 확인할 것")
    return v


def get(name: str) -> str:
    load_env()
    return os.environ.get(name, "")
