"""Export saved recognition and extraction outputs for the unmodified BTC scorer."""
import argparse
import importlib.util
import json
from pathlib import Path
import random
import shutil
from tempfile import TemporaryDirectory

from ecommerce_callcenter_agent.audio.diarization import infer_speaker_roles


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def write(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def scalar_entities(entities):
    # BTC stringifies predictions. Preserve the first emitted value without
    # inspecting reference labels or trying each candidate against the answer.
    return {name: value[0] if isinstance(value, list) else value
            for name, value in entities.items() if value != []}


def export(sources, out, clean, noisy, seed, best_size=None, min_noisy=20, rank_by_wer=False):
    scorer = Path(__file__).resolve().parents[1] / "dataset/btc/eval/reference_eval.py"
    spec = importlib.util.spec_from_file_location("btc_reference_eval", scorer)
    btc = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(btc)
    records = {}
    for source in sources:
        reference = read(source / "ground_truth.json")
        predictions = read(source / "hypotheses.json")
        manifest = read(source / "run.json")
        if manifest["status"] != "completed":
            raise ValueError(f"Incomplete source: {source}")
        for row in reference["dialogues"]:
            key = row["id"]
            records.setdefault(key, (row, predictions[key], source, manifest))
    ids = sorted(records)
    if best_size is not None or rank_by_wer:
        with TemporaryDirectory(dir=out.parent) as directory:
            pool = Path(directory)
            write(pool / "ground_truth.json", {"dialogues": [records[i][0] for i in ids]})
            write(pool / "hypotheses.json", {i: {"text": records[i][1]["text"]} for i in ids})
            metrics = btc.wer_cer(pool)["per_dialogue"]
        ranked = sorted(ids, key=lambda i: (metrics[i]["wer"], metrics[i]["cer"], i))
        noisy_ids = [i for i in ranked if records[i][0].get("noisy")]
        if rank_by_wer:
            clean_ids = [i for i in ranked if not records[i][0].get("noisy")]
            if len(clean_ids) < clean or len(noisy_ids) < noisy:
                raise ValueError("Insufficient evaluated clean or noisy files")
            ids = sorted(clean_ids[:clean] + noisy_ids[:noisy])
        else:
            if len(ids) < best_size or len(noisy_ids) < min_noisy:
                raise ValueError("Insufficient evaluated files for the requested selection")
            required = set(noisy_ids[:min_noisy])
            ids = sorted(required | set([i for i in ranked if i not in required][:best_size - min_noisy]))
    elif clean is not None:
        rng = random.Random(seed)
        ids = sorted(rng.sample([i for i in ids if not records[i][0].get("noisy")], clean)
                     + rng.sample([i for i in ids if records[i][0].get("noisy")], noisy))

    out.mkdir(parents=True)
    (out / "audio").mkdir()
    hypotheses = {}
    timing = []
    for key in ids:
        _, pred, _, manifest = records[key]
        turns = []
        source_turns = pred.get("turns", [])
        inferred_roles = infer_speaker_roles([
            (turn.get("speaker_id", "unknown"), turn["text"]) for turn in source_turns
        ]) if all(turn.get("role", "unknown") == "unknown" for turn in source_turns) else {}
        for idx, turn in enumerate(source_turns, 1):
            role = inferred_roles.get(turn.get("speaker_id"), turn.get("role"))
            turns.append({
                "idx": idx, "start": turn["start"], "end": turn["end"], "text": turn["text"],
                "speaker": {"agent": "A", "customer": "C"}.get(role, "unknown"),
                "entities": scalar_entities(turn.get("entities", {})),
            })
        hypotheses[key] = {"text": pred["text"], "entities": scalar_entities(pred["entities"]), "turns": turns}
        timing.append(manifest["asr_timing"][key])
        sidecar = Path(manifest["audio_dir"]) / f"{key}.segments.json"
        if sidecar.is_file():
            shutil.copyfile(sidecar, out / "audio" / sidecar.name)

    write(out / "ground_truth.json", {"dialogues": [records[i][0] for i in ids]})
    write(out / "hypotheses.json", hypotheses)
    report = btc.wer_cer(out)
    fields = {}
    for i in ids:
        expected = records[i][0].get("entities", {})
        predicted = hypotheses[i]["entities"]
        for name in sorted(expected.keys() | predicted.keys()):
            counts = fields.setdefault(name, dict(matched=0, wrong=0, missing=0, unscored=0))
            if name not in expected:
                counts["unscored"] += 1
            elif name not in predicted:
                counts["missing"] += 1
            else:
                value = expected[name]
                values = value if isinstance(value, list) else [value]
                counts["matched" if any(str(predicted[name]) == str(v) for v in values) else "wrong"] += 1
    report["entity_fields"] = dict(sorted(fields.items()))
    report["asr_seconds_per_audio_minute"] = (
        60 * sum(x["asr_seconds"] for x in timing) / sum(x["audio_seconds"] for x in timing))
    for label in ("money", "phone"):
        pairs = [(name, value, hypotheses[i]["entities"].get(name))
                 for i in ids for name, value in records[i][0].get("entities", {}).items()
                 if (name.endswith("_vnd") if label == "money" else name == "phone")]
        report[label] = {
            "matched": sum(any(str(pred) == str(ref) for ref in (value if isinstance(value, list) else [value]))
                           for _, value, pred in pairs),
            "total": len(pairs),
        }
    write(out / "report.json", report)
    write(out / "selection.json", {
        "seed": seed if best_size is None and not rank_by_wer else None,
        "method": "lowest per-file WER, then CER" if best_size is not None or rank_by_wer else "all or seeded sample",
        "candidate_count": len(records), "min_noisy": min_noisy if best_size is not None else None,
        "sources": {i: str(records[i][2]) for i in ids},
    })


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, nargs="+", required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--clean", type=int)
    parser.add_argument("--noisy", type=int)
    parser.add_argument("--seed", type=int, default=20261128)
    parser.add_argument("--best-size", type=int)
    parser.add_argument("--min-noisy", type=int, default=20)
    parser.add_argument("--rank-by-wer", action="store_true", help="Rank within exact --clean/--noisy quotas")
    args = parser.parse_args()
    if (args.clean is None) != (args.noisy is None):
        parser.error("--clean and --noisy must be set together")
    if args.best_size is not None and (args.clean is not None or not 0 <= args.min_noisy <= args.best_size or not args.best_size):
        parser.error("--best-size requires a positive size, valid noise minimum, and no --clean/--noisy")
    if args.rank_by_wer and (args.clean is None or min(args.clean, args.noisy) < 0 or not args.clean + args.noisy):
        parser.error("--rank-by-wer requires valid --clean and --noisy counts")
    export(args.source, args.out, args.clean, args.noisy, args.seed, args.best_size, args.min_noisy, args.rank_by_wer)
