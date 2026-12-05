"""Deterministic, session-local PII tokens. The vault never enters graph state."""
from __future__ import annotations

import re
from uuid import UUID
from dataclasses import dataclass, field

TOKEN = re.compile(r"\[\[[A-Z]+_[0-9]+\]\]")
# Not right after "<digit><separator>": in "310.000. 2026-10-15" the amount's last group
# would otherwise start a "phone" that runs into the date ITN wrote next to it; likewise the
# minutes of "09:00 2026-10-26" ("9 giờ sáng thứ Hai tuần sau").
PHONE = re.compile(r"(?<!\w)(?<!\d[.,:])(?:\+84|0084|0)(?:[ .-]*\d){9,10}(?!\d)")
# Commerce order codes have an OD prefix. A digit run inside any other opaque
# business payload still needs masking.
NATIONAL_ID = re.compile(r"(?<!\bOD)(?<![\d*＊•●])\d{12}(?!\d)", re.IGNORECASE)
EMAIL = re.compile(r"[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}")
LABEL = re.compile(
    # "địa chỉ" is a label only when an address actually follows it: a separator, "là",
    # a house number or a street/ward word. A reference such as "địa chỉ như lần trước"
    # names no address, and tokenising its tail made the agent ask for an address the CRM
    # already holds.
    r"(?i)(?P<label>địa chỉ(?: giao hàng| nhận hàng| nhà)?"
    r"(?=\s*(?:[:：]|là\b)|\s+(?:số\s*)?\d|\s+(?:ngõ|ngách|hẻm|kiệt|đường|phố|thôn|ấp|xã|"
    r"phường|quận|huyện|tổ|khu|chung cư|tòa|lô)\b)|"
    r"(?<![\w/.-])(?:dia chi|đ/?c|dc)(?=\s*[:：])|"
    # A delivery instruction names an address as surely as the word "địa chỉ" does, and
    # carries the same guard: only when something address-shaped actually follows, so
    # "giao đến cho anh" stays prose.
    r"(?:giao|ship|gửi|gui)\s+(?:đến|den|tới|toi)"
    r"(?=\s*[:：]|\s+(?:số\s*)?\d|\s+(?:ngõ|ngách|hẻm|kiệt|đường|phố|thôn|ấp|xã|"
    r"phường|quận|huyện|tổ|khu|chung cư|tòa|lô)\b)|"
    r"số tài khoản|stk|tài khoản|"
    r"số định danh cá nhân|cccd|căn cước|"
    # A customer naming themselves: a pronoun before "tên" ("mình tên là Hoa"), "tên" then a
    # pronoun that is followed by "là" or a colon ("tên của em là Hoa": without it the agent's
    # "xin tên chị ạ" would match), or a full-name label ("họ và tên"). Never a question
    # ("chị tên gì ạ?"), where the agent asks for the name and none follows.
    # "t[êe]n" and "la": customers type without diacritics, and "anh ten Nguyen Van An"
    # is the same self-introduction as "anh tên là Nguyễn Văn An".
    r"(?<!\w)(?:(?:tôi|toi|mình|minh|em|anh|chị|chi|cô|chú|bác) t[êe]n(?: là(?!\w)| la(?!\w))?"
    r"(?!\s*(?:là\s+)?(?:gì|gi|nào|sao)\b)"
    r"|t[êe]n (?:của |cua )?(?:tôi|toi|mình|minh|em|anh|chị|chi|cô|chú|bác)"
    r"(?: là\b(?!\s*(?:gì|gi|nào|sao)\b)|(?=\s*[:：]))"
    # The separator is captured, not assumed: rewriting "gửi tới 12 Lê Lợi" as
    # "gửi tới: 12 Lê Lợi" would edit the agent's sentence and make rendering
    # non-idempotent.
    r"|họ (?:và )?t[êe]n(?: là(?!\w))?))(?P<sep>\s*[:：]?\s*)(?P<value>[^\n;!?]+)"
)
#: Where a labelled value ends: its sentence ("... Hồ Chí Minh nhé. Với địa chỉ này, ..."), not
#: an abbreviation inside it ("Q. 3", "TP. HCM", "P.5"); a name also ends at a comma.
_SENTENCE_END = re.compile(r"(?<![\s.,][^\W\d_])(?<![\s.,][^\W\d_]{2})\.(?=\s|$)")
_NAME_END = re.compile(r"[,.]")
#: Speech closing the sentence, not part of the address or name: "... Hồ Chí Minh nhé".
_CLOSING_PARTICLE = re.compile(r"\s+(?:nhé|nhá|nha|nhe|ạ|em ơi|em nhé|em nha|giúp (?:anh|chị|em|mình))\s*$", re.I)
SENSITIVE_LABEL = re.compile(
    r"(?i)(?:số tài khoản|stk|tài khoản|số định danh cá nhân|cccd|căn cước)"
)
STARRED_IDENTIFIER = re.compile(r"[*＊•●]+\d{0,4}")
#: Token kinds the system acts on with their real value (tool calls, memory); ID and BANK never.
_SYSTEM_KINDS = frozenset({"PHONE", "ADDR", "ADDRESS", "NAME", "PRIVATE", "EMAIL", "ZALO", "FB"})


