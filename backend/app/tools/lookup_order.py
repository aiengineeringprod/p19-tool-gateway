"""Read tool: minimised order status for the caller's tenant.

Returns status, total and item count only. Customer e-mail and street address are never returned
(data minimisation). Orders from other tenants read as not found, so existence is not leaked.
"""

from typing import Any, ClassVar

from .base import ToolAdapter, ToolContext, ToolOutput, load_fixture


class LookupOrder(ToolAdapter):
    name: ClassVar[str] = "lookup_order"
    version: ClassVar[str] = "1.0.0"
    title: ClassVar[str] = "Look up an order"
    description: ClassVar[str] = "Return the status and a minimised summary of one order in the caller's tenant."
    action_class: ClassVar[str] = "read"
    input_schema: ClassVar[dict[str, Any]] = {
        "type": "object",
        "additionalProperties": False,
        "required": ["order_id"],
        "properties": {
            "order_id": {"type": "string", "pattern": r"^ORD-\d{4,8}$", "maxLength": 13},
        },
    }

    async def execute(self, arguments: dict[str, Any], ctx: ToolContext) -> ToolOutput:
        order_id = arguments["order_id"]
        order = load_fixture("orders.json").get(ctx.tenant_id, {}).get(order_id)
        if order is None:
            return ToolOutput(
                text=f"No order {order_id} is visible to this tenant.",
                structured={"found": False, "order_id": order_id},
            )
        summary = {
            "found": True,
            "order_id": order_id,
            "status": order["status"],
            "total": order["total"],
            "currency": order["currency"],
            "item_count": order["item_count"],
        }
        return ToolOutput(text=f"Order {order_id} is {order['status']}.", structured=summary)
