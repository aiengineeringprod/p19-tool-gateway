"""Policy: bounded argument size and nesting depth, checked before any schema work.

Oversized or deeply nested input is refused with a stable code. The check is iterative, so a
hostile nesting depth cannot exhaust the Python stack here.
Depth is checked before JSON serialization, which uses recursive encoding.
"""

import json
from typing import Any

from .verdict import Verdict


def nesting_depth(value: Any) -> int:
    deepest = 0
    stack: list[tuple[Any, int]] = [(value, 1)]
    while stack:
        current, depth = stack.pop()
        if isinstance(current, dict):
            deepest = max(deepest, depth)
            stack.extend((child, depth + 1) for child in current.values())
        elif isinstance(current, list):
            deepest = max(deepest, depth)
            stack.extend((child, depth + 1) for child in current)
    return deepest


def check_payload(arguments: dict, *, max_bytes: int, max_depth: int) -> Verdict:
    if nesting_depth(arguments) > max_depth:
        return Verdict.deny("PAYLOAD_TOO_DEEP", f"Arguments nest deeper than {max_depth} levels")
    encoded = json.dumps(arguments, separators=(",", ":"), default=str).encode()
    if len(encoded) > max_bytes:
        return Verdict.deny("PAYLOAD_TOO_LARGE", f"Arguments exceed {max_bytes} bytes")
    return Verdict.allow("argument size and depth within limits")
