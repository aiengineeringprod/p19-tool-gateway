"""Write tool: create a support ticket. Side effects are recorded once per Idempotency-Key.

The ticket ID is derived from (tenant, key), so a retry after an executor crash returns the same
ticket instead of creating a duplicate. The side-effect ledger is the enforcement point.
"""

import hashlib
from typing import Any, ClassVar

from .base import ToolAdapter, ToolContext, ToolOutput


class CreateTicket(ToolAdapter):
    name: ClassVar[str] = "create_ticket"
    version: ClassVar[str] = "1.0.0"
    title: ClassVar[str] = "Create a support ticket"
    description: ClassVar[str] = "Create one support ticket. Requires Idempotency-Key and runs at most once per key."
    action_class: ClassVar[str] = "write"
    input_schema: ClassVar[dict[str, Any]] = {
        "type": "object",
        "additionalProperties": False,
        "required": ["title"],
        "properties": {
            "title": {"type": "string", "minLength": 3, "maxLength": 120},
            "body": {"type": "string", "maxLength": 2000, "default": ""},
            "priority": {"type": "string", "enum": ["low", "normal", "high"], "default": "normal"},
        },
    }

    async def execute(self, arguments: dict[str, Any], ctx: ToolContext) -> ToolOutput:
        digest = hashlib.sha256(f"{ctx.tenant_id}:{ctx.idempotency_key}".encode()).hexdigest()
        ticket_id = f"TCK-{digest[:8].upper()}"
        payload = {
            "ticket_id": ticket_id,
            "title": arguments["title"],
            "priority": arguments.get("priority", "normal"),
            "opened_by": ctx.caller_id,
        }
        stored, created = await ctx.store.record_side_effect(
            tenant_id=ctx.tenant_id,
            tool=self.name,
            idempotency_key=ctx.idempotency_key,
            payload=payload,
        )
        state = "created" if created else "already existed"
        return ToolOutput(
            text=f"Ticket {stored['ticket_id']} {state}.",
            structured={
                "ticket_id": stored["ticket_id"],
                "created": created,
                "priority": stored["priority"],
            },
        )
