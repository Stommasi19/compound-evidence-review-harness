"""Operator configuration. Model credentials never go through the web page."""

import os
from pathlib import Path
from urllib.parse import urlsplit

from .contracts import Verifier
from .providers import JevVerifier, OpenAICompatibleDrafter, UnavailableVerifier
from .repository import SqliteRepository

PACKAGE = Path(__file__).parent
PUBLIC_DATA = PACKAGE / "data" / "decryptm.csv"


def public_repository() -> SqliteRepository:
    return SqliteRepository.from_csv(PUBLIC_DATA, "decryptM — curated Figure 1G example")


def configured_repository() -> SqliteRepository:
    path = os.getenv("EVIDENCE_FILE")
    if not path:
        return public_repository()
    return SqliteRepository.from_csv(Path(path), os.getenv("EVIDENCE_NAME") or Path(path).name)


def remote_evidence_allowed() -> bool:
    return not os.getenv("EVIDENCE_FILE") or os.getenv("EVIDENCE_ALLOW_REMOTE") == "1"


def configured_verifier() -> Verifier:
    key = os.getenv("TYPESAFE_API_KEY")
    if not key or not remote_evidence_allowed():
        return UnavailableVerifier()
    return JevVerifier(key, os.getenv("JEV_MODEL", "jev-latest"))


def configured_drafter() -> OpenAICompatibleDrafter | None:
    model = os.getenv("REVIEW_MODEL")
    if not model:
        return None
    base = os.getenv("REVIEW_BASE_URL", "https://api.openai.com/v1")
    if urlsplit(base).hostname not in {"localhost", "127.0.0.1", "::1"} and not remote_evidence_allowed():
        return None
    return OpenAICompatibleDrafter(base, model, os.getenv("OPENAI_API_KEY", ""))
