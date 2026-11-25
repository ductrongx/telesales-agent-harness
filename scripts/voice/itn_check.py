"""Check voice/itn.py on text it was not written from: written customer turns are turned back into words, normalized,
and compared with the digits they started from. Run from the repo root:

    python scripts/voice/itn_check.py
"""
import glob, json, re, sys, collections
sys.path.insert(0, "src")
from ecommerce_callcenter_agent.evaluation.asr_normalize import normalize_asr_text, _integer_words
from ecommerce_callcenter_agent.voice.itn import Itn

files = [f for f in glob.glob("dataset/generated/test_set/**/*.json", recursive=True) if "__MACOSX" not in f]
turns = []
for f in files:
    try: d = json.load(open(f, encoding="utf-8"))
    except Exception: continue
    calls = d.get("calls") if isinstance(d, dict) else None
    if isinstance(calls, dict):
        for c in calls.values(): turns += c.get("customer_turns", [])
turns = list(dict.fromkeys(turns))
itn = Itn()

def speak_money(text):
    def money(m):
        value = int(re.sub(r"[.,]", "", m.group(1)))
        return _integer_words(value) + " đồng"
    return re.sub(r"(\d{1,3}(?:[.,]\d{3})+)\s*(?:đồng|đ|vnd|VND)", money, text)

def facts(text):
    text = re.sub(r"(?<=\d)\s*m2|m²", " mét vuông", text)
    out = [re.sub(r"[.,]", "", m) for m in re.findall(r"\d[\d.,]*\d|\d", text)]
    return [f for f in out]

hit = total = 0
fails = []
for t in [t for t in turns if re.search(r"\d", t)]:
    spoken = normalize_asr_text(speak_money(t))
    out = itn(spoken)
    got = set(facts(out)) | {g.lstrip("0") for g in facts(out)}
    for w in facts(t):
        total += 1
        if w in got or w.lstrip("0") in got: hit += 1
        else: fails.append((w, t[:100], out[:150]))
print(f"facts {total}, recovered {hit} ({100*hit/total:.1f}%)")
kinds = collections.Counter()
for w, t, out in fails:
    kinds[len(w)] += 1
print("misses by digit-length:", dict(kinds))
seen = set()
for w, t, out in fails:
    key = (w, t[:40])
    if key in seen: continue
    seen.add(key)
    print(f"MISS {w!r}\n    {t!r}\n    {out!r}")
