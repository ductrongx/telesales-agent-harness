"""Seed -> raw conversation -> one LLM review -> files."""
from __future__ import annotations

import argparse
import json
import random
import sys
from concurrent.futures import CancelledError, FIRST_COMPLETED, ThreadPoolExecutor, wait
from datetime import datetime, timezone
from pathlib import Path
from threading import Event
from typing import Any

from generation_progress import GenerationProgress

from llm import JsonLLM, get_llm_config
from prompts import CUSTOMER_SYSTEM, HOTLINE_SPEECH_RULES, JUDGE_SYSTEM, SALES_SYSTEM
from schemas import (ScenarioConversation, CustomerReply, HotlineReply, HotlineSalesReply,
                     SalesReply, SessionReview)
from seed_data import (INPUT_DIR, SeedData, communication_profile, customer_payload,
                       read_jsonl, sales_payload, speaker_profile, visible_history)
from catalog_metadata import BTC_OUTPUT, EXTENDED_OUTPUT, check_output_profile, record_output_profile
from dataset_stats import write_dataset_summary
from conversation_store import read_conversations, write_conversations


REVIEW_LOG = "judge_reviews.jsonl"
REVIEW_SUMMARY = "judge_summary.json"
# Text guidance only; whitespace counts do not measure real TTS duration.
HOTLINE_TEXT_WORDS_PER_MINUTE = 240


def write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporary.replace(path)


def review_session(data, session, history, turns, judge_llm, stop_reason=None):
    journey = data.journey_for(session)
    staff_context = sales_payload(data, session, history, turns)
    return judge_llm.complete_json(JUDGE_SYSTEM, {
        "session": {k: session.get(k) for k in (
            "session_id", "channel", "call_date", "audio_duration_min", "customer_need",
            "session_goal", "customer_state_before")},
        "persona": data.personas[journey["persona_id"]],
        "communication_profile": communication_profile(data, session),
        "customer_constraints": session.get("customer_constraints"),
        "speaker_profiles": {
            "customer": speaker_profile(data, session, "customer"),
            "agent": speaker_profile(data, session, "agent"),
        },
        "customer_identity": {k: data.customers[session["customer_id"]].get(k)
                              for k in ("name", "honorific", "phone", "province_city", "district", "address_detail")},
        "previous_visible_sessions": visible_history(history),
        "turns": turns, "stop_reason": stop_reason,
        "source_facts": {**data.source_facts(session, history, turns, full_catalog=True),
                         "known_orders": data.orders_for(session["customer_id"], session["call_date"])},
        "staff_instructions": staff_context["staff_instructions"],
        "simulation_capabilities": staff_context["simulation_capabilities"],
        "spoken_identifiers": staff_context.get("spoken_identifiers", []),
        "speech_rules": HOTLINE_SPEECH_RULES if session["channel"] == "hotline" else None,
    }, SessionReview)


def turn_hints(session, turns, pair, max_pairs):
    hints = {"turn_number": pair, "remaining_pairs": max_pairs - pair + 1}
    hints["turn_guidance"] = {
        "typical_sentences": [1, 2],
        "focus": "Một ý chính đang cần trả lời hoặc một câu hỏi tiếp theo; không đọc checklist.",
        "duration_is_quota": False,
    }
    if session["channel"] == "hotline":
        hints.update(hotline_speech_rules=HOTLINE_SPEECH_RULES,
                     target_audio_duration_min=session.get("audio_duration_min"))
        duration = session.get("audio_duration_min")
        if duration:
            target = round(duration * HOTLINE_TEXT_WORDS_PER_MINUTE)
            used = sum(len(t["text"].split()) for t in turns)
            hints["soft_word_budget"] = {"target": target, "used": used, "remaining": max(0, target - used)}
    return hints


