"""Which procedures exist, read once from disk and pinned by content.

A skill is a document, so it can change between runs without anything else changing.
That makes it the sort of thing a benchmark must record rather than assume: a Post-SKILL
result is meaningless if nobody can say which text produced it. Every skill therefore
carries a digest of its own bytes, and the digest is what the trace and the manifest
report.

Loading is deliberately narrow. Only directories under this package are read, the
frontmatter must declare a name matching its directory, and the body is kept apart from
the metadata so a selector can decide without the text being anywhere near a prompt.
Customer utterances and retrieved pages never reach this: a procedure the model may
follow cannot be something a caller can write.
"""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from pathlib import Path

#: Only these directories are skills. An allowlist rather than a glob, because "every
#: folder here is a procedure the agent may follow" is a wider claim than it looks.
ALLOWED = (
    "after-sales-support", "callback-scheduling", "handoff", "needs-discovery",
    "objection-handling", "order-completion", "price-change", "product-advice",
    "returning-opening",
)

_FRONTMATTER = re.compile(r"\A---\n(.*?)\n---\n(.*)\Z", re.DOTALL)
_NAME = re.compile(r"(?m)^name:\s*(\S+)\s*$")
_DESCRIPTION = re.compile(r"(?m)^description:\s*(.*(?:\n[ \t]+.*)*)")
#: A body big enough to matter to the token budget is a mistake worth failing on.
MAX_BODY_CHARS = 4000


class SkillError(ValueError):
    """A skill that cannot be trusted to be what it claims."""


@dataclass(frozen=True)
class Skill:
    """One procedure: what it is, when to reach for it, and exactly which bytes."""

    name: str
    description: str
    body: str
    digest: str

    @property
    def version(self) -> str:
        """Content-addressed, so "which version ran" is never a judgement call."""
        return self.digest[:12]


def _parse(path: Path, expected_name: str) -> Skill:
    text = path.read_text(encoding="utf-8")
    match = _FRONTMATTER.match(text)
    if match is None:
        raise SkillError(f"{path}: must open with YAML frontmatter")
    front, body = match[1], match[2]
    name = _NAME.search(front)
    if name is None:
        raise SkillError(f"{path}: frontmatter must declare a name")
    if name[1] != expected_name:
        # Otherwise a directory could serve a procedure under another one's name, and
        # the selector would reach for something other than what it asked for.
        raise SkillError(f"{path}: declares {name[1]!r} but sits in {expected_name!r}")
    description = _DESCRIPTION.search(front)
    if description is None or not description[1].strip():
        raise SkillError(f"{path}: frontmatter must declare a description")
    if not body.strip():
        raise SkillError(f"{path}: body is empty")
    if len(body) > MAX_BODY_CHARS:
        raise SkillError(f"{path}: body is {len(body)} chars, over {MAX_BODY_CHARS}")
    return Skill(name=name[1], description=" ".join(description[1].split()),
                 body=body, digest=hashlib.sha256(text.encode("utf-8")).hexdigest())


def load(root: Path | None = None) -> dict[str, Skill]:
    """Every allowed skill, by name. Raises rather than skipping a broken one.

    A procedure that silently fails to load would leave the agent following the old
    behaviour while the trace said a skill was available, which is the kind of gap that
    makes an A/B uninterpretable.
    """
    base = Path(root) if root is not None else Path(__file__).resolve().parent
    skills: dict[str, Skill] = {}
    for name in ALLOWED:
        path = base / name / "SKILL.md"
        if not path.is_file():
            continue
        resolved = path.resolve()
        if base.resolve() not in resolved.parents:
            raise SkillError(f"{path}: resolves outside the skills directory")
        skills[name] = _parse(resolved, name)
    return skills
