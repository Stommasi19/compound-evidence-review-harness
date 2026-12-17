"""Operator configuration. Model credentials never go through the web page."""

import os
from pathlib import Path
from urllib.parse import urlsplit

from .contracts import Verifier
from .providers import (
    FallbackVerifier,
    JevVerifier,
    OpenAICompatibleDrafter,
    OpenAICompatibleVerifier,
    UnavailableVerifier,
)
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


def model_endpoint() -> tuple[str, str] | None:
    base = os.getenv("REVIEW_BASE_URL", "https://api.openai.com/v1")
    host = urlsplit(base).hostname
    if host not in {"localhost", "127.0.0.1", "::1"} and not remote_evidence_allowed():
        return None
    provider_key = "ANTHROPIC_API_KEY" if host == "api.anthropic.com" else "OPENAI_API_KEY"
    return base, os.getenv("REVIEW_API_KEY") or os.getenv(provider_key, "")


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