def generate_session(data, session, history, customer_llm, sales_llm, judge_llm, max_pairs, on_stage=None):
    turns, stop_reason = [], "max_pairs"
    hotline = session["channel"] == "hotline"
    agent_proposed_closure = False
    for pair in range(1, max_pairs + 1):
        payload = customer_payload(data, session, history, turns)
        payload.update(turn_hints(session, turns, pair, max_pairs))
        payload["agent_proposed_closure"] = agent_proposed_closure
        if on_stage:
            on_stage(f"customer {pair}/{max_pairs}")
        customer = customer_llm.complete_json(CUSTOMER_SYSTEM, payload, HotlineReply if hotline else CustomerReply)
        turns.append({"idx": len(turns) + 1, "speaker": "C", "text": customer.text})
        payload = sales_payload(data, session, history, turns)
        payload.update(turn_hints(session, turns, pair, max_pairs))
        payload["customer_finished"] = customer.done
        if on_stage:
            on_stage(f"sales {pair}/{max_pairs}")
        sales = sales_llm.complete_json(SALES_SYSTEM, payload, HotlineSalesReply if hotline else SalesReply)
        turns.append({"idx": len(turns) + 1, "speaker": "A", "text": sales.text})
        agent_proposed_closure = sales.done
        if sales.handoff:
            stop_reason = "handoff"
            break
        if customer.done:
            stop_reason = "customer_done"
            break
    if on_stage:
        on_stage("judge")
    review = review_session(data, session, history, turns, judge_llm, stop_reason)
    journey = data.journey_for(session)
    customer_profile = speaker_profile(data, session, "customer")
    agent_profile = speaker_profile(data, session, "agent")
    common = {
        "session_id": session["session_id"], "journey_id": session["journey_id"],
        "session_index": int(session["session_index"]), "channel": session["channel"],
        "call_date": session["call_date"], "scenario_type": journey["scenario_type"],
        "persona_id": journey["persona_id"],
        "customer_gender": customer_profile["gender"],
        "customer_region": customer_profile["region"],
        "agent_gender": agent_profile["gender"], "agent_region": agent_profile["region"],
        "turns": turns, "stop_reason": stop_reason,
    }
    return common, common, review


def review_record(session, review, judge_llm, args, mode, stop_reason=None):
    config = getattr(judge_llm, "config", None)
    return {
        **{k: session[k] for k in ("customer_id", "session_id", "journey_id", "channel")},
        **review.model_dump(), "min_score": args.min_score, "passed": review.score >= args.min_score,
        "mode": mode, "tag": args.tag, "stop_reason": stop_reason,
        "judge_model": getattr(config, "model", None),
        "reviewed_at": datetime.now(timezone.utc).isoformat(),
    }


def save_reviews(output_dir: Path, records: list[dict[str, Any]], min_score: int) -> dict[str, Any]:
    output_dir.mkdir(parents=True, exist_ok=True)
    path = output_dir / REVIEW_LOG
    log = read_jsonl(path) if path.exists() else []
    log.extend(records)
    if records:
        temporary = path.with_suffix(".jsonl.tmp")
        temporary.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in log), encoding="utf-8")
        temporary.replace(path)
    session_ids = {s.session_id for row in read_conversations(output_dir) for s in row.sessions}
    latest = {r["session_id"]: r for r in log if r["session_id"] in session_ids}
    failed = sorted(sid for sid, r in latest.items() if r["score"] < min_score)
    unreviewed = sorted(session_ids - latest.keys())
    summary = {
        "min_score": min_score, "total_sessions": len(session_ids), "reviewed_sessions": len(latest),
        "passed_sessions": len(latest) - len(failed), "failed_sessions": failed,
        "unreviewed_sessions": unreviewed,
        "average_score": round(sum(r["score"] for r in latest.values()) / len(latest), 2) if latest else None,
        "all_passed": bool(session_ids) and not failed and not unreviewed,
    }
    write_json(output_dir / REVIEW_SUMMARY, summary)
    return summary


def review_existing(data, customer_ids, judge_llm, args):
    for cid in customer_ids:
        sessions = saved_sessions(args.output_dir, cid)
        if not sessions:
            print(f"{cid}: no saved conversation, skipped")
            continue
        history, reviews = [], []
        for item in sorted(sessions.values(), key=lambda s: (s["call_date"], s["journey_id"], s["session_index"])):
            session = data.sessions[item["session_id"]]
            review = review_session(data, session, history, item["turns"], judge_llm, item.get("stop_reason"))
            reviews.append(review_record(session, review, judge_llm, args, "review_existing", item.get("stop_reason")))
            history.append(item)
            print(f"{item['session_id']}: judge {review.score}/5")
        save_reviews(args.output_dir, reviews, args.min_score)


