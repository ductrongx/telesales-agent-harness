"""Compare role and turn-boundary metrics on hash-matched ASR evaluation runs."""
import argparse
from collections import Counter
import json
from pathlib import Path


def read(path):
    return json.loads(path.read_bytes())


def boundaries(turns, field):
    previous = None
    for turn in sorted(turns, key=lambda item: (item["start"], item["end"])):
        label = turn.get(field)
        if label in {None, "", "unknown"}:
            continue
        if previous is not None and previous[field] != turn[field]:
            yield (previous["end"] + turn["start"]) / 2
        previous = turn


def matches(predicted, reference, tolerance):
    predicted, reference = sorted(predicted), sorted(reference)
    i = j = matched = 0
    while i < len(predicted) and j < len(reference):
        delta = predicted[i] - reference[j]
        if abs(delta) <= tolerance:
            matched += 1
            i += 1
            j += 1
        elif delta < 0:
            i += 1
        else:
            j += 1
    return matched, len(predicted), len(reference)


def role_outcomes(turns, segments):
    """Use the first covering turn at each reference midpoint, as BTC does."""
    roles = {"agent": "A", "customer": "C"}
    for segment in segments:
        midpoint = (segment["start"] + segment["end"]) / 2
        hit = next((turn for turn in turns if turn["start"] <= midpoint <= turn["end"]), None)
        if hit is None:
            yield "uncovered"
            continue
        role = roles.get(hit.get("role"))
        yield "unknown" if role is None else ("correct" if role == segment["speaker"] else "wrong")


