"""Runtime configuration. Secrets arrive from the environment, never from source."""

import json
import os
from dataclasses import dataclass, field
from pathlib import Path

from .contracts import Principal

DEFAULT_TENANT_TOOLS = {
    "learning-lab": ["lookup_order", "search_kb", "create_ticket"],
    "partner-tenant": ["lookup_order", "search_kb"],
}


@dataclass(frozen=True)
class Settings:
    database_url: str
    auth_keys: dict[str, Principal]
    tenant_tools: dict[str, frozenset[str]] = field(default_factory=dict)
    policy_version: str = "2026-12-03.1"
    max_body_bytes: int = 65536
    max_arguments_bytes: int = 8192
    max_argument_depth: int = 6
    default_deadline_seconds: float = 2.0
    max_deadline_seconds: float = 10.0
    max_retries_cap: int = 2
    backoff_base_seconds: float = 0.1
    backoff_cap_seconds: float = 1.0
    rate_limit_capacity: float = 30.0
    rate_limit_refill_per_second: float = 0.5
    stale_after_seconds: float = 120.0
    fixtures_dir: Path = Path(__file__).resolve().parents[1] / "fixtures"

    @classmethod
    def from_env(cls) -> "Settings":
        keys = json.loads(os.environ["AUTH_KEYS"])
        if not isinstance(keys, dict) or not keys:
            raise ValueError("AUTH_KEYS must be a non-empty object")
        if any(len(key) < 32 or key.startswith("replace-") for key in keys):
            raise ValueError("Every API key must be random and at least 32 characters")
        tenants = json.loads(os.getenv("TENANT_TOOL_ALLOWLIST") or json.dumps(DEFAULT_TENANT_TOOLS))
        return cls(
            database_url=os.environ["DATABASE_URL"],
            auth_keys={key: Principal.model_validate(value) for key, value in keys.items()},
            tenant_tools={name: frozenset(tools) for name, tools in tenants.items()},
            rate_limit_capacity=float(os.getenv("RATE_LIMIT_CAPACITY", "30")),
            rate_limit_refill_per_second=float(os.getenv("RATE_LIMIT_REFILL_PER_SECOND", "0.5")),
        )
