"""Đo baseline ASR của main; không khởi tạo LLM hoặc diarization."""
from __future__ import annotations

import argparse
import hashlib
import importlib.metadata
import inspect
import json
import os
from pathlib import Path
import platform
import statistics
import subprocess
import sys
import time
import unicodedata
import re

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
from ecommerce_callcenter_agent.audio.recognition import LocalRecognizer
from ecommerce_callcenter_agent.evaluation.asr_normalize import normalize_asr_text


def digest(path):
    result = hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            result.update(block)
    return result.hexdigest()


def write(path, value):
    tmp = path.with_suffix(path.suffix + '.tmp')
    tmp.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding='utf-8')
    os.replace(tmp, path)


def distance(a, b):
    row = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        nxt = [i]
        for j, y in enumerate(b, 1):
            nxt.append(min(nxt[-1] + 1, row[j] + 1, row[j-1] + (x != y)))
        row = nxt
    return row[-1]


def score(ref, hyp):
    return {'word_errors': distance(ref.split(), hyp.split()), 'words': len(ref.split()),
            'char_errors': distance(ref.replace(' ', ''), hyp.replace(' ', '')),
            'chars': len(ref.replace(' ', ''))}


def basic(s):
    return re.sub(r'\s+', ' ', re.sub(r'[^\w\s]', ' ', unicodedata.normalize('NFC', s.lower()))).strip()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--model-path', required=True)
    ap.add_argument('--model-name', default='small')
    ap.add_argument('--beam-size', type=int)
    ap.add_argument('--no-previous-text', action='store_true')
    ap.add_argument('--no-vad', action='store_true')
    ap.add_argument('--initial-prompt', help='Gợi ý từ vựng chung, không lấy từ ground truth')
    ap.add_argument('--cpu-threads', type=int, default=0)
    ap.add_argument('--revision', required=True)
    ap.add_argument('--ids', nargs='+', required=True)
    ap.add_argument('--out', type=Path, required=True)
    ap.add_argument('--resume', action='store_true')
    args = ap.parse_args()
    import psutil
    source = ROOT / 'dataset/generated/asr/ground_truth.json'
    audio = ROOT / 'dataset/generated/audio_zerotts/cloned'
    refs = {d['id']: d for d in json.loads(source.read_text(encoding='utf-8'))['dialogues']}
    if len(set(args.ids)) != len(args.ids) or any(i not in refs for i in args.ids):
        raise ValueError('ID trùng hoặc không có ground truth')
    files = {i: audio / (i + '.wav') for i in args.ids}
    config = {'model': args.model_name, 'model_path': str(Path(args.model_path).resolve()),
              'revision': args.revision, 'backend': 'faster-whisper', 'device': 'cpu',
              'compute_type': 'int8', 'language': 'vi', 'vad_filter': True,
              'word_timestamps': True, 'cpu_threads': args.cpu_threads, 'workers': 1,
              'decoder': 'mặc định faster-whisper theo phiên bản trong environment.json'}
    overrides = {}
    if args.beam_size is not None:
        if args.beam_size < 1:
            ap.error('--beam-size phải >= 1')
        overrides['beam_size'] = args.beam_size
    if args.no_previous_text:
        overrides['condition_on_previous_text'] = False
    if args.no_vad:
        overrides['vad_filter'] = False
    if args.initial_prompt:
        overrides['initial_prompt'] = args.initial_prompt
    if overrides:
        config['overrides'] = overrides
    from faster_whisper import WhisperModel
    defaults = {name: repr(parameter.default) for name, parameter in
                inspect.signature(WhisperModel.transcribe).parameters.items()
                if parameter.default is not inspect.Parameter.empty}
    manifest = {'ids': args.ids, 'reference_sha256': digest(source),
                'model_bin_sha256': digest(Path(args.model_path) / 'model.bin'),
                'audio_sha256': {i: digest(p) if p.exists() else None for i, p in files.items()},
                'git_commit': subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=ROOT, text=True).strip()}
    out = args.out
    if args.resume:
        saved_manifest = json.loads((out / 'manifest.json').read_text(encoding='utf-8'))
        # Các run đầu được tạo trước khi bổ sung hash file model.
        if 'model_bin_sha256' not in saved_manifest:
            manifest.pop('model_bin_sha256')
        if json.loads((out / 'config.json').read_text(encoding='utf-8')) != config or saved_manifest != manifest:
            raise ValueError('Cấu hình hoặc dữ liệu thay đổi; không thể tiếp tục run')
        previous = json.loads((out / 'environment.json').read_text(encoding='utf-8'))
        if any(importlib.metadata.version(name) != version for name, version in previous['packages'].items()):
            raise ValueError('Phiên bản thư viện thay đổi; không thể tiếp tục run')
        records = json.loads((out / 'checkpoint.json').read_text(encoding='utf-8'))
    else:
        out.mkdir(parents=True, exist_ok=False)
        write(out / 'config.json', config); write(out / 'manifest.json', manifest)
        write(out / 'environment.json', {'python': sys.version, 'platform': platform.platform(),
              'cpu_count': os.cpu_count(), 'transcribe_defaults': defaults,
              'packages': {n: importlib.metadata.version(n) for n in ['faster-whisper','ctranslate2','onnxruntime','av','numpy','psutil']}})
        records = {}
        write(out / 'checkpoint.json', records)
    recognizer = LocalRecognizer(model=config['model_path'], cpu_threads=args.cpu_threads)
    if overrides:
        class ConfiguredBackend:
            def __init__(self, backend):
                self.backend = backend

            def transcribe(self, audio, **kwargs):
                return self.backend.transcribe(audio, **{**kwargs, **overrides})

        original_load = recognizer._load
        def load_configured():
            return ConfiguredBackend(original_load())
        recognizer._load = load_configured
    try:
        for identity in args.ids:
            if identity in records:
                continue
            start = time.perf_counter()
            try:
                with files[identity].open('rb') as stream:
                    result = recognizer.transcribe(stream)
                records[identity] = {'status':'ok','text':result.text, 'duration':result.duration_seconds,
                    'decode_seconds':result.decode_seconds, 'asr_seconds':result.asr_seconds,
                    'segments':[{'start':s.start,'end':s.end,'text':s.text} for s in result.segments]}
            except Exception as exc:
                records[identity] = {'status':'failed','text':'','error':type(exc).__name__, 'reason':str(exc)}
            records[identity]['total_seconds'] = time.perf_counter()-start
            records[identity]['rss_bytes'] = psutil.Process().memory_info().rss
            write(out / 'checkpoint.json', records)
            print(identity, records[identity]['status'], flush=True)
    finally:
        recognizer.close()
    hypotheses = {i:{'text':records[i]['text'],'entities':{}} for i in args.ids}
    raw = {i:records[i]['text'] for i in args.ids}
    normalized = {i:normalize_asr_text(raw[i]) for i in args.ids}
    per = {i:{'raw':score(refs[i]['full_text'], raw[i]),
              'basic':score(basic(refs[i]['full_text']), basic(raw[i])),
              'normalized':score(normalize_asr_text(refs[i]['full_text']),normalized[i]),
              'status':records[i]['status']} for i in args.ids}
    metrics = {'completed':sum(r['status']=='ok' for r in records.values()), 'total':len(args.ids),
               'entity_accuracy':'not_evaluated','diarization':'not_evaluated'}
    for kind in ('raw','basic','normalized'):
        s = {k:sum(per[i][kind][k] for i in args.ids) for k in ('word_errors','words','char_errors','chars')}
        metrics[kind] = {**s,'wer':s['word_errors']/s['words'] if s['words'] else None,
                         'cer':s['char_errors']/s['chars'] if s['chars'] else None}
    total_audio = sum(r.get('duration',0) for r in records.values())
    metrics['rtf_total'] = sum(r['total_seconds'] for r in records.values())/total_audio if total_audio else None
    metrics['rss_max_sampled_bytes'] = max(r['rss_bytes'] for r in records.values())
    for name, data in [('hypotheses',hypotheses),('raw_transcripts',raw),('normalized_transcripts',normalized),
                       ('per_audio_metrics',per),('metrics',metrics),('segments',{i:records[i].get('segments',[]) for i in args.ids}),
                       ('latency',{i:{k:v for k,v in records[i].items() if k.endswith('seconds')} for i in args.ids}),
                       ('errors',{i:records[i].get('reason') for i in args.ids if records[i]['status']!='ok'})]:
        write(out / (name+'.json'),data)
    (out/'report.md').write_text('# Kết quả baseline\n\n```json\n'+json.dumps(metrics,indent=2,ensure_ascii=False)+'\n```\n',encoding='utf-8')
    print(json.dumps(metrics,ensure_ascii=False),flush=True)


if __name__ == '__main__':
    main()