def role_seconds(turns, segments):
    """Measure role coverage over reference speech, including unassigned time."""
    totals = Counter()
    labels = {"agent": "A", "customer": "C"}
    for segment in segments:
        start, end = segment["start"], segment["end"]
        candidates = [turn for turn in turns if turn["start"] < end and turn["end"] > start]
        edges = {start, end}
        for turn in candidates:
            edges.update((max(start, turn["start"]), min(end, turn["end"])))
        ordered = sorted(edges)
        for left, right in zip(ordered, ordered[1:]):
            midpoint = (left + right) / 2
            hit = next((turn for turn in candidates if turn["start"] <= midpoint <= turn["end"]), None)
            role = labels.get(hit.get("role")) if hit is not None else None
            outcome = "unknown" if role is None else ("correct" if role == segment["speaker"] else "wrong")
            totals[outcome] += right - left
    return totals


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline", type=Path)
    parser.add_argument("candidate", type=Path)
    parser.add_argument("sidecars", type=Path)
    parser.add_argument("--tolerance", type=float, default=0.5)
    parser.add_argument("--partial", action="store_true", help="Compare only IDs available in both live runs")
    parser.add_argument("--replay-candidate-roles", action="store_true",
                        help="Reapply current role rules to saved candidate turns with no roles")
    parser.add_argument("--cohort", choices=("clean", "noisy"),
                        help="Restrict comparison to one noise group")
    parser.add_argument("--ground-truth", type=Path,
                        help="Reference manifest for --cohort (defaults to baseline/ground_truth.json)")
    args = parser.parse_args()
    if args.replay_candidate_roles:
        from ecommerce_callcenter_agent.audio.diarization import infer_speaker_roles
    dirs = [path / "predictions" for path in (args.baseline, args.candidate)]
    filenames = [{p.name for p in directory.glob("*.json")} for directory in dirs]
    shared = filenames[0] & filenames[1]
    if not shared or (not args.partial and filenames[0] != filenames[1]):
        parser.error("Both runs must contain the same prediction IDs.")
    if args.cohort:
        dialogues = read(args.ground_truth or args.baseline / "ground_truth.json")["dialogues"]
        wanted = {f"{row['id']}.json" for row in dialogues
                  if bool(row.get("noisy")) == (args.cohort == "noisy")}
        shared &= wanted
    totals = [[0, 0, 0] for _ in dirs]
    acoustic = [[0, 0, 0] for _ in dirs]
    roles = [Counter() for _ in dirs]
    seconds = [Counter() for _ in dirs]
    correct_by_role = [Counter() for _ in dirs]
    reference_roles = Counter()
    changes = Counter()
    regressions = []
    unknown = [Counter() for _ in dirs]
    scored_files = 0
    completed = 0
    changed_transcripts = 0
    relabeled = 0
    for name in sorted(shared):
        records = [read(directory / name) for directory in dirs]
        if (any(record.get("error") for record in records)
                or not records[0].get("audio_sha256")
                or records[0]["audio_sha256"] != records[1].get("audio_sha256")):
            parser.error(f"Incomplete or mismatched audio: {name}")
        if any("prediction" not in record for record in records):
            if args.partial:
                continue
            parser.error(f"Missing completed diarization prediction: {name}")
        completed += 1
        changed_transcripts += records[0]["prediction"]["text"] != records[1]["prediction"]["text"]
        predictions = [record["prediction"]["turns"] for record in records]
        if args.replay_candidate_roles and all(turn.get("role") == "unknown" for turn in predictions[1]):
            mapping = infer_speaker_roles([(turn["speaker_id"], turn["text"]) for turn in predictions[1]])
            relabeled += bool(mapping)
            predictions[1] = [dict(turn, role=mapping.get(turn["speaker_id"], "unknown"))
                              for turn in predictions[1]]
        for i, turns in enumerate(predictions):
            for turn in turns:
                if turn.get("speaker_id") == "unknown":
                    unknown[i]["turns"] += 1
                    unknown[i]["seconds"] += max(0, turn["end"] - turn["start"])
                    unknown[i]["words"] += len(turn["text"].split())
        sidecar = args.sidecars / f"{Path(name).stem}.segments.json"
        if not sidecar.is_file():
            continue
        scored_files += 1
        segments = read(sidecar)["segments"]
        reference_roles.update(segment["speaker"] for segment in segments)
        truth = list(boundaries(segments, "speaker"))
        outcomes = []
        for i, turns in enumerate(predictions):
            outcomes.append(list(role_outcomes(turns, segments)))
            roles[i].update(outcomes[i])
            seconds[i].update(role_seconds(turns, segments))
            correct_by_role[i].update(
                segment["speaker"] for segment, outcome in zip(segments, outcomes[i])
                if outcome == "correct"
            )
            found = matches(boundaries(turns, "role"), truth, args.tolerance)
            for j, value in enumerate(found):
                totals[i][j] += value
            found = matches(boundaries(turns, "speaker_id"), truth, args.tolerance)
            for j, value in enumerate(found):
                acoustic[i][j] += value
        changes.update((before, after) for before, after in zip(*outcomes) if before != after)
        if any(before == "correct" and after != "correct" for before, after in zip(*outcomes)):
            regressions.append(Path(name).stem)
    print(f"Scored {scored_files}/{completed} completed paired files, tolerance {args.tolerance:g}s")
    print(f"Changed full transcripts: {changed_transcripts}/{completed}")
    if args.replay_candidate_roles:
        print(f"Reapplied role rules to saved candidate turns: {relabeled}/{completed} relabeled files")
    for name, role_boundaries, voice_boundaries, missing, counts, by_role, duration in zip(
        ("Baseline", "Candidate"), totals, acoustic, unknown, roles, correct_by_role, seconds
    ):
        for label, (matched, predicted, reference) in (
            ("role", role_boundaries), ("acoustic", voice_boundaries)
        ):
            f1 = 200 * matched / (predicted + reference) if predicted + reference else 0
            print(f"{name}: {label} boundary F1={f1:.1f}% ({matched} matched, "
                  f"{predicted} predicted, {reference} reference)")
        print(f"{name}: unknown speaker across paired files: {missing['turns']} turns, "
              f"{missing['words']} words, {missing['seconds']:.1f} summed seconds")
        print(f"{name}: midpoint roles {counts['correct']}/{sum(counts.values())}, "
              f"{counts['wrong']} wrong, {counts['unknown']} unknown, {counts['uncovered']} uncovered")
        print(f"{name}: staff {by_role['A']}/{reference_roles['A']}, "
              f"customer {by_role['C']}/{reference_roles['C']}")
        total_seconds = sum(duration.values())
        if total_seconds:
            print(f"{name}: correct role over reference speech: "
                  f"{100 * duration['correct'] / total_seconds:.1f}% "
                  f"({duration['correct']:.1f}/{total_seconds:.1f}s), wrong {duration['wrong']:.1f}s")
    for (before, after), count in sorted(changes.items()):
        print(f"Role outcome {before} -> {after}: {count}")
    if regressions:
        print("Files with a lost correct role:", ", ".join(regressions))


if __name__ == "__main__":
    main()
