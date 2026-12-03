"""Shared result type for gateway policies. A policy either allows or denies with a stable code."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Verdict:
    allowed: bool
    code: str | None = None
    reason: str = ""

    @classmethod
    def allow(cls, reason: str = "allowed by policy") -> "Verdict":
        return cls(allowed=True, reason=reason)

    @classmethod
    def deny(cls, code: str, reason: str) -> "Verdict":
        return cls(allowed=False, code=code, reason=reason)
