"""Data Governance for C.5: Synthetic Opt-in Gate, Retention Purge & QT-06 Tombstones."""
from __future__ import annotations

import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterable, Mapping

from ecommerce_callcenter_agent.improvement.corpus import validate_development_scenarios
from ecommerce_callcenter_agent.improvement.feedback import mask_for_improvement
from ecommerce_callcenter_agent.improvement.store import (
    ImprovementStore,
    TOMBSTONE_KINDS,
    extract_target_identifiers,
    now_iso,
    tombstone_hash,
)

_TRUTHY = frozenset({"1", "true", "yes"})
_FALSY = frozenset({"0", "false", "no"})

__all__ = [
    "TOMBSTONE_KINDS",
    "check_synthetic_opt_in",
    "is_synthetic_authorized",
    "purge_improvement_data",
    "synthetic_opt_in_required",
    "tombstone_hash",
]


def is_synthetic_authorized(
    *,
    synthetic_authorized: bool = False,
    env: Mapping[str, str] | None = None,
) -> bool:
    """True when explicit ``--c5-synthetic`` flag or ``C5_SYNTHETIC_AUTHORIZED`` is enabled."""
    if synthetic_authorized:
        return True
    source_env = env if env is not None else os.environ
    raw = str(source_env.get("C5_SYNTHETIC_AUTHORIZED", "")).strip().casefold()
    return raw in _TRUTHY


def synthetic_opt_in_required(env: Mapping[str, str] | None = None) -> bool:
    """True when environment explicitly enforces synthetic opt-in for legacy CLI calls."""
    source_env = env if env is not None else os.environ
    require_raw = str(source_env.get("C5_REQUIRE_SYNTHETIC_OPT_IN", "")).strip().casefold()
    auth_raw = str(source_env.get("C5_SYNTHETIC_AUTHORIZED", "")).strip().casefold()
    return require_raw in _TRUTHY or auth_raw in _FALSY


def check_synthetic_opt_in(
    *,
    synthetic_authorized: bool = False,
    env: Mapping[str, str] | None = None,
    scenarios_dir: str | Path | None = None,
) -> dict[str, Any]:
    """Enforce explicit synthetic opt-in and non-frozen scenario corpus validation.

    Requires either ``synthetic_authorized=True`` (CLI ``--c5-synthetic``) or
    ``C5_SYNTHETIC_AUTHORIZED`` set to ``true`` / ``1`` / ``yes``. When ``scenarios_dir`` is
    supplied, also runs :func:`corpus.validate_development_scenarios` so frozen BTC test sets
    such as ``public_sample`` are always rejected fail-closed.
    """
    source_env = env if env is not None else os.environ
    flag_ok = bool(synthetic_authorized)
    env_ok = str(source_env.get("C5_SYNTHETIC_AUTHORIZED", "")).strip().casefold() in _TRUTHY
    if not (flag_ok or env_ok):
        raise ValueError(
            "Synthetic C.5 ingestion requires explicit opt-in "
            "(--c5-synthetic or C5_SYNTHETIC_AUTHORIZED=true)"
        )
    scenario_ids: list[str] | None = None
    if scenarios_dir is not None:
        scenario_ids = sorted(validate_development_scenarios(scenarios_dir))
    return {
        "authorized": True,
        "via": "flag" if flag_ok else "env",
        "scenario_ids": scenario_ids,
    }


