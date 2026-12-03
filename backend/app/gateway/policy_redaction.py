"""Policy: secret and personal-data redaction for results, audit fields and logs.

Redaction runs on every string before it leaves the gateway. Patterns cover common credential
shapes and e-mail addresses. Redaction is defence in depth; tools should also avoid returning
secrets and personal data in the first place.
"""

import re
from typing import Any

REDACTED = "[REDACTED]"

_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"sk-[A-Za-z0-9_\-]{12,}"), "[REDACTED:api-key]"),
    (re.compile(r"AKIA[0-9A-Z]{16}"), "[REDACTED:aws-key]"),
    (re.compile(r"(?i)bearer\s+[A-Za-z0-9._~+/=-]{12,}"), "Bearer [REDACTED]"),
    (
        re.compile(r"(?i)\b(api[_-]?key|secret|password|passwd|token|credential)(\s*[:=]\s*)\S+"),
        r"\1\2[REDACTED]",
    ),
    (re.compile(r"\b[A-Za-z0-9._%+-]{1,64}@([A-Za-z0-9.-]+\.[A-Za-z]{2,})\b"), r"***@\1"),
]


def redact_text(text: str) -> tuple[str, int]:
    count = 0
    for pattern, replacement in _PATTERNS:
        text, changed = pattern.subn(replacement, text)
        count += changed
    return text, count


def redact_value(value: Any) -> tuple[Any, int]:
    """Redact every string inside a JSON-like value. Returns the value and the redaction count."""
    if isinstance(value, str):
        return redact_text(value)
    if isinstance(value, dict):
        total = 0
        out = {}
        for key, item in value.items():
            out[key], count = redact_value(item)
            total += count
        return out, total
    if isinstance(value, list):
        total = 0
        out_list = []
        for item in value:
            redacted, count = redact_value(item)
            out_list.append(redacted)
            total += count
        return out_list, total
    return value, 0
