"""Policy: deny-by-default tool allowlist.

A call is allowed only when (1) the tool is registered, (2) the tenant's allowlist names it, and
(3) the caller's role may run its action class. Unknown and forbidden tools return the same code,
so the response does not reveal which tools exist.
"""

from collections.abc import Mapping
from dataclasses import dataclass

from ..contracts import Principal
from .verdict import Verdict

ROLE_ACTION_CLASSES: Mapping[str, frozenset[str]] = {
    "viewer": frozenset({"read"}),
    "operator": frozenset({"read", "write"}),
}


@dataclass(frozen=True)
class AllowPolicy:
    version: str
    tenant_tools: Mapping[str, frozenset[str]]

    def decide(self, principal: Principal, tool: str, action_class: str | None) -> Verdict:
        if action_class is None:
            return Verdict.deny("TOOL_NOT_ALLOWED", "Tool is not registered or not allowed for this caller")
        if tool not in self.tenant_tools.get(principal.tenant_id, frozenset()):
            return Verdict.deny("TOOL_NOT_ALLOWED", "Tool is not in this tenant's allowlist")
        if action_class not in ROLE_ACTION_CLASSES.get(principal.role, frozenset()):
            return Verdict.deny("TOOL_NOT_ALLOWED", f"Role {principal.role} may not run {action_class} tools")
        return Verdict.allow(f"tenant allowlist and role {principal.role} permit {action_class} tool")