def select_customers(data, args):
    customer_ids = list(dict.fromkeys(args.customer or data.customer_ids()))
    unknown = set(customer_ids) - data.customers.keys()
    if unknown:
        raise ValueError(f"Unknown customers: {sorted(unknown)}")
    if args.shuffle_seed is not None:
        random.Random(args.shuffle_seed).shuffle(customer_ids)
    customer_ids = customer_ids[args.offset:]
    if args.sample_sessions is not None:
        selected, remaining = [], args.sample_sessions
        for cid in customer_ids:
            count = len(data.sessions_for_customer(cid))
            if 0 < count <= remaining:
                selected.append(cid)
                remaining -= count
        return selected
    if not args.full and not args.customer:
        if args.sample is not None or not args.retry_failed:
            customer_ids = customer_ids[:args.sample or 1]
    return list(dict.fromkeys(customer_ids))


def saved_sessions(output_dir, cid):
    return {
        session.session_id: session.model_dump()
        for row in read_conversations(output_dir) if row.customer_id == cid
        for session in row.sessions
    }


def generate_customer(data, cid, args, configs, report, existing, stop_event, target_session_ids=None):
    # Each customer owns its clients and history; workers never write shared files.
    clients, failure = [], None
    try:
        if stop_event.is_set():
            raise CancelledError()
        for config in configs:
            clients.append(JsonLLM(config))
        history, saved, reviews = [], [], []
        for session in data.sessions_for_customer(cid):
            sid = session["session_id"]
            if (sid in existing if target_session_ids is None else sid not in target_session_ids):
                if sid in existing:
                    history.append(existing[sid])
                continue
            if stop_event.is_set():
                break
            def stage_status(stage):
                if stop_event.is_set():
                    raise CancelledError()
                report(sid, stage)
            try:
                item, visible, review = generate_session(data, session, history, *clients, args.max_pairs, on_stage=stage_status)
            except CancelledError:
                break
            except Exception as error:
                failure = f"{sid}: {error}"
                break
            saved.append(item)
            history.append(visible)
            mode = "retry_failed" if args.retry_failed else "generated"
            reviews.append(review_record(session, review, clients[2], args, mode, visible["stop_reason"]))
            report(sid, "done", len(visible["turns"]), review.score)
        if not saved:
            if failure:
                raise RuntimeError(failure)
            raise CancelledError()
        by_journey = {}
        for session in saved:
            by_journey.setdefault(session["journey_id"], []).append(session)
        identity = {
            "customer_id": cid, "name": data.customers[cid]["name"],
            **{key: data.customers[cid].get(key) for key in (
                "honorific", "phone", "fb_id", "zalo_id", "region", "province_city",
                "district", "address_detail", "shared_phone_with")},
            "orders": data.customers[cid].get("orders") or [],
        }
        conversations = [
            ScenarioConversation.model_validate({
                **identity, "journey_id": jid,
                "sessions": sorted(sessions, key=lambda item: item["session_index"]),
            }).model_dump()
            for jid, sessions in by_journey.items()
        ]
    finally:
        if clients:
            report(cid, "closing clients")
        for client in clients:
            if close := getattr(client, "close", None):
                try:
                    close()
                except Exception as error:
                    failure = failure or f"closing clients: {error}"
    return conversations, reviews, failure


def save_customer(data, cid, args, result):
    conversations, reviews, _ = result
    merged = {(row.customer_id, row.journey_id): row.model_dump()
              for row in read_conversations(args.output_dir)}
    for conversation in conversations:
        key = (conversation["customer_id"], conversation["journey_id"])
        sessions = {s["session_id"]: s for s in merged.get(key, {}).get("sessions", [])}
        sessions.update({s["session_id"]: s for s in conversation["sessions"]})
        # Retrying a session must not refresh existing identity/order metadata from seed.
        identity = merged.get(key, conversation) if args.retry_failed else conversation
        merged[key] = {
            **identity, "sessions": sorted(sessions.values(), key=lambda s: s["session_index"]),
        }
    write_conversations(args.output_dir, merged.values())
    save_reviews(args.output_dir, reviews, args.min_score)
    write_dataset_summary(args.output_dir)


