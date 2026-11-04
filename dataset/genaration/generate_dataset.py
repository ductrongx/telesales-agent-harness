"""Seed -> role-play conversation -> hotline labels -> one LLM review -> files."""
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

from llm import ROOT, JsonLLM, get_agent_voice_metadata, get_llm_config
from entity_contract import ENTITY_RULES, aggregate_entities
from prompts import CUSTOMER_SYSTEM, ENTITY_SYSTEM, HOTLINE_SPEECH_RULES, JUDGE_SYSTEM, SALES_SYSTEM
from schemas import (CustomerConversation, CustomerReply, EntityResponse, GroundTruthDialogue, HotlineReply,
                     GroundTruthDocument, SalesReply, SessionReview, Turn)
from seed_data import (INPUT_DIR, SeedData, communication_profile, customer_payload,
                       read_jsonl, sales_payload, visible_history)

REVIEW_LOG = "judge_reviews.jsonl"
REVIEW_SUMMARY = "judge_summary.json"
# Text guidance only; whitespace counts do not measure real TTS duration.
HOTLINE_TEXT_WORDS_PER_MINUTE = 240


def write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporary.replace(path)


def load_ground_truth(output: Path) -> dict[str, Any]:
    path = output / "asr" / "ground_truth.json"
    if path.exists():
        return GroundTruthDocument.model_validate_json(path.read_text(encoding="utf-8")).model_dump(exclude_none=True)
    return GroundTruthDocument(
        description="Hội thoại hotline tổng hợp từ seed để tạo audio và chấm ASR.",
        normalization_rule=(
            "Trước khi tính WER/CER: lowercase, NFC, bỏ dấu câu, gộp khoảng trắng; "
            "số viết bằng chữ như lời nói. Entity chuẩn hóa sau ITN. Cấp hội thoại "
            "gom giá trị không trùng theo thứ tự nhắc; nhiều giá trị dùng list và "
            "khai báo trong entities_multi."
        ),
        hypotheses_format=(
            'hypotheses.json = {"<dialogue_id>": {"text": "<transcript>", "entities": {}, '
            '"turns": [{"idx": 1, "speaker": "A|C", "text": "...", "entities": {}}]}}. '
            "turns optional; speaker/start/end support diarization."
        ),
        dialogues=[],
    ).model_dump(exclude_none=True)


def annotate_call(data, session, turns, judge_llm):
    payload = {"call_date": session["call_date"],
               "turns": [{k: turn[k] for k in ("idx", "speaker", "text")} for turn in turns],
               "product_identity": data.product_identities()}
    valid_skus = {product["sku"] for product in payload["product_identity"]}
    expected = {turn["idx"] for turn in turns}
    for attempt in range(3):
        labels = judge_llm.complete_json(ENTITY_SYSTEM, payload, EntityResponse)
        by_idx = {item.idx: item.entities for item in labels.turns}
        if set(by_idx) != expected:
            payload["format_error"] = f"turns must contain exactly these idx values: {sorted(expected)}"
            continue
        unknown = {
            sku for entities in by_idx.values()
            for sku in (entities.get("sku") if isinstance(entities.get("sku"), list)
                        else [entities["sku"]] if "sku" in entities else [])
            if sku not in valid_skus
        }
        if unknown:
            payload["format_error"] = f"Unknown SKU: {sorted(unknown)}; use product_identity or omit unresolved sku"
            continue
        try:
            annotated = [
                Turn.model_validate({**turn, "entities": by_idx[turn["idx"]]}).model_dump(exclude_none=True)
                for turn in turns
            ]
        except ValueError as error:
            payload["format_error"] = str(error)
            continue
        entities, _ = aggregate_entities(annotated)
        return annotated, entities
    raise ValueError(f"{session['session_id']}: entity labels do not match transcript/identity contract")


