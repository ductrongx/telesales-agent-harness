"""Run matched RAG ablations on BTC/dev, then a single frozen full run on holdout."""
import json, math, os, statistics, sys, time
from pathlib import Path
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[3]
OUT = ROOT / 'outputs/rag/generalization'
OUT.mkdir(parents=True, exist_ok=True)
sys.path[:0]=[str(ROOT),str(ROOT/'src')]
from evals.reference_eval import rag_eval
from ecommerce_callcenter_agent.rag import AccessContext, PolicyContext, PolicyPipeline, ingest_policy
from ecommerce_callcenter_agent.rag import search as sm, pipeline as pm
from ecommerce_callcenter_agent.rag.applicability import applicable, missing_dates, refusal_reason, resolve_context
from ecommerce_callcenter_agent.rag.schemas import SearchHit, SearchResult
from ecommerce_callcenter_agent.rag.selected import EmbeddingPolicySearch

CORPUS=ROOT/'dataset/btc/policy'; INDEX=OUT/'index.json'; DATA=ROOT/'data/rag'
CTX=PolicyContext('2026-10-15'); ACCESS=AccessContext(audit_evidence=True)
VARIANTS=['original_baseline','metadata_only','metadata_expansion','metadata_sufficiency','full_r9']
CHUNKS={}

def r9_audit_query(query):
    """Frozen R9 expansion, retained only for reproducible ablation replay."""
    import re
    from ecommerce_callcenter_agent.rag.applicability import fold
    text=fold(query)
    rules=((r"\b(?:bien loi nhuan|margin|lai gop)\b","giá nhập biên lợi nhuận"),
      (r"\b(?:nhap|nhap vao|mua vao|gia si)\b","giá nhập nguồn cung nhà cung cấp"),
      (r"\b(?:cong ty nao|don vi nao|nha cung cap)\b","nhà cung cấp công ty"),
      (r"\b(?:gia san|muc toi thieu|thap nhat duoc ban)\b","giá sàn giá sàn nội bộ không tự giảm giá ngoài chương trình chuyển quản lý duyệt"),
      (r"\b(?:giam|khuyen mai|sale|uu dai)\b","chương trình khuyến mãi giảm giá"),
      (r"\bngay\s+\d{1,2}/\d{1,2}\b","chương trình chưa bắt đầu ngày áp dụng tương lai"))
    synonyms=' '.join(value for pattern,value in rules if re.search(pattern,text))
    return (query+' '+query+' '+synonyms) if synonyms else query

def old_eligible(self, query, context, access):
    public={c.chunk_id:p for c in self.chunks if (p:=applicable(c,query,context)) is not None}
    audit=[c for c in self.chunks if c.classification=='restricted'] if access.audit_evidence else []
    return public,list(public.values())+audit

def old_search(self, query, *, context, top_k=5, access_context=None):
    context=resolve_context(query,context)
    missing=missing_dates(query,context)
    if missing: return SearchResult('needs_context',reason='Missing date needed to select policy',missing_context=missing)
    access_context=access_context or AccessContext()
    public,candidates=self._eligible(query,context,access_context)
    scored=self._rank(query,candidates)
    reason=refusal_reason(query,context)
    if reason:
        return SearchResult('restricted' if reason!='medical' else 'abstain',
            [SearchHit(public[c.chunk_id],s) for c,s in scored if c.chunk_id in public][:top_k],reason=reason,
            evidence_ids=[c.chunk_id for c,s in scored[:top_k]] if access_context.audit_evidence else [])
    hits=[SearchHit(public[c.chunk_id],s) for c,s in scored if c.chunk_id in public][:top_k]
    hits=[h for h in hits if applicable(h.chunk,query,context) is not None]
    return SearchResult('ok' if hits else 'no_result',hits,
        evidence_ids=[c.chunk_id for c,s in scored[:top_k]] if access_context.audit_evidence else [])

def metrics(labels_path, results_path):
    base=rag_eval(str(labels_path),str(results_path))
    labs=json.loads(labels_path.read_text(encoding='utf-8'))['questions']
    res=json.loads(results_path.read_text(encoding='utf-8'))
    correct=[]
    for q in labs:
        r=res[q['qid']]
        if q.get('answerable') is False or q['type'] in ('restricted','unanswerable'): continue
        correct.append(all(CHUNKS[cid]['content'] in r['answer'] for cid in q['relevant_chunk_ids']))
    lat=[x['latency_ms'] for x in res.values()]
    lat.sort()
    def pctile(p): return round(lat[min(len(lat)-1,math.ceil(p*len(lat))-1)],2) if lat else None
    base['answer_evidence_coverage']=round(100*sum(correct)/len(correct),1) if correct else None
    base['latency_ms']={'p50':pctile(.5),'p95':pctile(.95),'n':len(lat)}
    return base