def failed_session_ids(data, args, customer_ids, persisted):
    requested = set(args.session_id)
    unknown = requested - data.sessions.keys()
    if unknown:
        raise ValueError(f"Unknown sessions: {sorted(unknown)}")
    path = args.output_dir / REVIEW_LOG
    latest = {row["session_id"]: row for row in read_jsonl(path)} if path.exists() else {}
    return {
        session.session_id
        for row in persisted if row.customer_id in customer_ids
        for session in row.sessions
        if session.session_id in data.sessions
        and (not requested or session.session_id in requested)
        and session.session_id in latest
        and latest[session.session_id]["score"] < args.min_score
    }


def run(args) -> int:
    data = SeedData.load(args.input_dir)
    if args.output_dir is None:
        args.output_dir = EXTENDED_OUTPUT if data.catalog.mode == "extended" else BTC_OUTPUT
    check_output_profile(args.output_dir, data.catalog)
    customer_ids = select_customers(data, args)
    target_session_ids = None
    persisted = None
    if args.retry_failed:
        persisted = read_conversations(args.output_dir)
        target_session_ids = failed_session_ids(data, args, customer_ids, persisted)
        customer_ids = [cid for cid in customer_ids if any(
            s["session_id"] in target_session_ids for s in data.sessions_for_customer(cid))]
        print(f"Retrying {len(target_session_ids)} failed sessions for {len(customer_ids)} customers")
        for cid in customer_ids:
            selected = [s["session_id"] for s in data.sessions_for_customer(cid)
                        if s["session_id"] in target_session_ids]
            print(f"{cid}: {', '.join(selected)}")
            saved = {s.session_id for row in persisted if row.customer_id == cid for s in row.sessions}
            seen_retry, later = False, []
            for session in data.sessions_for_customer(cid):
                sid = session["session_id"]
                if sid in target_session_ids:
                    seen_retry = True
                elif seen_retry and sid in saved:
                    later.append(sid)
            if later:
                print(f"Continuity warning: retained later sessions may reference old dialogue: {', '.join(later)}")
        if not target_session_ids:
            print("No matching failed sessions; nothing changed.")
            return 0
    else:
        print(f"Selected {len(customer_ids)} customers, {sum(len(data.sessions_for_customer(c)) for c in customer_ids)} sessions")
    if args.dry_run:
        print(f"Catalog {data.catalog.mode}, SHA-256 {data.catalog.hash}, {len(data.products)} base products")
        if not args.retry_failed:
            for cid in customer_ids:
                print(f"{cid}: {', '.join(s['session_id'] + '/' + s['channel'] for s in data.sessions_for_customer(cid))}")
        return 0
    if persisted is None:
        persisted = read_conversations(args.output_dir)  # Reject corrupt output before any API call.
    record_output_profile(args.output_dir, data.catalog)
    if args.review_existing:
        judge = JsonLLM(get_llm_config("JUDGE"))
        try:
            review_existing(data, customer_ids, judge, args)
        finally:
            judge.close()
        write_dataset_summary(args.output_dir)
        return 0
    existing = {cid: {} for cid in customer_ids}
    if not args.overwrite:
        for row in persisted:
            if row.customer_id in existing:
                existing[row.customer_id].update({s.session_id: s.model_dump() for s in row.sessions})
    customer_ids = [cid for cid in customer_ids if any(
        (s["session_id"] in target_session_ids if target_session_ids is not None
         else s["session_id"] not in existing[cid])
        for s in data.sessions_for_customer(cid))]
    if not customer_ids:
        print("Selected conversations already exist; use a new output directory or --overwrite.")
        write_dataset_summary(args.output_dir)
        return 0
    configs = [get_llm_config(role) for role in ("CUSTOMER", "SALES", "JUDGE")]
    total = (len(target_session_ids) if target_session_ids is not None else sum(
        s["session_id"] not in existing[cid] for cid in customer_ids
        for s in data.sessions_for_customer(cid)))
    workers = min(args.workers, len(customer_ids))
    print(f"Generating {total} sessions with {workers} workers")
    print(f"Output directory: {args.output_dir.resolve()}")
    failures = []
    interrupted, saved_ids = False, set()
    stop_event = Event()
    with GenerationProgress(total, workers, customer_ids) as progress:
        def report(sid, stage, turns=None, score=None):
            cid = data.sessions[sid]["customer_id"] if sid in data.sessions else sid
            progress.report(cid, sid, stage, turns, score)
        with ThreadPoolExecutor(max_workers=workers) as executor:
            futures = {executor.submit(generate_customer, data, cid, args, configs, report,
                                       existing[cid], stop_event, target_session_ids=target_session_ids): cid
                       for cid in customer_ids}
            while futures:
                try:
                    done, _ = wait(futures, timeout=1, return_when=FIRST_COMPLETED)
                    for future in done:
                        cid = futures[future]
                        persisted, error_message = [], None
                        try:
                            result = future.result()
                            save_customer(data, cid, args, result)
                        except CancelledError:
                            status = "stopped"
                        except Exception as error:
                            status = "failed"
                            failures.append(cid)
                            error_message = str(error)
                        else:
                            status = "saved"
                            if result[2]:
                                status = "saved / failed"
                                failures.append(cid)
                                error_message = result[2]
                            persisted = [s["session_id"] for row in result[0] for s in row["sessions"]]
                            saved_ids.update(persisted)
                        del futures[future]
                        progress.finish_customer(cid, persisted, status, error_message)
                except KeyboardInterrupt:
                    interrupted = True
                    stop_event.set()
                    for future in list(futures):
                        if future.cancel():
                            progress.finish_customer(futures[future], [], "stopped")
                            del futures[future]
                    progress.stopping()
    if interrupted:
        print(f"Interrupted. Saved {len(saved_ids)}/{total} new sessions to {args.output_dir}. Rerun the same command to continue.")
        write_dataset_summary(args.output_dir)
        return 130
    print(f"Saved to {args.output_dir}; failed customers: {failures or 'none'}")
    write_dataset_summary(args.output_dir)
    return 1 if failures else 0


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input-dir", type=Path, default=INPUT_DIR)
    parser.add_argument("--output-dir", type=Path,
                        help="Dataset root; raw conversations are stored under conversation/conversations.jsonl")
    selection = parser.add_mutually_exclusive_group()
    selection.add_argument("--customer", action="append", help="Customer ID; repeat to select several")
    selection.add_argument("--sample", type=int, default=None, help="First N customers in seed (default: 1, all for retry-failed)")
    selection.add_argument("--sample-sessions", type=int, help="Up to N sessions, keeping complete customer journeys")
    selection.add_argument("--full", action="store_true")
    parser.add_argument("--offset", type=int, default=0)
    parser.add_argument("--shuffle-seed", type=int, help="Reproducibly shuffle customers before offset/sample")
    parser.add_argument("--max-pairs", type=int, default=8)
    parser.add_argument("--workers", type=int, default=8, help="Concurrent customers (default: 8; use 1 for serial)")
    parser.add_argument("--min-score", type=int, default=4)
    parser.add_argument("--tag", default="", help="Optional prompt iteration label in review log")
    parser.add_argument("--overwrite", action="store_true")
    parser.add_argument("--review-existing", action="store_true")
    parser.add_argument("--retry-failed", action="store_true",
                        help="Regenerate only saved sessions whose latest review is below min-score; retain all others")
    parser.add_argument("--session-id", action="append", default=[],
                        help="Filter retry-failed to these session IDs; repeat to select several")
    parser.add_argument("--dry-run", action="store_true", help="Read seed and selection without API calls or writes")
    args = parser.parse_args(argv)
    if ((args.sample is not None and args.sample < 1) or (args.sample_sessions is not None and args.sample_sessions < 1)
            or args.offset < 0 or args.max_pairs < 1 or args.workers < 1 or not 1 <= args.min_score <= 5):
        parser.error("sample/sample-sessions/max-pairs/workers must be positive; offset >= 0; min-score in 1..5")
    if args.review_existing and args.overwrite:
        parser.error("--review-existing cannot be combined with --overwrite")
    if args.retry_failed and (args.overwrite or args.review_existing):
        parser.error("--retry-failed cannot be combined with --overwrite or --review-existing")
    if args.session_id and not args.retry_failed:
        parser.error("--session-id requires --retry-failed")
    return args


if __name__ == "__main__":
    raise SystemExit(run(parse_args()))
