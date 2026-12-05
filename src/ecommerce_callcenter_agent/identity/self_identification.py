"""Pick one of several CRM candidates from the caller introducing themselves by name.

A shared phone number matches more than one CRM customer. Which of them is speaking is
not something the model may decide: a wrong pick loads someone else's history. This
module decides it from the customer's own words, deterministically, and only when the
words leave no doubt.

What counts is a *self-introduction*, not a mention. "Số này em với chị Hà xài chung" names
Hà but is said by someone else; "chị Lan đây", "em là Hà", "tên em là Hà" and a greeting
that opens with the speaker ("Chào shop, chị Lan hỏi chút") introduce the speaker. Names
are matched with their diacritics: stripping them makes a name collide with an ordinary
word ("Dung" with "dùng", "Mai" with "mài"), and callers on a shared number use exactly
those words to explain that the number is shared.

A name the CRM holds for two candidates, or a turn introducing two different candidates,
selects nobody. Selection by name is weaker than a phone or channel identifier: anyone
can say a name. Callers that use it must treat the result as a self-identified match.
"""
from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable, Mapping

#: Words a Vietnamese speaker uses to refer to themselves or another, before a name.
_HONORIFIC = r"(?:tôi|tui|mình|em|chị|cô|anh|chú|bác|dì|con|cháu|ông|bà)"
#: What can follow a self-introduced name in the same breath.
_AFTER_NAME = r"(?:đây|nè|này|nha|nhé|đang|ạ|gọi|nhắn|hỏi|muốn|cần|xin)"
#: Openers that may precede the speaker naming themselves at the start of a clause.
_OPENER = r"(?:(?:dạ|vâng|a lô|alô|alo|chào em|chào shop|chào bạn|xin chào|em ơi|shop ơi)[\s,.!]*)*"


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", unicodedata.normalize("NFC", text).casefold()).strip()


def _clauses(text: str) -> list[str]:
    return [part.strip() for part in re.split(r"[.!?;\n]+|,(?=\s*(?:số|nhưng|còn|mà)\b)",
                                              _norm(text)) if part.strip()]


def _patterns(name: str) -> list[re.Pattern]:
    n = re.escape(_norm(name))
    word = rf"(?<!\w){n}(?!\w)"
    return [
        # "cô Loan đây", "chị Dung nhắn từ Zalo"
        re.compile(rf"(?<!\w){_HONORIFIC}\s+(?:là\s+)?{word}\s+{_AFTER_NAME}(?!\w)"),
        # "chị là Dung", "cô là Loan"
        re.compile(rf"(?<!\w){_HONORIFIC}\s+là\s+{word}"),
        # "tên chị là Dung", "tên cô Loan"
        re.compile(rf"(?<!\w)tên\s+(?:của\s+)?(?:{_HONORIFIC}\s+)?(?:là\s+)?{word}"),
        # A clause that opens with the speaker: "dạ, chị Dung đây", "chào em, chị Dung ..."
        re.compile(rf"^{_OPENER}{_HONORIFIC}\s+{word}(?!\w)"),
        # A clause that is only the name and a self marker: "Loan đây"
        re.compile(rf"^{_OPENER}{word}\s+(?:đây|nè)(?!\w)"),
    ]


def introduced_names(text: str, names: Iterable[str]) -> set[str]:
    """The given names that ``text`` uses to introduce its speaker."""
    found = set()
    clauses = _clauses(text)
    for name in {name for name in names if isinstance(name, str) and name.strip()}:
        patterns = _patterns(name)
        if any(pattern.search(clause) for clause in clauses for pattern in patterns):
            found.add(name)
    return found


def select_candidate(texts: Iterable[str], candidates: list[Mapping],
                     aliases: Mapping[str, Iterable[str]] | None = None, *,
                     answering_name_question: bool = False) -> str | None:
    """The one candidate's ``customer_id`` the texts self-identify, or None.

    ``candidates`` are raw CRM records (``customer_id``, ``name``). ``aliases`` maps a name
    to other spellings it may appear as in the texts -- the PII vault's token for it,
    since customer messages are masked once the CRM has returned the name.
    """
    by_name: dict[str, list[str]] = {}
    for record in candidates:
        name, ref = record.get("name"), record.get("customer_id")
        if isinstance(name, str) and name.strip() and isinstance(ref, str):
            by_name.setdefault(_norm(name), []).append(ref)
    if not by_name:
        return None
    spellings: dict[str, str] = {}
    for name in by_name:
        spellings[name] = name
        for alias in (aliases or {}).get(name, ()):
            if alias:
                spellings[_norm(alias)] = name
    introduced: set[str] = set()
    for text in texts:
        if isinstance(text, str) and text.strip():
            introduced |= {spellings[spelling]
                           for spelling in introduced_names(text, spellings)}
            if answering_name_question:
                answer = re.sub(r"\s+(?:ạ|nhé|nha)$", "", _norm(text).rstrip(".!"))
                if answer in spellings:
                    introduced.add(spellings[answer])
    if len(introduced) != 1:
        return None
    refs = by_name[introduced.pop()]
    # Two candidates with the same name: the name distinguishes nobody.
    return refs[0] if len(refs) == 1 else None
