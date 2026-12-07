"""PII masking applied in-process, before any attribute is written.

The Collector repeats the same patterns as a second net. Regexes catch structured
identifiers only (e-mails, IBANs, card numbers), not names or free-text health data.
"""

from __future__ import annotations

import json
import re
from typing import Any

# Order matters: an IBAN contains digit runs that the card pattern would partially mask.
PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("[EMAIL]", re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+")),
    ("[IBAN]", re.compile(r"\b[A-Z]{2}\d{2}(?:\s?[0-9A-Z]{4}){3,7}(?:\s?[0-9A-Z]{1,3})?\b")),
    ("[CARD]", re.compile(r"\b\d(?:[ -]?\d){12,15}\b")),
)


def redact(value: Any) -> Any:
    """Mask PII in every string (and long integer) of a JSON-like value."""
    if isinstance(value, str):
        for label, pattern in PATTERNS:
            value = pattern.sub(label, value)
        return value
    if isinstance(value, dict):
        return {redact(k): redact(v) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [redact(v) for v in value]
    if isinstance(value, int) and not isinstance(value, bool):
        masked = redact(str(value))
        return value if masked == str(value) else masked
    return value


def redacted_json(value: Any) -> str:
    # Mask first, serialize second: masking serialized JSON can break escape sequences.
    return json.dumps(redact(value), ensure_ascii=False, sort_keys=True, default=str)