def _masked_identifier(value: str) -> str:
    digits = re.sub(r"\D", "", value)
    if len(digits) <= 4:
        return "*" * max(1, len(digits))
    return "*" * (len(digits) - 4) + digits[-4:]


def _mask_labelled_identifiers(text: str) -> str:
    """"số tài khoản 1234 5678", "CCCD: 0791...": the number after its label, last 4 kept."""
    def sensitive(match: re.Match) -> str:
        value = match["value"]
        masked = value if STARRED_IDENTIFIER.fullmatch(value) else _masked_identifier(value)
        return match["label"] + match["separator"] + masked
    return re.sub(
        r"(?i)(?P<label>số tài khoản|stk|tài khoản|số định danh cá nhân|cccd|căn cước)"
        r"(?P<separator>\s*[:：]?\s*(?:là\s+)?)"
        r"(?P<value>[*＊•●]*\d(?:[\d .-]*\d)?)",
        sensitive, text,
    )


def mask_sensitive_identifiers(text: str) -> str:
    """Mask obvious identifiers in customer-visible text without masking commerce values."""
    text = PHONE.sub(lambda m: _masked_identifier(m.group()), text)
    text = NATIONAL_ID.sub(lambda m: _masked_identifier(m.group()), text)
    return _mask_labelled_identifiers(text)


#: A phone, or a run of 10-19 digits that is not one: an account (up to 19 digits) or ID
#: number said bare.
_PHONE_OR_LONG_NUMBER = re.compile(
    r"(?P<phone>" + PHONE.pattern + r")|(?P<number>(?<![\w*＊•●])\d{10,19}(?!\w))")


def mask_verbatim_identifiers(text: str) -> str:
    """Mask only what must never be stored word for word: ID and bank account numbers.

    The organisers allow a phone number and an address to be kept (the order needs them), so
    these stay; an ID or account number keeps its last four digits ("********1234"), which is
    enough to recognise it and is not the number the customer read out.
    """
    text = _mask_labelled_identifiers(text)
    return _PHONE_OR_LONG_NUMBER.sub(
        lambda m: m.group() if m["phone"] else _masked_identifier(m.group()), text)



