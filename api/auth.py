"""Pluggable auth boundary (NFR §4).

Handlers and the engine receive an authenticated principal and contain no auth
logic. Stage 1 (this file): static bearer tokens from service config — same
header shape as every Shipium API. Stage 2 swaps this adapter for JWT validation
against the platform auth service; one adapter changes, nothing else.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional, Protocol


@dataclass(frozen=True)
class Principal:
    """Consumed only for rate limiting and logging in v1 (tenant-independent)."""

    name: str


class AuthAdapter(Protocol):
    def authenticate(self, authorization_header: Optional[str]) -> Optional[Principal]:
        """→ Principal, or None if unauthenticated."""


class StaticTokenAuth:
    """Stage 1: distinct token per demo audience, individually revocable.

    ``tokens`` maps token → audience label. No real customer data flows through
    deployments using this adapter (NFR §4 POC constraint).
    """

    def __init__(self, tokens: dict[str, str]):
        self._tokens = dict(tokens)

    def authenticate(self, authorization_header: Optional[str]) -> Optional[Principal]:
        if not authorization_header or not authorization_header.startswith("Bearer "):
            return None
        token = authorization_header[len("Bearer "):].strip()
        label = self._tokens.get(token)
        return Principal(name=label) if label else None