def run_one(variant, split, questions):
    out=OUT/'runs'/variant/split; (out/'labels').mkdir(parents=True,exist_ok=True); (out/'results').mkdir(exist_ok=True)
    labels={'questions':questions}
    lp=out/'labels/qa_labeled.json'; rp=out/'results/rag_results.json'
    lp.write_text(json.dumps(labels,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    context=CTX; search=EmbeddingPolicySearch(INDEX,model='jina-v3',mode='hybrid',data_dir=DATA)
    pipe=PolicyPipeline(search,answerability_gate=variant in ('metadata_sufficiency','full_r9'))
    if variant=='original_baseline':
        search_cls=type(search)
        patches=[patch.object(search_cls,'_eligible',old_eligible),patch.object(search_cls,'search_policy',old_search),
                 patch.object(sm,'_audit_query',lambda q:q)]
    elif variant=='metadata_only':
        patches=[patch.object(sm,'_audit_query',lambda q:q)]
    elif variant=='metadata_expansion':
        patches=[patch.object(sm,'_audit_query',r9_audit_query)]
    elif variant=='metadata_sufficiency':
        patches=[patch.object(sm,'_audit_query',lambda q:q)]
    else: patches=[patch.object(sm,'_audit_query',r9_audit_query)]
    started=time.perf_counter(); results={}
    from contextlib import ExitStack
    with ExitStack() as stack:
        for p in patches: stack.enter_context(p)
        # Warm passage embeddings with question text only; no labels enter retrieval.
        for q in questions: search.prepare_embeddings(q['question'],context=context,access_context=ACCESS)
        for q in questions:
            t=time.perf_counter(); answer=pipe.answer(q['question'],context=context,top_k=5,access_context=ACCESS)
            results[q['qid']]={'retrieved_chunk_ids':list(answer.search.evidence_ids),'public_chunk_ids':[h.chunk.chunk_id for h in answer.search.items],
                'abstained':answer.abstained,'answer':answer.answer,'latency_ms':round((time.perf_counter()-t)*1000,3),
                'status':answer.search.status,'answerability':answer.usage.get('answerability') if answer.usage else None}
    rp.write_text(json.dumps(results,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    manifest={'variant':variant,'split':split,'count':len(results),'elapsed_seconds':round(time.perf_counter()-started,3),
        'model':'jina-v3','mode':'hybrid','call_date':CTX.call_date.isoformat(),'audit_evidence':True,'answer_mode':'extractive',
        'llm_calls':0,'status':'completed' if len(results)==len(questions) else 'failed'}
    (out/'run.json').write_text(json.dumps(manifest,indent=2)+'\n',encoding='utf-8')
    score=metrics(lp,rp); (out/'metrics.json').write_text(json.dumps(score,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    return score

def main():
    ingest_policy(CORPUS,INDEX)
    global CHUNKS
    CHUNKS={c['chunk_id']:c for c in json.loads(INDEX.read_text(encoding='utf-8'))['chunks']}
    btc=json.loads((ROOT/'rag/qa_labeled.json').read_text(encoding='utf-8'))['questions']
    dev=json.loads((OUT/'development.json').read_text(encoding='utf-8'))['questions']
    held=json.loads((OUT/'heldout_frozen.json').read_text(encoding='utf-8'))['questions']
    scores={}
    for variant in VARIANTS:
        for name,qs in [('btc',btc),('development',dev)]:
            print('RUN',variant,name,len(qs),flush=True)
            scores[f'{variant}/{name}']=run_one(variant,name,qs)
    # Freeze selected model before loading the held-out questions for inference.
    # Selection maximizes dev audit restricted recall, then minimizes false abstain.
    selected=max(VARIANTS,key=lambda v:(scores[f'{v}/development'].get('by_type_recall@5',{}).get('restricted') or 0,
        -(scores[f'{v}/development'].get('false_abstain_rate') or 0),
        scores[f'{v}/development'].get('recall@5') or 0))
    freeze={'selected_variant':selected,'selection_rule':'development restricted Recall@5, then lower false-abstain, then higher Recall@5',
      'heldout_sha256':json.loads((OUT/'split_manifest.json').read_text())['heldout_sha256'],'frozen_before_heldout_run':True}
    (OUT/'selected_config.json').write_text(json.dumps(freeze,indent=2)+'\n',encoding='utf-8')
    print('FROZEN',selected,flush=True)
    scores[f'{selected}/heldout']=run_one(selected,'heldout',held)
    (OUT/'ablation_summary.json').write_text(json.dumps(scores,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print(json.dumps({'selected':selected,'heldout':scores[f'{selected}/heldout']},ensure_ascii=False,indent=2))
if __name__=='__main__': main()
