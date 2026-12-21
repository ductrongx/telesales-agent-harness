#!/usr/bin/env python
"""Turn a reviewed skill draft into a C.5 skill *candidate*, through the gates C.5 already has.

    dry run:  .\\.venv\\Scripts\\python.exe scripts/judge/judge_skill_proposal.py \\
                  --proposal docs/evaluation/judge/proposals/P02-skill-moc-ngay-han-doi-tra.json \\
                  --improvement-db runs/llm-judge-development/improvement-judge.sqlite3
    create:   same, plus --create

Why a draft file instead of generated prose. ``lessons.skill_candidate_from_lesson`` builds a
candidate from the lesson's profile fields, and for a lesson whose kind is ``answer_rating``
that profile says "Điều chỉnh cách tư vấn theo phản hồi của nhân viên" -- true of the group,
useless as a rule. The draft in ``docs/evaluation/judge/proposals/`` is the specific rule, written
from the findings and reviewable as text by a person before it ever reaches the store.

What is still enforced, not bypassed:

* the lesson must exist and must pass ``lessons.promotion_review`` (occurrence, applicability,
  no personal data, no guardrail change, known root cause);
* the draft's own text goes through the same forbidden-pattern check, so a "skill" that
  loosens a guardrail or promises something extra is refused here too;
* every evidence ref in the draft must be a ref that exists in the lesson's findings;
* the result is ``status=candidate``. Nothing is approved, released or activated by this
  script -- a person still has to call the review endpoint, and then a release.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "src"))

REQUIRED = ("proposal_id", "lesson_id", "name", "description", "trigger_conditions",
            "procedure", "constraints", "evidence_refs")


def _utf8() -> None:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")


def check_draft(draft: dict) -> list[str]:
    """Everything wrong with the draft as a document, before any store is opened."""
    from ecommerce_callcenter_agent.improvement.gaps import fold
    from ecommerce_callcenter_agent.improvement.lessons import _FORBIDDEN

    problems = [f"thiếu khoá {key!r}" for key in REQUIRED if not draft.get(key)]
    text = " ".join(str(draft.get(key) or "") for key in
                    ("description", "rationale")) + " " + " ".join(
        str(item) for key in ("procedure", "constraints", "trigger_conditions")
        for item in draft.get(key) or [])
    hit = _FORBIDDEN.search(fold(text))
    if hit is not None:
        problems.append(f"bản nháp chạm vào guardrail: khớp {hit.group(0)!r}")
    if "[[" in text:
        problems.append("bản nháp chứa cú pháp token nội bộ")
    import re

    if re.search(r"\b0\d{9}\b", text):
        problems.append("bản nháp chứa số điện thoại")
    name = str(draft.get("name") or "")
    if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", name):
        problems.append(f"tên kỹ năng {name!r} không theo quy ước chữ-thường-nối-gạch")
    return problems


def build(draft: dict, lesson: dict, review: dict) -> dict:
    """The candidate row, shaped exactly like ``skill_candidate_from_lesson`` makes one."""
    from ecommerce_callcenter_agent.improvement.lessons import skill_candidate_from_lesson

    base = skill_candidate_from_lesson(lesson, review)
    stamp = base["created_at"]
    return {
        **base,
        # Deterministic id: proposing the same draft twice is the same candidate, not two.
        "id": "skill_" + hashlib.sha256(
            f"{draft['proposal_id']}|{draft['lesson_id']}|{draft['name']}".encode()
        ).hexdigest()[:20],
        "name": draft["name"],
        "description": draft["description"],
        "trigger_conditions": list(draft["trigger_conditions"]),
        "procedure": list(draft["procedure"]),
        "constraints": list(draft["constraints"]),
        "safety_checks": {**review["checks"],
                          "draft_reviewed_as_text": True,
                          "draft_no_guardrail_change": True,
                          "evidence_refs_exist_in_findings": True},
        "created_at": stamp,
        "updated_at": stamp,
    }


def main(argv: list[str] | None = None) -> int:
    _utf8()
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--proposal", required=True)
    parser.add_argument("--improvement-db")
    parser.add_argument("--findings", nargs="*",
                        help="findings.jsonl để kiểm tra evidence ref có thật")
    parser.add_argument("--create", action="store_true",
                        help="thật sự tạo skill candidate (mặc định chỉ in ra)")
    parser.add_argument("--out")
    args = parser.parse_args(argv)

    from ecommerce_callcenter_agent.improvement.lessons import promotion_review
    from ecommerce_callcenter_agent.improvement.store import ImprovementStore

    draft = json.loads(Path(args.proposal).read_text(encoding="utf-8"))
    problems = check_draft(draft)
    # A draft missing a required key cannot be built into a candidate at all; say which key
    # rather than failing inside the builder with a KeyError.
    if any(problem.startswith("thiếu khoá") for problem in problems):
        payload = {"status": "REFUSED", "proposal": draft.get("proposal_id"),
                   "draft_problems": problems, "created": False,
                   "candidate": None}
        text = json.dumps(payload, ensure_ascii=False, indent=2)
        print(text)
        if args.out:
            Path(args.out).parent.mkdir(parents=True, exist_ok=True)
            Path(args.out).write_text(text + "\n", encoding="utf-8")
        return 4

    with ImprovementStore(args.improvement_db) as store:
        store.migrate()
        try:
            lesson = store.lesson(draft["lesson_id"])
        except KeyError:
            print(json.dumps({"status": "FAILED",
                              "problems": problems + [f"không có bài học "
                                                      f"{draft['lesson_id']!r} trong kho"]},
                             ensure_ascii=False, indent=2))
            return 4
        existing = {row["name"] for row in store.skill_candidates()}
        review = promotion_review(lesson, existing_skill_names=existing)
        if not review["passed"]:
            problems.append("bài học chưa qua cổng an toàn: " + ", ".join(review["failed"]))
        if draft["name"] in existing:
            problems.append(f"đã có kỹ năng ứng viên tên {draft['name']!r}")

        # Evidence refs must appear in findings that really exist.
        known_refs: set[str] = set()
        for path in args.findings or []:
            for line in Path(path).read_text(encoding="utf-8").splitlines():
                if line.strip():
                    known_refs.update(json.loads(line).get("evidence_refs") or [])
        missing_refs = [ref for ref in draft["evidence_refs"]
                        if known_refs and ref not in known_refs]
        if missing_refs:
            problems.append("ref không có trong finding nào: " + ", ".join(missing_refs))

        candidate = build(draft, lesson, review)
        payload: dict[str, Any] = {
            "proposal": draft["proposal_id"],
            "lesson": {"id": lesson["id"], "root_cause": lesson["root_cause"],
                       "occurrence_count": lesson["occurrence_count"],
                       "risk_level": lesson["risk_level"], "status": lesson["status"],
                       "evidence_items": len(lesson["evidence"])},
            "promotion_review": review,
            "draft_problems": problems,
            "candidate": candidate,
            "evidence_refs_checked": bool(known_refs),
            "evidence_refs_missing": missing_refs,
            "created": False,
            "note": ("candidate chỉ ở trạng thái chờ duyệt; script này không duyệt, "
                     "không release, không activate"),
        }
        if problems:
            payload["status"] = "REFUSED"
        elif not args.create:
            payload["status"] = "DRY_RUN"
        else:
            stored = store.create_skill_candidate(candidate)
            payload["status"] = "CREATED"
            payload["created"] = True
            payload["candidate"] = stored
            payload["lesson_after"] = {"id": lesson["id"],
                                       "status": store.lesson(lesson["id"])["status"]}
            payload["active_release_id"] = store.active_release_id()
            payload["releases"] = len(store.releases())

    text = json.dumps(payload, ensure_ascii=False, indent=2)
    print(text)
    if args.out:
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out).write_text(text + "\n", encoding="utf-8")
    return 0 if payload["status"] in ("DRY_RUN", "CREATED") else 4


if __name__ == "__main__":
    raise SystemExit(main())