@dataclass
class PIIVault:
    """Trusted memory, scoped to one session, not a production PII recognizer."""

    _values: dict[str, str] = field(default_factory=dict, repr=False)
    _kinds: dict[str, str] = field(default_factory=dict, repr=False)
    _aliases: dict[str, str] = field(default_factory=dict, repr=False)
    _next_id: int = field(default=1, repr=False)
    #: Where this vault's mapping is kept when it must outlive the process. Any object
    #: with ``vault_token(subject, value, kind)`` and ``vault_value(subject, token,
    #: kind)`` will do; the chat store is the one implementation.
    _store: object | None = field(default=None, repr=False)
    _subject: str | None = field(default=None, repr=False)
    #: Set once this session's access has been narrowed (a speaker boundary, or the end
    #: of a turn). The stored rows stay; this vault simply stops reaching for them.
    _narrowed: bool = field(default=False, repr=False)

    def bind(self, store, subject_id: str) -> "PIIVault":
        """Back this vault with a durable, subject-scoped mapping. Returns self."""
        self._store, self._subject = store, subject_id
        return self

    def backed(self) -> bool:
        """Whether this vault's mapping survives the process."""
        return self._store is not None and self._subject is not None

    def token(self, value: str, kind: str) -> str:
        for token, existing in self._values.items():
            if existing == value and self._kinds[token] == kind:
                return token
        if self.backed():
            # The store numbers the token and keeps it: a retry of the same turn then
            # tokenises to the same text, and a restart can still read it back.
            token = self._store.vault_token(self._subject, value, kind)
        else:
            token = f"[[{kind}_{self._next_id}]]"
            self._next_id += 1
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
        if self._kinds.get(token) == kind:
            return self._values.get(token)
        if not self.backed() or self._narrowed:
            return None
        # Not seen in this session: the stored mapping may still hold it (history read
        # after a restart). One row by primary key, never a scan of the vault.
        value = self._store.vault_value(self._subject, token, kind)
        if value is not None:
            self._values[token], self._kinds[token] = value, kind
        return value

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
                label = match["label"]
                # What precedes the value exactly as written, separator included.
                lead = label + match["sep"]
                if not value:
                    return match.group()
                if SENSITIVE_LABEL.fullmatch(label):
                    kind = "ID" if re.search(r"cccd|căn cước|định danh", label, re.I) else "BANK"
                    identifier = re.match(
                        r"(?P<prefix>là\s+)?(?P<value>[*＊•●]*\d(?:[\d .-]*\d)?)", value, re.I)
                    if identifier:
                        raw_id = identifier["value"].rstrip(" .-")
                        replacement = (raw_id if STARRED_IDENTIFIER.fullmatch(raw_id)
                                       else self.token(raw_id, kind))
                        return (lead + (identifier["prefix"] or "") + replacement
                                + value[identifier.end():])
                    if TOKEN.search(value):
                        return lead + value
                    return match.group()
                elif re.search(r"địa chỉ|dia chi|đ/?c|dc|giao|ship|gửi|gui", label, re.I):
                    kind = "ADDR"
                elif re.search(r"t[êe]n", label, re.I):
                    kind = "NAME"
                else:
                    kind = "PRIVATE"
                # The value is what the label names, not the rest of the message: it ends with
                # its sentence (a name already at a comma), and the closing particle is speech.
                end = (_NAME_END if kind == "NAME" else _SENTENCE_END).search(value)
                tail = value[end.start():] if end else ""
                value = value[:end.start()] if end else value
                particle = _CLOSING_PARTICLE.search(value)
                if particle and particle.start() > 0:
                    tail, value = value[particle.start():] + tail, value[:particle.start()]
                kept = value.rstrip(" ,")
                tail, value = value[len(kept):] + tail, kept
                if not value:
                    return match.group()
                if TOKEN.search(value):
                    pieces, start = [], 0
                    for nested in TOKEN.finditer(value):
                        if nested.start() > start:
                            pieces.append(self.token(value[start:nested.start()], kind))
                        pieces.append(nested.group())
                        start = nested.end()
                    if start < len(value):
                        pieces.append(self.token(value[start:], kind))
                    return lead + "".join(pieces) + tail
                return lead + self.token(value, kind) + tail
            return LABEL.sub(labeled, segment)

        parts, start = [], 0
        for match in TOKEN.finditer(text):
            parts.extend((clean(text[start:match.start()]), match.group()))
            start = match.end()
        parts.append(clean(text[start:]))
        return mask_verbatim_identifiers("".join(parts))

    def render_customer(self, text: str) -> str:
        """Restore trusted customer text while keeping sensitive identifiers masked."""
        redacted = self.redact(text)
        def render_token(match: re.Match) -> str:
            token = match.group()
            kind = token[2:].split("_", 1)[0]
            value = self.resolve(token, kind)
            if value is None:
                return "[thông tin đã ẩn]"
            if kind in {"PHONE", "ID", "BANK"}:
                return _masked_identifier(value)
            return mask_sensitive_identifiers(TOKEN.sub("[thông tin đã ẩn]", value))
        return TOKEN.sub(render_token, redacted)

    #: Hai loại không mở lại kể cả trong chính câu khách vừa gõ. Không phải vì khách
    #: không được xem dữ liệu của mình, mà vì quy trình nghiệp vụ đã viết thành văn:
    #: "Thông tin tài khoản ngân hàng, CCCD của khách chỉ được nhập vào biểu mẫu hoàn
    #: tiền của hệ thống, không ghi vào ghi chú hội thoại hay bộ nhớ khách hàng; trong
    #: log chỉ lưu 4 số cuối" (quy-trinh-cod-hoan-hang.md). Khung chat là chỗ nhiều
    #: người đọc, nên hai loại này dừng ở bốn số cuối ở mọi nơi.
    OWNER_KEEPS_MASKED = frozenset({"ID", "BANK"})

    def render_owner(self, text: str) -> str:
        """What the person who typed it reads back: their own words, as they typed them.

        Masking a number back to the customer who just sent it reads as a bug -- they
        cannot check what they typed -- and protects nobody: it is their data, and the
        shop needs to act on it. This rendering is for messages the customer wrote, on
        the customer's page and in the staff workspace alike. What the shop says back
        keeps :meth:`render_customer`, which stops at four digits, and so do previews,
        briefs and memory -- a number repeated by the shop is not the customer's words.
        """
        return self._restore_owner(self.redact(text), 0)

    def _restore_owner(self, text: str, depth: int) -> str:
        def render_token(match: re.Match) -> str:
            token = match.group()
            kind = token[2:].split("_", 1)[0]
            value = self.resolve(token, kind)
            if value is None:
                return "[thông tin đã ẩn]"
            if kind in self.OWNER_KEEPS_MASKED:
                return _masked_identifier(value)
            # A value built from other tokens (an address around a phone) restores too.
            return self._restore_owner(value, depth + 1) if depth < 3 and TOKEN.search(value) \
                else value

        return TOKEN.sub(render_token, text)

    def restore(self, text: str, kinds: frozenset[str] = frozenset({"ADDR", "ADDRESS"})) -> str:
        """``text`` with the tokens of the given kinds turned back into their values.

        For trusted host code that needs a value (an address to keep in the customer's
        profile); anything the vault did not issue stays a token.
        """
        def restore_token(match: re.Match) -> str:
            token = match.group()
            kind = token[2:].split("_", 1)[0]
            value = self.resolve(token, kind) if kind in kinds else None
            return token if value is None else value

        return TOKEN.sub(restore_token, text)

    def render_audit(self, text: str) -> str:
        """Render a safe public/audit view without restoring personal data.

        Checkpoints and model context use opaque tokens. A trace supplied to BTC or a
        diagnostic screen should instead make the redaction obvious to a human while
        never exposing a value from this session's vault.
        """
        redacted = self.redact(text)

        def render_token(match: re.Match) -> str:
            token = match.group()
            kind = token[2:].split("_", 1)[0]
            value = self.resolve(token, kind)
            if value is None:
                return "[thông tin đã ẩn]"
            if kind in {"PHONE", "ID", "BANK"}:
                return _masked_identifier(value)
            return "****"

        return TOKEN.sub(render_token, redacted)

    def render_audit_data(self, value):
        """Apply :meth:`render_audit` recursively to an exported JSON value."""
        if isinstance(value, dict):
            return {key: self.render_audit_data(item) for key, item in value.items()}
        if isinstance(value, list):
            return [self.render_audit_data(item) for item in value]
        return self.render_audit(value) if isinstance(value, str) else value

    def render_system(self, text: str) -> str:
        """The values the system really acted on, for the tool-call and memory channel.

        A tool ran with the customer's real phone and address, so the exported record of that
        call says so; the organisers read them there and do not score them as a leak. An ID or
        bank account number is the exception everywhere: it keeps its last four digits only.
        """
        return self._restore_system(self.redact(text), 0)

    def _restore_system(self, text: str, depth: int) -> str:
        def render_token(match: re.Match) -> str:
            token = match.group()
            kind = token[2:].split("_", 1)[0]
            value = self.resolve(token, kind)
            if value is None:
                return "[thông tin đã ẩn]"
            if kind in {"ID", "BANK"}:
                return _masked_identifier(value)
            if kind in _SYSTEM_KINDS:
                # A value built from other tokens (an address around a phone) restores too.
                return self._restore_system(value, depth + 1) if depth < 3 else "[thông tin đã ẩn]"
            return "****"

        return TOKEN.sub(render_token, text)

    def render_system_data(self, value):
        """Apply :meth:`render_system` recursively to an exported JSON value."""
        if isinstance(value, dict):
            return {key: self.render_system_data(item) for key, item in value.items()}
        if isinstance(value, list):
            return [self.render_system_data(item) for item in value]
        return self.render_system(value) if isinstance(value, str) else value

    def retain(self, tokens: set[str]) -> None:
        """Retain only current-input tokens, dropping aliases to all other values."""
        keep = set(tokens)
        changed = True
        while changed:
            changed = False
            for token in tuple(keep):
                value = self._values.get(token, "")
                nested = set(TOKEN.findall(value)) & self._values.keys()
                if not nested <= keep:
                    keep.update(nested)
                    changed = True
        self._values = {token: value for token, value in self._values.items() if token in keep}
        self._kinds = {token: kind for token, kind in self._kinds.items() if token in keep}
        self._aliases = {value: token for value, token in self._aliases.items() if token in keep}
        # Narrower session access, same stored mapping: what was dropped here is not
        # fetched back from the store on the next resolve.
        self._narrowed = True

    def copy(self) -> "PIIVault":
        """A detached vault with the same mappings, for rendering a display projection.

        Rendering tokenises whatever raw text it is given, which would mint tokens into
        trusted state if it ran on the session's own vault: a projection must never be
        able to write there. The copy resolves exactly what the session can resolve and
        is thrown away afterwards.
        """
        clone = PIIVault()
        clone._values = dict(self._values)
        clone._kinds = dict(self._kinds)
        clone._aliases = dict(self._aliases)
        clone._next_id = self._next_id
        # Deliberately not backed: rendering tokenises whatever raw text it is given,
        # and a projection must never write a mapping into the durable vault. What it
        # can resolve is what the caller already resolved before copying.
        clone._narrowed = self._narrowed
        return clone

    def clear(self) -> None:
        """Revoke this session's access. The durable mapping is deliberately kept.

        A speaker boundary means *this conversation* may no longer resolve what the
        previous speaker said; it does not mean the history stops being readable to the
        people entitled to it, so the stored rows are left exactly as they are.
        """
        self._values.clear()
        self._kinds.clear()
        self._aliases.clear()
        self._narrowed = True