def _parse_iso(value: str | None) -> datetime | None:
    if not value or not str(value).strip():
        return None
    raw = str(value).strip()
    if raw.endswith("Z"):
        raw = raw[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(raw)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _matches_selectors(
    identifiers: dict[str, set[str]],
    *,
    created_at: str | None,
    conversation_id: str | None,
    run_id: str | None,
    scenario_id: str | None,
    cutoff: datetime | None,
) -> bool:
    if conversation_id is not None and conversation_id not in identifiers["conversation_id"]:
        return False
    if run_id is not None and run_id not in identifiers["run_id"]:
        return False
    if scenario_id is not None and scenario_id not in identifiers["scenario_id"]:
        return False
    if cutoff is not None:
        dt = _parse_iso(created_at)
        if dt is None or dt > cutoff:
            return False
    return True


def _obj_identifiers(obj: Any) -> dict[str, set[str]]:
    if not isinstance(obj, dict):
        return {kind: set() for kind in TOMBSTONE_KINDS}
    provenance = obj.get("provenance") if isinstance(obj.get("provenance"), dict) else None
    payload = obj.get("payload") if isinstance(obj.get("payload"), dict) else None
    merged_payload: dict[str, Any] = {}
    if provenance:
        merged_payload.update(provenance)
    if payload:
        merged_payload.update(payload)
    for extra_key in ("journey_id", "judge_provenance"):
        if extra_key in obj and extra_key not in merged_payload:
            merged_payload[extra_key] = obj[extra_key]
    return extract_target_identifiers(
        conversation_id=obj.get("conversation_id") if isinstance(obj.get("conversation_id"), str) else None,
        run_id=obj.get("run_id") if isinstance(obj.get("run_id"), str) else None,
        scenario_id=obj.get("scenario_id") if isinstance(obj.get("scenario_id"), str) else None,
        payload=merged_payload or None,
    )


def _path_matches_id(path: Path, target_value: str) -> bool:
    target = target_value.strip()
    if not target:
        return False
    return any(target in part for part in path.parts)


def _scan_artifacts(
    artifacts_dirs: Iterable[str | Path] | None,
    *,
    conversation_id: str | None,
    run_id: str | None,
    scenario_id: str | None,
    cutoff: datetime | None,
    apply: bool,
) -> tuple[list[str], int]:
    """Find (and if ``apply=True``, clean) matching scratch artifacts under explicit ``artifacts_dirs``."""
    matched_files: list[str] = []
    entries_removed = 0
    if not artifacts_dirs:
        return matched_files, entries_removed

    id_selectors = [
        (kind, val)
        for kind, val in (
            ("conversation_id", conversation_id),
            ("run_id", run_id),
            ("scenario_id", scenario_id),
        )
        if val is not None
    ]

    seen_paths: set[Path] = set()
    for raw_dir in artifacts_dirs:
        root = Path(raw_dir).resolve()
        if not root.exists() or not root.is_dir():
            continue
        for item in sorted(root.rglob("*")):
            if not item.is_file():
                continue
            resolved = item.resolve()
            if root not in resolved.parents or resolved in seen_paths:
                continue
            seen_paths.add(resolved)

            if cutoff is not None:
                mtime = datetime.fromtimestamp(resolved.stat().st_mtime, tz=timezone.utc)
                if mtime > cutoff:
                    continue

            rel = resolved.relative_to(root)
            path_matched = bool(id_selectors) and all(
                _path_matches_id(rel, val) for _, val in id_selectors
            )

            if not id_selectors:
                # older_than_days-only purge: whole file matched by mtime
                matched_files.append(str(resolved))
                if apply:
                    resolved.unlink(missing_ok=True)
                continue

            if path_matched:
                matched_files.append(str(resolved))
                if resolved.suffix.lower() == ".jsonl":
                    lines = [
                        line for line in resolved.read_text(encoding="utf-8", errors="replace").splitlines()
                        if line.strip()
                    ]
                    entries_removed += len(lines)
                if apply:
                    resolved.unlink(missing_ok=True)
                continue

            suffix = resolved.suffix.lower()
            if suffix == ".jsonl":
                raw_lines = resolved.read_text(encoding="utf-8", errors="replace").splitlines()
                kept: list[str] = []
                removed_here = 0
                non_empty = 0
                for line in raw_lines:
                    if not line.strip():
                        continue
                    non_empty += 1
                    try:
                        obj = json.loads(line)
                    except json.JSONDecodeError:
                        kept.append(line)
                        continue
                    ids = _obj_identifiers(obj)
                    if _matches_selectors(
                        ids,
                        created_at=None,
                        conversation_id=conversation_id,
                        run_id=run_id,
                        scenario_id=scenario_id,
                        cutoff=None,
                    ):
                        removed_here += 1
                    else:
                        kept.append(line)
                if removed_here > 0:
                    entries_removed += removed_here
                    if removed_here == non_empty:
                        matched_files.append(str(resolved))
                        if apply:
                            resolved.unlink(missing_ok=True)
                    elif apply:
                        resolved.write_text(
                            ("\n".join(kept) + "\n") if kept else "",
                            encoding="utf-8",
                        )
            elif suffix == ".json":
                try:
                    obj = json.loads(resolved.read_text(encoding="utf-8"))
                except (json.JSONDecodeError, OSError):
                    continue
                if isinstance(obj, dict):
                    ids = _obj_identifiers(obj)
                    if _matches_selectors(
                        ids,
                        created_at=None,
                        conversation_id=conversation_id,
                        run_id=run_id,
                        scenario_id=scenario_id,
                        cutoff=None,
                    ):
                        matched_files.append(str(resolved))
                        if apply:
                            resolved.unlink(missing_ok=True)

    return matched_files, entries_removed


def purge_improvement_data(
    store: ImprovementStore,
    *,
    conversation_id: str | None = None,
    run_id: str | None = None,
    scenario_id: str | None = None,
    older_than_days: int | None = None,
    tombstone: bool = False,
    actor_id: str = "system",
    reason: str = "governance_purge",
    apply: bool = False,
    artifacts_dirs: Iterable[str | Path] | None = None,
) -> dict[str, Any]:
    """Preview (default ``apply=False``) or atomically execute C.5 data purge & QT-06 tombstones.

    - Never deletes or mutates immutable approved ``releases``, ``release_exemplars``,
      ``release_skills``, ``exemplars``, or approved ``proposals`` / ``skill_candidates``.
    - Recomputes ``occurrence_count`` on remaining ``knowledge_gaps`` / ``lessons`` whose
      evidence drops partially, and deletes orphaned open gaps/lessons whose evidence drops to 0.
    - Deletes unapproved proposals whose feedback was purged.
    - When ``tombstone=True`` and ``apply=True``, writes opaque SHA-256 hashes into
      ``erasure_tombstones`` so replaying old traces skips/refuses tombstoned targets.
    """
    if (
        conversation_id is None
        and run_id is None
        and scenario_id is None
        and older_than_days is None
    ):
        raise ValueError(
            "At least one selector is required: conversation_id, run_id, scenario_id, or older_than_days"
        )
    if older_than_days is not None and older_than_days < 0:
        raise ValueError("older_than_days must be >= 0")

    conv_sel = conversation_id.strip() if isinstance(conversation_id, str) and conversation_id.strip() else None
    run_sel = run_id.strip() if isinstance(run_id, str) and run_id.strip() else None
    scen_sel = scenario_id.strip() if isinstance(scenario_id, str) and scenario_id.strip() else None
    if conversation_id is not None and conv_sel is None:
        raise ValueError("conversation_id must not be blank")
    if run_id is not None and run_sel is None:
        raise ValueError("run_id must not be blank")
    if scenario_id is not None and scen_sel is None:
        raise ValueError("scenario_id must not be blank")

    actor_clean = (actor_id or "").strip()
    reason_clean = mask_for_improvement(reason) or (reason or "").strip()
    if not actor_clean or not reason_clean:
        raise ValueError("actor_id and reason are required")

    cutoff = (
        datetime.now(timezone.utc) - timedelta(days=int(older_than_days))
        if older_than_days is not None
        else None
    )

    # 1. Identify matching primary records (read-only pass).
    matched_feedback_ids: list[str] = []
    matched_feedback_runs: set[str] = set()
    for row in store.db.execute("SELECT id, run_id, scenario_id, payload_json, created_at FROM feedback_events"):
        payload = json.loads(row["payload_json"] or "{}")
        ids = extract_target_identifiers(
            conversation_id=payload.get("conversation_id") if isinstance(payload, dict) else None,
            run_id=row["run_id"],
            scenario_id=row["scenario_id"],
            payload=payload if isinstance(payload, dict) else None,
        )
        if _matches_selectors(
            ids,
            created_at=row["created_at"],
            conversation_id=conv_sel,
            run_id=run_sel,
            scenario_id=scen_sel,
            cutoff=cutoff,
        ):
            matched_feedback_ids.append(row["id"])
            matched_feedback_runs.add(row["run_id"])

    matched_operator_ids: list[str] = []
    matched_operator_convs: set[str] = set()
    for row in store.db.execute("SELECT id, conversation_id, payload_json, created_at FROM operator_feedback"):
        payload = json.loads(row["payload_json"] or "{}")
        ids = extract_target_identifiers(
            conversation_id=row["conversation_id"],
            payload=payload if isinstance(payload, dict) else None,
        )
        if _matches_selectors(
            ids,
            created_at=row["created_at"],
            conversation_id=conv_sel,
            run_id=run_sel,
            scenario_id=scen_sel,
            cutoff=cutoff,
        ):
            matched_operator_ids.append(row["id"])
            if row["conversation_id"]:
                matched_operator_convs.add(row["conversation_id"])

    matched_qa_ids: list[str] = []
    matched_qa_convs: set[str] = set()
    for row in store.db.execute("SELECT id, conversation_id, provenance_json, created_at FROM qa_tickets"):
        provenance = json.loads(row["provenance_json"] or "{}")
        ids = extract_target_identifiers(
            conversation_id=row["conversation_id"],
            payload=provenance if isinstance(provenance, dict) else None,
        )
        if _matches_selectors(
            ids,
            created_at=row["created_at"],
            conversation_id=conv_sel,
            run_id=run_sel,
            scenario_id=scen_sel,
            cutoff=cutoff,
        ):
            matched_qa_ids.append(row["id"])
            if row["conversation_id"]:
                matched_qa_convs.add(row["conversation_id"])

    fb_set = set(matched_feedback_ids)
    op_set = set(matched_operator_ids)

    # 2. Compute proposal_feedback + unapproved proposal impacts (protecting immutable releases!).
    released_exemplar_proposals = {
        row[0]
        for row in store.db.execute(
            "SELECT e.proposal_id FROM exemplars e "
            "JOIN release_exemplars re ON re.exemplar_id = e.id"
        )
    }
    exemplar_proposals = {
        row[0] for row in store.db.execute("SELECT proposal_id FROM exemplars")
    }
    protected_proposals = released_exemplar_proposals | exemplar_proposals

    proposal_feedback_rows = [
        (row["proposal_id"], row["feedback_id"])
        for row in store.db.execute("SELECT proposal_id, feedback_id FROM proposal_feedback")
        if row["feedback_id"] in fb_set
    ]
    affected_proposal_ids = {pid for pid, _ in proposal_feedback_rows}

    proposals_to_delete: list[str] = []
    proposals_preserved_approved: list[str] = []
    for pid in sorted(affected_proposal_ids):
        prow = store.db.execute("SELECT id, status FROM proposals WHERE id=?", (pid,)).fetchone()
        if prow is None:
            continue
        if prow["status"] == "approved" or pid in protected_proposals:
            proposals_preserved_approved.append(pid)
        else:
            proposals_to_delete.append(pid)

    # 3. Compute gap_evidence + knowledge_gaps impact.
    gap_evidence_rows = [
        (row["gap_id"], row["source_kind"], row["source_id"])
        for row in store.db.execute("SELECT gap_id, source_kind, source_id FROM gap_evidence")
        if (row["source_kind"] == "feedback_event" and row["source_id"] in fb_set)
        or (row["source_kind"] == "operator_feedback" and row["source_id"] in op_set)
    ]
    removed_gap_ev_keys = set(gap_evidence_rows)
    affected_gap_ids = sorted({gid for gid, _, _ in gap_evidence_rows})

    gaps_to_delete: list[str] = []
    gaps_to_update: list[tuple[str, int]] = []
    for gid in affected_gap_ids:
        grow = store.db.execute("SELECT id, status FROM knowledge_gaps WHERE id=?", (gid,)).fetchone()
        if grow is None:
            continue
        all_ev = [
            (r["gap_id"], r["source_kind"], r["source_id"])
            for r in store.db.execute(
                "SELECT gap_id, source_kind, source_id FROM gap_evidence WHERE gap_id=?", (gid,)
            )
        ]
        remaining = sum(1 for item in all_ev if item not in removed_gap_ev_keys)
        if remaining == 0 and grow["status"] == "open":
            gaps_to_delete.append(gid)
        elif remaining > 0:
            gaps_to_update.append((gid, remaining))

    # 4. Compute lesson_evidence + lessons + unapproved skill_candidates impact.
    lesson_evidence_rows = [
        (row["lesson_id"], row["source_kind"], row["source_id"])
        for row in store.db.execute("SELECT lesson_id, source_kind, source_id FROM lesson_evidence")
        if (row["source_kind"] == "feedback_event" and row["source_id"] in fb_set)
        or (row["source_kind"] == "operator_feedback" and row["source_id"] in op_set)
    ]
    removed_lesson_ev_keys = set(lesson_evidence_rows)
    affected_lesson_ids = sorted({lid for lid, _, _ in lesson_evidence_rows})

    released_skill_ids = {
        row[0] for row in store.db.execute("SELECT skill_id FROM release_skills")
    }

    lessons_to_delete: list[str] = []
    lessons_to_update: list[tuple[str, int]] = []
    skills_to_delete: list[str] = []
    skills_preserved_approved: list[str] = []

    for lid in affected_lesson_ids:
        lrow = store.db.execute("SELECT id, status FROM lessons WHERE id=?", (lid,)).fetchone()
        if lrow is None:
            continue
        all_ev = [
            (r["lesson_id"], r["source_kind"], r["source_id"])
            for r in store.db.execute(
                "SELECT lesson_id, source_kind, source_id FROM lesson_evidence WHERE lesson_id=?",
                (lid,),
            )
        ]
        remaining = sum(1 for item in all_ev if item not in removed_lesson_ev_keys)
        skill_rows = list(
            store.db.execute(
                "SELECT id, status FROM skill_candidates WHERE lesson_id=?", (lid,)
            )
        )
        protected_skills = [
            s["id"]
            for s in skill_rows
            if s["status"] == "approved" or s["id"] in released_skill_ids
        ]
        if protected_skills:
            skills_preserved_approved.extend(protected_skills)
        if remaining == 0 and not protected_skills and lrow["status"] in ("open", "promoted"):
            for s in skill_rows:
                skills_to_delete.append(s["id"])
            lessons_to_delete.append(lid)
        elif remaining > 0:
            lessons_to_update.append((lid, remaining))

    # 5. Compute QT-06 tombstones when requested.
    tombstone_targets: list[tuple[str, str]] = []
    if tombstone:
        if conv_sel is not None:
            tombstone_targets.append(("conversation_id", conv_sel))
        if run_sel is not None:
            tombstone_targets.append(("run_id", run_sel))
        if scen_sel is not None:
            tombstone_targets.append(("scenario_id", scen_sel))
        if conv_sel is None and run_sel is None and scen_sel is None:
            for conv in sorted(matched_operator_convs | matched_qa_convs):
                tombstone_targets.append(("conversation_id", conv))
            for rid in sorted(matched_feedback_runs):
                tombstone_targets.append(("run_id", rid))
    tombstone_targets = sorted(set(tombstone_targets))
    tombstone_hashes = [tombstone_hash(kind, value) for kind, value in tombstone_targets]

    # 6. Scan (and only if apply=True, clean) explicit scratch artifact directories.
    matched_artifact_files, artifact_entries = _scan_artifacts(
        artifacts_dirs,
        conversation_id=conv_sel,
        run_id=run_sel,
        scenario_id=scen_sel,
        cutoff=cutoff,
        apply=apply,
    )

    # 7. Apply atomically in SQLite only when apply=True.
    if apply:
        stamp = now_iso()
        with store.db:
            if proposals_to_delete:
                store.db.executemany(
                    "DELETE FROM review_decisions WHERE proposal_id=?",
                    [(pid,) for pid in proposals_to_delete],
                )
                store.db.executemany(
                    "DELETE FROM proposal_feedback WHERE proposal_id=?",
                    [(pid,) for pid in proposals_to_delete],
                )
                store.db.executemany(
                    "DELETE FROM proposals WHERE id=?",
                    [(pid,) for pid in proposals_to_delete],
                )

            if proposal_feedback_rows:
                store.db.executemany(
                    "DELETE FROM proposal_feedback WHERE proposal_id=? AND feedback_id=?",
                    proposal_feedback_rows,
                )

            if gap_evidence_rows:
                store.db.executemany(
                    "DELETE FROM gap_evidence WHERE gap_id=? AND source_kind=? AND source_id=?",
                    gap_evidence_rows,
                )
            for gid, remaining in gaps_to_update:
                store.db.execute(
                    "UPDATE knowledge_gaps SET occurrence_count=?, updated_at=? WHERE id=?",
                    (remaining, stamp, gid),
                )
            if gaps_to_delete:
                store.db.executemany(
                    "DELETE FROM knowledge_gaps WHERE id=?",
                    [(gid,) for gid in gaps_to_delete],
                )

            if lesson_evidence_rows:
                store.db.executemany(
                    "DELETE FROM lesson_evidence WHERE lesson_id=? AND source_kind=? AND source_id=?",
                    lesson_evidence_rows,
                )
            for lid, remaining in lessons_to_update:
                store.db.execute(
                    "UPDATE lessons SET occurrence_count=?, updated_at=? WHERE id=?",
                    (remaining, stamp, lid),
                )
            if skills_to_delete:
                store.db.executemany(
                    "DELETE FROM skill_candidates WHERE id=?",
                    [(sid,) for sid in skills_to_delete],
                )
            if lessons_to_delete:
                store.db.executemany(
                    "DELETE FROM lessons WHERE id=?",
                    [(lid,) for lid in lessons_to_delete],
                )

            if matched_feedback_ids:
                store.db.executemany(
                    "DELETE FROM feedback_events WHERE id=?",
                    [(fid,) for fid in matched_feedback_ids],
                )
            if matched_operator_ids:
                store.db.executemany(
                    "DELETE FROM operator_feedback WHERE id=?",
                    [(oid,) for oid in matched_operator_ids],
                )
            if matched_qa_ids:
                store.db.executemany(
                    "DELETE FROM qa_tickets WHERE id=?",
                    [(qid,) for qid in matched_qa_ids],
                )

            for (kind, _), digest in zip(tombstone_targets, tombstone_hashes):
                store.db.execute(
                    "INSERT OR IGNORE INTO erasure_tombstones "
                    "(target_hash, target_kind, reason, actor_id, created_at) "
                    "VALUES (?, ?, ?, ?, ?)",
                    (digest, kind, reason_clean, actor_clean, stamp),
                )

    return {
        "dry_run": not apply,
        "applied": bool(apply),
        "tombstone": bool(tombstone),
        "selectors": {
            "conversation_id": conv_sel,
            "run_id": run_sel,
            "scenario_id": scen_sel,
            "older_than_days": older_than_days,
        },
        "counts": {
            "feedback_events": len(matched_feedback_ids),
            "operator_feedback": len(matched_operator_ids),
            "qa_tickets": len(matched_qa_ids),
            "proposal_feedback": len(proposal_feedback_rows),
            "proposals_deleted": len(proposals_to_delete),
            "proposals_preserved_approved": len(proposals_preserved_approved),
            "gap_evidence": len(gap_evidence_rows),
            "knowledge_gaps_deleted": len(gaps_to_delete),
            "knowledge_gaps_updated": len(gaps_to_update),
            "lesson_evidence": len(lesson_evidence_rows),
            "lessons_deleted": len(lessons_to_delete),
            "lessons_updated": len(lessons_to_update),
            "skill_candidates_deleted": len(skills_to_delete),
            "skill_candidates_preserved_approved": len(sorted(set(skills_preserved_approved))),
            "tombstones": len(tombstone_hashes),
            "artifact_files": len(matched_artifact_files),
            "artifact_entries": artifact_entries,
        },
        "affected": {
            "feedback_event_ids": matched_feedback_ids,
            "operator_feedback_ids": matched_operator_ids,
            "qa_ticket_ids": matched_qa_ids,
            "proposal_ids_deleted": proposals_to_delete,
            "proposal_ids_preserved_approved": proposals_preserved_approved,
            "gap_ids_deleted": gaps_to_delete,
            "gap_ids_updated": [gid for gid, _ in gaps_to_update],
            "lesson_ids_deleted": lessons_to_delete,
            "lesson_ids_updated": [lid for lid, _ in lessons_to_update],
            "skill_candidate_ids_deleted": skills_to_delete,
            "tombstone_hashes": tombstone_hashes,
            "artifact_files": matched_artifact_files,
        },
        "immutable_releases_intact": True,
    }
