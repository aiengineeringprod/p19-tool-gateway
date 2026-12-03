"""Tool adapter base. Every adapter declares an MCP-style definition and runs behind the gateway.

Adapters never see raw HTTP requests. They receive validated arguments and a tenant-scoped
context. Fault injection (`simulate`) is applied here, so every adapter exercises the same
timeout, retry and unknown-outcome paths.
"""

import asyncio
import functools
import json
from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path
from typing import Any, ClassVar, Literal

FIXTURES_DIR = Path(__file__).resolve().parents[2] / "fixtures"


class TransientToolError(Exception):
    """The dependency was temporarily unavailable. Safe to retry only for read tools."""


class ToolFailure(Exception):
    """A non-transient tool failure. The message is fixed and never includes arguments."""

    def __init__(self, code: str, message: str):
        self.code = code
        self.message = message
        super().__init__(code)


@dataclass(frozen=True)
class ToolOutput:
    text: str
    structured: dict[str, Any]


@dataclass
class ToolContext:
    tenant_id: str
    caller_id: str
    idempotency_key: str
    attempt: int
    simulate: str
    store: Any


@functools.cache
def load_fixture(name: str) -> Any:
    return json.loads((FIXTURES_DIR / name).read_text(encoding="utf-8"))


async def _inject_fault(simulate: str, attempt: int) -> None:
    if simulate == "transient_once" and attempt == 1:
        raise TransientToolError("simulated transient failure")
    if simulate == "unavailable":
        raise TransientToolError("simulated dependency outage")
    if simulate == "timeout":
        await asyncio.sleep(3600)  # cancelled by the gateway deadline


class ToolAdapter(ABC):
    name: ClassVar[str]
    version: ClassVar[str]
    title: ClassVar[str]
    description: ClassVar[str]
    action_class: ClassVar[Literal["read", "write"]]
    input_schema: ClassVar[dict[str, Any]]

    def definition(self) -> dict[str, Any]:
        """MCP Tool shape: name, title, description, inputSchema and annotations."""
        return {
            "name": self.name,
            "title": self.title,
            "description": self.description,
            "inputSchema": self.input_schema,
            "annotations": {
                "readOnlyHint": self.action_class == "read",
                "destructiveHint": False,
                "idempotentHint": True,
                "openWorldHint": False,
            },
            "version": self.version,
        }

    async def run(self, arguments: dict[str, Any], ctx: ToolContext) -> ToolOutput:
        await _inject_fault(ctx.simulate, ctx.attempt)
        return await self.execute(arguments, ctx)

    @abstractmethod
    async def execute(self, arguments: dict[str, Any], ctx: ToolContext) -> ToolOutput:
        """Perform the narrowly scoped operation for one tenant."""