def review_session(data, session, history, turns, judge_llm, entities=None, stop_reason=None):
    journey = data.journeys[session["journey_id"]]
    return judge_llm.complete_json(JUDGE_SYSTEM, {
        "session": {k: session.get(k) for k in ("session_id", "channel", "call_date", "audio_duration_min")},
        "persona": data.personas[journey["persona_id"]],
        "communication_profile": communication_profile(data, session),
        "customer_constraints": session.get("customer_constraints"),
        "customer_identity": {k: data.customers[session["customer_id"]].get(k)
                              for k in ("name", "honorific", "phone", "province_city", "district", "address_detail")},
        "previous_visible_sessions": visible_history(history),
        "turns": turns, "aggregate_entities": entities, "stop_reason": stop_reason,
        "source_facts": {**data.source_facts(session, history, turns, full_catalog=True),
                         "known_orders": data.orders_for(session["customer_id"], session["call_date"])},
        "speech_rules": HOTLINE_SPEECH_RULES if session["channel"] == "hotline" else None,
        "entity_rules": ENTITY_RULES if session["channel"] == "hotline" else None,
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
        sales = sales_llm.complete_json(SALES_SYSTEM, payload, HotlineReply if hotline else SalesReply)
        turns.append({"idx": len(turns) + 1, "speaker": "A", "text": sales.text})
        agent_proposed_closure = sales.done
        # Sales finishing an answer does not mean the customer has finished asking.
        if customer.done:
            stop_reason = "customer_done"
            break
    if hotline and on_stage:
        on_stage("entities")
    annotated, entities = annotate_call(data, session, turns, judge_llm) if hotline else (turns, None)
    if on_stage:
        on_stage("judge")
    review = review_session(data, session, history, annotated, judge_llm, entities, stop_reason)
    common = {k: session[k] for k in ("session_id", "journey_id", "channel", "call_date")}
    common["session_index"] = int(session["session_index"])
    history_item = {**common, "turns": annotated, "stop_reason": stop_reason}
    if not hotline:
        return {**common, "turns": turns}, None, history_item, review
    crm = data.customers[session["customer_id"]]
    honorific = crm.get("honorific")
    gender, region = get_agent_voice_metadata()
    dialogue = GroundTruthDialogue.model_validate({
        "id": session["session_id"], "customer_region": session.get("voice_region") or crm.get("region"),
        "customer_gender": "f" if honorific in {"chị", "cô", "bà"} else "m" if honorific in {"anh", "chú", "ông"} else "u",
        "agent_gender": gender, "agent_region": region,
        "scenario_ref": f"{session['journey_id']}/{session['session_id']}", "noisy": False,
        "note": "Transcript tổng hợp; audio được tạo sau từ lời thoại này.",
        "turns": annotated, "full_text": " ".join(t["text"] for t in annotated),
        "entities_multi": aggregate_entities(annotated)[1],
        "entities": entities, "n_turns": len(annotated),
    }).model_dump(exclude_none=True)
    return {**common, "audio_path": f"audio/{session['session_id']}.wav"}, dialogue, history_item, review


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
    session_ids = {
        s["session_id"] for file in (output_dir / "conversations").glob("*.json")
        for s in json.loads(file.read_text(encoding="utf-8"))["sessions"]
    }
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


def review_existing(data, customer_ids, judge_llm, args, ground_truth):
    dialogues = {d["id"]: d for d in ground_truth["dialogues"]}
    for cid in customer_ids:
        path = args.output_dir / "conversations" / f"{cid}.json"
        if not path.exists():
            print(f"{cid}: no saved conversation, skipped")
            continue
        saved = json.loads(path.read_text(encoding="utf-8"))
        history, reviews = [], []
        for item in sorted(saved["sessions"], key=lambda s: (s["call_date"], s["journey_id"], s["session_index"])):
            session = data.sessions[item["session_id"]]
            dialogue = dialogues.get(item["session_id"]) if item["channel"] == "hotline" else None
            if item["channel"] == "hotline" and dialogue is None:
                raise ValueError(f"Missing transcript for {item['session_id']}")
            turns = dialogue["turns"] if dialogue else item["turns"]
            review = review_session(data, session, history, turns, judge_llm,
                                    dialogue["entities"] if dialogue else None)
            reviews.append(review_record(session, review, judge_llm, args, "review_existing"))
            history.append({**item, "turns": turns})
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
        customer_ids = customer_ids[:args.sample]
    return list(dict.fromkeys(customer_ids))


def saved_sessions(output_dir, cid):
    path = output_dir / "conversations" / f"{cid}.json"
    if not path.exists():
        return {}
    return {s["session_id"]: s for s in json.loads(path.read_text(encoding="utf-8"))["sessions"]}


def generate_customer(data, cid, args, configs, report, existing, ground_truth, stop_event):
    # Each customer owns its clients and history; workers never write shared files.
    clients, failure = [], None
    try:
        if stop_event.is_set():
            raise CancelledError()
        for config in configs:
            clients.append(JsonLLM(config))
        history, saved, dialogues, reviews = [], [], [], []
        transcripts = {d["id"]: d for d in ground_truth["dialogues"]}
        for session in data.sessions_for_customer(cid):
            sid = session["session_id"]
            if sid in existing:
                item = existing[sid]
                if item["channel"] == "hotline" and sid not in transcripts:
                    raise ValueError(f"Missing saved transcript for {sid}")
                turns = transcripts[sid]["turns"] if item["channel"] == "hotline" else item["turns"]
                history.append({**item, "turns": turns})
                continue
            if stop_event.is_set():
                break

            def stage_status(stage):
                if stop_event.is_set():
                    raise CancelledError()
                report(sid, stage)

            try:
                item, dialogue, visible, review = generate_session(
                    data, session, history, *clients, args.max_pairs, on_stage=stage_status)
            except CancelledError:
                break
            except Exception as error:
                failure = f"{sid}: {error}"
                break
            saved.append(item)
            if dialogue:
                dialogues.append(dialogue)
            history.append(visible)
            reviews.append(review_record(session, review, clients[2], args, "generated", visible["stop_reason"]))
            report(sid, "done", len(visible["turns"]), review.score)
        if not saved:
            if failure:
                raise RuntimeError(failure)
            raise CancelledError()
        conversation = CustomerConversation.model_validate({
            "customer_id": cid, "name": data.customers[cid]["name"], "sessions": saved
        }).model_dump(exclude_none=True)
    finally:
        if clients:
            report(cid, "closing clients")
        for client in clients:
            if close := getattr(client, "close", None):
                try:
                    close()
                except Exception as error:
                    failure = failure or f"closing clients: {error}"
    return conversation, dialogues, reviews, failure


def save_customer(data, cid, args, result, ground_truth):
    conversation, dialogues, reviews, _ = result
    replaced = {s["session_id"] for s in conversation["sessions"]}
    merged = {**saved_sessions(args.output_dir, cid), **{s["session_id"]: s for s in conversation["sessions"]}}
    conversation = {**conversation, "sessions": sorted(merged.values(), key=lambda s: (
        s["call_date"], s["journey_id"], s["session_index"]))}
    updated = {**ground_truth, "dialogues": sorted(
        [d for d in ground_truth["dialogues"] if d["id"] not in replaced] + dialogues,
        key=lambda d: d["id"])}
    if dialogues or len(updated["dialogues"]) != len(ground_truth["dialogues"]):
        GroundTruthDocument.model_validate(updated)
        write_json(args.output_dir / "asr" / "ground_truth.json", updated)
    write_json(args.output_dir / "conversations" / f"{cid}.json", conversation)
    save_reviews(args.output_dir, reviews, args.min_score)
    return updated


def run(args) -> int:
    data = SeedData.load(args.input_dir)
    customer_ids = select_customers(data, args)
    print(f"Selected {len(customer_ids)} customers, {sum(len(data.sessions_for_customer(c)) for c in customer_ids)} sessions")
    if args.dry_run:
        for cid in customer_ids:
            print(f"{cid}: {', '.join(s['session_id'] + '/' + s['channel'] for s in data.sessions_for_customer(cid))}")
        return 0
    ground_truth = load_ground_truth(args.output_dir)
    if (args.output_dir / REVIEW_LOG).exists():
        read_jsonl(args.output_dir / REVIEW_LOG)  # Detect malformed logs before spending API calls.
    if args.review_existing:
        judge = JsonLLM(get_llm_config("JUDGE"))
        try:
            review_existing(data, customer_ids, judge, args, ground_truth)
        finally:
            judge.close()
        return 0
    existing = {cid: {} if args.overwrite else saved_sessions(args.output_dir, cid) for cid in customer_ids}
    customer_ids = [cid for cid in customer_ids if any(
        s["session_id"] not in existing[cid] for s in data.sessions_for_customer(cid))]
    if not customer_ids:
        print("Selected conversations already exist; use a new output directory or --overwrite.")
        return 0
    configs = [get_llm_config(role) for role in ("CUSTOMER", "SALES", "JUDGE")]
    total = sum(s["session_id"] not in existing[cid] for cid in customer_ids
                for s in data.sessions_for_customer(cid))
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
                                       existing[cid], ground_truth, stop_event): cid
                       for cid in customer_ids}
            while futures:
                try:
                    done, _ = wait(futures, timeout=1, return_when=FIRST_COMPLETED)
                    for future in done:
                        cid = futures[future]
                        persisted = []
                        error_message = None
                        try:
                            result = future.result()
                            ground_truth = save_customer(data, cid, args, result, ground_truth)
                        except CancelledError:
                            status = "stopped"
                        except Exception as error:
                            status = "failed"
                            failures.append(cid)
                            error_message = str(error)
                        else:
                            status = "saved"
                            if result[3]:
                                status = "saved / failed"
                                failures.append(cid)
                                error_message = result[3]
                            persisted = [s["session_id"] for s in result[0]["sessions"]]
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
        return 130
    print(f"Saved to {args.output_dir}; failed customers: {failures or 'none'}")
    return 1 if failures else 0


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input-dir", type=Path, default=INPUT_DIR)
    parser.add_argument("--output-dir", type=Path, default=ROOT / "dataset" / "generated")
    selection = parser.add_mutually_exclusive_group()
    selection.add_argument("--customer", action="append", help="Customer ID; repeat to select several")
    selection.add_argument("--sample", type=int, default=1, help="First N customers in seed")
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
    parser.add_argument("--dry-run", action="store_true", help="Read seed and selection without API calls or writes")
    args = parser.parse_args(argv)
    if (args.sample < 1 or (args.sample_sessions is not None and args.sample_sessions < 1)
            or args.offset < 0 or args.max_pairs < 1 or args.workers < 1 or not 1 <= args.min_score <= 5):
        parser.error("sample/sample-sessions/max-pairs/workers must be positive; offset >= 0; min-score in 1..5")
    if args.review_existing and args.overwrite:
        parser.error("--review-existing cannot be combined with --overwrite")
    return args


if __name__ == "__main__":
    raise SystemExit(run(parse_args()))
