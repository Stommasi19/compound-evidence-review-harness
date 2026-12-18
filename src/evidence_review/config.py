"""Operator configuration. Model credentials never go through the web page."""

from contextlib import contextmanager
import os
from pathlib import Path
from tempfile import TemporaryDirectory

from .assays import AssayRepository, build_snapshot, read_table
from .contracts import Verifier
from .km12 import km12_repository
from .providers import (
    LOCAL_MODEL_HOSTS,
    FallbackVerifier,
    JevVerifier,
    OpenAICompatibleDrafter,
    OpenAICompatibleVerifier,
    UnavailableVerifier,
    model_url,
)
from .repository import SqliteRepository

PACKAGE = Path(__file__).parent
PUBLIC_DATA = PACKAGE / "data" / "public.csv"
PUBLIC_ASSAYS = PACKAGE / "data" / "bindingdb.csv"


def public_repository() -> SqliteRepository:
    return SqliteRepository.from_csv(PUBLIC_DATA, "Curated public evidence")


@contextmanager
def recorder_repository(dataset: str = "public"):
    """The signed-in recorder can only open bundled sources, never an operator's private database."""
    if dataset in {"public", "km12"}:
        repo = km12_repository() if dataset == "km12" else public_repository()
        try:
            yield repo
        finally:
            repo.close()
        return
    if dataset != "bindingdb":
        raise ValueError("Unknown public recording dataset.")
    with TemporaryDirectory() as tmp:
        path = Path(tmp) / "public.sqlite3"
        build_snapshot(path, [read_table(PUBLIC_ASSAYS)])
        repository = AssayRepository(path, "BindingDB · published reference panel")
        try:
            yield repository
        finally:
            repository.close()


def configured_repository() -> SqliteRepository | AssayRepository:
    path = os.getenv("EVIDENCE_FILE")
    db = os.getenv("EVIDENCE_DB")
    if db and path:
        raise ValueError("Choose EVIDENCE_DB or EVIDENCE_FILE, not both.")
    if db:
        return AssayRepository(Path(db), os.getenv("EVIDENCE_NAME") or Path(db).name)
    if not path:
        return public_repository()
    return SqliteRepository.from_csv(Path(path), os.getenv("EVIDENCE_NAME") or Path(path).name)


def remote_evidence_allowed() -> bool:
    return not (os.getenv("EVIDENCE_FILE") or os.getenv("EVIDENCE_DB")) or os.getenv("EVIDENCE_ALLOW_REMOTE") == "1"


def model_endpoint() -> tuple[str, str] | None:
    base = os.getenv("REVIEW_BASE_URL", "https://api.openai.com/v1")
    url = model_url(base)
    if not url or (url.host not in LOCAL_MODEL_HOSTS and not remote_evidence_allowed()):
        return None
    key = os.getenv("REVIEW_API_KEY", "")
    if not key and url.scheme == "https" and url.port is None:
        if url.host == "api.openai.com":
            key = os.getenv("OPENAI_API_KEY", "")
        elif url.host == "api.anthropic.com":
            key = os.getenv("ANTHROPIC_API_KEY", "")
    return base, key


def configured_verifier() -> Verifier:
    model = os.getenv("REVIEW_VERIFIER_MODEL") or os.getenv("REVIEW_MODEL")
    endpoint = model_endpoint() if model else None
    fallback = OpenAICompatibleVerifier(endpoint[0], model, endpoint[1]) if endpoint and model else None
    key = os.getenv("TYPESAFE_API_KEY")
    if key and remote_evidence_allowed():
        primary = JevVerifier(key, os.getenv("JEV_MODEL", "jev-latest"))
        return FallbackVerifier(primary, fallback) if fallback else primary
    return fallback or UnavailableVerifier()


def configured_drafter() -> OpenAICompatibleDrafter | None:
    model = os.getenv("REVIEW_MODEL")
    if not model:
        return None
    endpoint = model_endpoint()
    if not endpoint:
        return None
    base, key = endpoint
    return OpenAICompatibleDrafter(base, model, key)
