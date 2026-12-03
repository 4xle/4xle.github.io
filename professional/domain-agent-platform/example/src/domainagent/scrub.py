"""Deterministic pseudonyms for personal data.

The same input and salt always give the same pseudonym, so a replayed
conversation keeps its structure (the same person stays the same person) while
the raw value never reaches the dev environment.
"""

from __future__ import annotations

import hashlib
import hmac
import re
from typing import Any, Mapping

EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
PHONE = re.compile(r"\+?\d[\d\s().-]{8,}\d")
SAFE_DOMAIN = "@example.invalid"
SAFE_PHONE_PREFIX = "+1555"
MIN_PHONE_DIGITS = 10


class Pseudonymiser:
    def __init__(self, salt: bytes) -> None:
        self._salt = salt

    def _digest(self, kind: str, value: str) -> str:
        message = f"{kind}:{value}".encode("utf-8")
        return hmac.new(self._salt, message, hashlib.sha256).hexdigest()

    def email(self, value: str) -> str:
        if value.endswith(SAFE_DOMAIN):
            return value
        return f"user-{self._digest('email', value.strip().lower())[:10]}{SAFE_DOMAIN}"

    def phone(self, value: str) -> str:
        if value.startswith(SAFE_PHONE_PREFIX):
            return value
        digits = re.sub(r"\D", "", value)
        number = int(self._digest("phone", digits)[:8], 16) % 10**7
        return f"{SAFE_PHONE_PREFIX}{number:07d}"

    def token(self, value: str, prefix: str = "acct") -> str:
        return f"{prefix}-{self._digest('token', value)[:8]}"

    def name(self, value: str) -> str:
        return f"Person {self._digest('name', value.strip().lower())[:6]}"

    def text(self, value: str) -> str:
        """Replace emails and phone numbers inside free text. Dates are left alone."""

        def swap_phone(found: re.Match[str]) -> str:
            raw = found.group(0)
            if sum(ch.isdigit() for ch in raw) < MIN_PHONE_DIGITS:
                return raw
            return self.phone(raw)

        return PHONE.sub(swap_phone, EMAIL.sub(lambda m: self.email(m.group(0)), value))

    def record(self, row: Mapping[str, Any], kinds: Mapping[str, str]) -> dict[str, Any]:
        """Scrub named fields of a row. ``kinds`` maps a field to email, phone, name or text."""
        scrubbed = dict(row)
        for column, kind in kinds.items():
            value = scrubbed.get(column)
            if not isinstance(value, str):
                continue
            scrubbed[column] = getattr(self, kind)(value)
        return scrubbed
