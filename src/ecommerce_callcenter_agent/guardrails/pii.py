"""Deterministic, session-local PII tokens. The vault never enters graph state."""
from __future__ import annotations

import re
from uuid import UUID
from dataclasses import dataclass, field

TOKEN = re.compile(r"\[\[[A-Z]+_[0-9]+\]\]")
PHONE = re.compile(r"(?<!\w)(?:\+84|0084|0)(?:[ .-]?\d){9,10}(?!\d)")
NATIONAL_ID = re.compile(r"(?<!\d)\d{12}(?!\d)")
EMAIL = re.compile(r"[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}")
LABEL = re.compile(
    r"(?i)(?P<label>địa chỉ(?: giao hàng)?|số tài khoản|cccd|căn cước|"
    r"tôi tên(?: là)?|tên tôi(?: là)?)\s*[:：]?\s*(?P<value>[^\n;!?]+)"
)


@dataclass
class PIIVault:
    """Trusted memory, scoped to one session, not a production PII recognizer."""

    _values: dict[str, str] = field(default_factory=dict, repr=False)
    _kinds: dict[str, str] = field(default_factory=dict, repr=False)
    _aliases: dict[str, str] = field(default_factory=dict, repr=False)

    def token(self, value: str, kind: str) -> str:
        for token, existing in self._values.items():
            if existing == value and self._kinds[token] == kind:
                return token
        token = f"[[{kind}_{len(self._values) + 1}]]"
        self._values[token], self._kinds[token] = value, kind
        return token

    def alias(self, token: str, value: str, kind: str) -> None:
        """Register an additional raw spelling for an existing trusted token."""
        if token not in self._values or self._kinds[token] != kind:
            raise ValueError("Alias requires an existing token of the same kind")
        if not value:
            raise ValueError("PII aliases cannot be empty")
        self._aliases[value] = token

    def resolve(self, token: str, kind: str) -> str | None:
        return self._values.get(token) if self._kinds.get(token) == kind else None

    def redact(self, text: str) -> str:
        def clean(segment: str) -> str:
            spellings = {value: token for token, value in self._values.items()}
            spellings.update(self._aliases)
            for value, token in sorted(spellings.items(), key=lambda p: -len(p[0])):
                if value:
                    segment = segment.replace(value, token)
            segment = PHONE.sub(lambda m: self.token(m.group(), "PHONE"), segment)
            segment = NATIONAL_ID.sub(lambda m: self.token(m.group(), "ID"), segment)
            segment = EMAIL.sub(lambda m: self.token(m.group(), "EMAIL"), segment)
            def labeled(match: re.Match) -> str:
                value = match["value"].strip()
                # This callback receives only text outside existing tokens.
                if not value:
                    return match.group()
                return match["label"] + ": " + self.token(value, "PRIVATE")
            return LABEL.sub(labeled, segment)

        parts, start = [], 0
        for match in TOKEN.finditer(text):
            parts.extend((clean(text[start:match.start()]), match.group()))
            start = match.end()
        parts.append(clean(text[start:]))
        return "".join(parts)


def safe_text(text: str) -> str:
    """Reject obvious raw identifiers at model-facing module boundaries."""
    scrubbed = TOKEN.sub("", text)
    if PHONE.search(scrubbed) or NATIONAL_ID.search(scrubbed) or EMAIL.search(scrubbed):
        raise ValueError("Model input contains an unfiltered identifier")
    return text


def safe_source_id(value: str) -> str:
    """A canonical UUID is an opaque source ID, not a twelve-digit national ID.

    Exempt UUIDs only in source metadata. Message bodies and entity values keep
    the normal PII checks, including when a number resembles part of a UUID.
    """
    try:
        if str(UUID(value)) == value.lower():
            return value
    except (ValueError, AttributeError):
        pass
    return safe_text(value)