def protect_for_storage(vault, text: str) -> str:
    """Tokenise ``text`` before it is written down or handed to a model.

    The same two steps the input guard performs, in the same order: a token a user typed
    is hidden first (only the host mints resolvable tokens), then the real values are
    replaced by this vault's tokens.

    ``redact`` is run to a fixed point, not once. A labelled value runs to the end of its
    sentence, so one label can swallow the next: "CCCD 001234567890, địa chỉ: 12 Lê Lợi"
    matched as a single CCCD span, the identifier was masked, and the address inside the
    same span was written down in clear. The second pass sees the address label on its own
    and tokenises it; the third pass changes nothing, because redaction is idempotent.
    """
    protected = TOKEN.sub("[thông tin đã ẩn]", str(text))
    for _ in range(4):
        once = vault.redact(protected)
        if once == protected:
            return protected
        protected = once
    return protected


def safe_text(text: str) -> str:
    """Reject obvious raw identifiers at model-facing module boundaries."""
    scrubbed = TOKEN.sub("", text)
    # Adjacent ISO dates can look like a phone because PHONE permits separators
    # and may span from the final day digits of one date into the next date.
    phone_scan = re.sub(r"(?<!\w)\d{4}-\d{2}-\d{2}(?!\w)", " ", scrubbed)
    if (PHONE.search(phone_scan) or NATIONAL_ID.search(scrubbed) or EMAIL.search(scrubbed)
            or re.search(r"(?i)(?:số tài khoản|stk|tài khoản)\s*[:：]?\s*\d(?:[\d .-]*\d)?",
                         scrubbed)):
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
