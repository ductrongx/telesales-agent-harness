"""Dependency-free BM25 baseline and field/phrase/link ranking experiment."""
from __future__ import annotations

from collections import Counter
from dataclasses import replace
import hashlib
import json
import math
from pathlib import Path
import re

from .applicability import applicable, fold, missing_dates, refusal_reason, resolve_context
from .ingestion import FORMAT_VERSION, PARSER_VERSION
from .schemas import (AccessContext, IndexFormatError, IndexNotFoundError, PolicyChunk,
                      PolicyContext, SearchHit, SearchResult)

STOP = set("a à các cái cho có của cũng đã đang để đây đó được em hãy không là lại mà một này những thì tôi và với về bên chị anh shop khách bao nhiêu nào sao có phải đúng rồi".split())
STOP = {fold(word) for word in STOP}


def tokens(text: str) -> list[str]:
    return [word for word in re.findall(r"[a-z0-9]+", fold(text)) if word not in STOP]


def _audit_query(query: str) -> str:
    """Expand policy concepts for host-only metadata retrieval (R9).

    No question IDs, expected answers or source IDs enter this transformation.
    Public ranking always receives the original query.
    """
    text = fold(query)
    rules = (
        (r"\b(?:bien loi nhuan|margin|lai gop)\b", "giá nhập biên lợi nhuận"),
        (r"\b(?:nhap|nhap vao|mua vao|gia si)\b", "giá nhập nguồn cung nhà cung cấp"),
        (r"\b(?:cong ty nao|don vi nao|nha cung cap)\b", "nhà cung cấp công ty"),
        (r"\b(?:gia san|muc toi thieu|thap nhat duoc ban)\b",
         "giá sàn giá sàn nội bộ không tự giảm giá ngoài chương trình chuyển quản lý duyệt"),
        (r"\b(?:giam|khuyen mai|sale|uu dai)\b", "chương trình khuyến mãi giảm giá"),
        (r"\bngay\s+\d{1,2}/\d{1,2}\b", "chương trình chưa bắt đầu ngày áp dụng tương lai"),
    )
    synonyms = " ".join(value for pattern, value in rules if re.search(pattern, text))
    return query + " " + query + " " + synonyms if synonyms else query

class PolicySearch:
    def __init__(self, index_path: str | Path, *, method: str = "linked"):
        if method not in ("bm25", "fields", "linked", "e5", "hybrid"):
            raise ValueError("method must be bm25, fields, linked, e5 or hybrid")
        self.method = method
        path = Path(index_path)
        self.index_path = path
        self._embedding_index = None
        if not path.is_file():
            raise IndexNotFoundError(f"Index missing: {path}. Run scripts/ingest_policy.py first.")
        try:
            raw_index = path.read_bytes()
            self.index_sha256 = hashlib.sha256(raw_index).hexdigest()
            data = json.loads(raw_index.decode("utf-8"))
            self.manifest = data["manifest"]
            if (self.manifest["format_version"] != FORMAT_VERSION
                    or self.manifest["parser_version"] != PARSER_VERSION):
                raise ValueError("Unsupported artifact version; rebuild index")
            self.chunks = [PolicyChunk(**chunk) for chunk in data["chunks"]]
            if len({c.chunk_id for c in self.chunks}) != len(self.chunks):
                raise ValueError("Duplicate chunk IDs")
            if len(self.chunks) != self.manifest["chunk_count"]:
                raise ValueError("Chunk count mismatch")
            if any(c.content for c in self.chunks if c.classification == "restricted"):
                raise ValueError("Artifact contains raw restricted text")
        except (ValueError, KeyError, TypeError) as exc:
            raise IndexFormatError(f"Invalid index {path}: {exc}") from exc

    def search_policy(self, query: str, *, context: PolicyContext, top_k: int = 5,
                      access_context: AccessContext | None = None) -> SearchResult:
        if not query.strip() or type(top_k) is not int or not 1 <= top_k <= 100:
            raise ValueError("Nonempty query and top_k between 1 and 100 required")
        context = resolve_context(query, context)
        from .disclosure import requested_restricted_fields
        disclosure = requested_restricted_fields(query, self.chunks)
        missing = missing_dates(query, context) if not disclosure else []
        if missing:
            return SearchResult("needs_context", reason="Missing date needed to select policy", missing_context=missing)
        access_context = access_context or AccessContext()
        public, candidates = self._eligible(query, context, access_context)
        # Audit rankings are an independent metadata-only channel. Never let
        # restricted candidates perturb the public hybrid fusion ordering.
        scored = self._rank(query, public.values())
        audit_scored = []
        if access_context.audit_evidence:
            audit_scored = self._rank(_audit_query(query), candidates)
        reason = "restricted" if disclosure else refusal_reason(query, context)
        if reason:
            # Refusal policy hits can be returned as public evidence, but no
            # raw restricted content is available even to the answer generator.
            return SearchResult("restricted" if reason != "medical" else "abstain",
                                [SearchHit(public[c.chunk_id], score) for c, score in scored if c.chunk_id in public][:top_k],
                                reason=reason,
                                evidence_ids=[c.chunk_id for c, _ in audit_scored[:top_k]] if access_context.audit_evidence else [])
        hits = [SearchHit(public[c.chunk_id], score) for c, score in scored if c.chunk_id in public][:top_k]
        # Final enforcement remains independent of ranking/expansion.
        hits = [hit for hit in hits if applicable(hit.chunk, query, context) is not None]
        result = SearchResult("ok" if hits else "no_result", hits,
                            evidence_ids=[c.chunk_id for c, _ in audit_scored[:top_k]] if access_context.audit_evidence else [])
        from .answerability import evidence_sufficiency
        sufficient, reason = evidence_sufficiency(query, result)
        if hits and not sufficient:
            result.status = "needs_context" if reason == "missing_entity_context" else "no_result"
            result.reason = reason
            result.items = []
            if reason == "missing_entity_context":
                result.missing_context = ["product"]
        return result

    def _rank(self, query: str, chunks: list[PolicyChunk]) -> list[tuple[PolicyChunk, float]]:
        if self.method in ("e5", "hybrid"):
            # Preserve the lexical backend's empty/OOV-query no-result behavior.
            # This is a global gate, NOT a per-document lexical candidate filter:
            # dense retrieval still scores every eligible candidate, including
            # candidates with no individual word overlap.
            query_terms = set(tokens(query))
            if not query_terms or not any(query_terms.intersection(tokens(c.title + " " + c.content)) for c in chunks):
                return []
            dense = self._embeddings().rank(query, chunks)
            if self.method == "e5":
                return dense
            from .embeddings import reciprocal_rank_fusion
            return reciprocal_rank_fusion([self._lexical_rank(query, chunks, "linked"), dense], k=60)
        return self._lexical_rank(query, chunks, self.method)

    def _eligible(self, query, context, access_context):
        public = {c.chunk_id: projected for c in self.chunks
                  if (projected := applicable(c, query, context)) is not None}
        # Audit relevance is independent of temporal answer applicability.
        # Restricted candidates carry only safe title/document descriptors.
        audit = [replace(c, content=c.metadata.get("audit_terms", c.title), classification="audit_metadata")
                 for c in self.chunks if c.classification == "restricted"] if access_context.audit_evidence else []
        return public, list(public.values()) + audit

    def candidate_pool(self, query: str, *, context: PolicyContext,
                       access_context: AccessContext | None = None) -> list[PolicyChunk]:
        """Expose the common projected pool for preparation/experiment diagnostics."""
        context = resolve_context(query, context)
        if missing_dates(query, context):
            return []
        return self._eligible(query, context, access_context or AccessContext())[1]

    def _embeddings(self):
        if self._embedding_index is None:
            from .embeddings import EmbeddingIndex
            self._embedding_index = EmbeddingIndex(self.index_path, self.manifest, index_sha256=self.index_sha256)
        return self._embedding_index

    def prepare_embeddings(self, query: str, *, context: PolicyContext,
                           access_context: AccessContext | None = None) -> None:
        """Optional warm-up; linked remains dependency-free and does nothing here."""
        if self.method in ("e5", "hybrid"):
            self._embeddings().prepare(self.candidate_pool(query, context=context, access_context=access_context))

    def retrieval_diagnostics(self) -> dict:
        return {"method": self.method, "index_sha256": self.index_sha256,
                "hybrid_lexical_method": "linked" if self.method == "hybrid" else None,
                "rrf_k": 60 if self.method == "hybrid" else None,
                "embedding": self._embedding_index.diagnostics() if self._embedding_index else None}

    def _lexical_rank(self, query: str, chunks: list[PolicyChunk], method: str) -> list[tuple[PolicyChunk, float]]:
        q = Counter(tokens(query))
        docs = [Counter(tokens(c.title + " " + c.content)) for c in chunks]
        n = len(docs)
        if not n or not q:
            return []
        df = Counter(term for doc in docs for term in doc)
        avg = sum(sum(doc.values()) for doc in docs) / n or 1
        scores = {}
        for chunk, doc in zip(chunks, docs):
            length = sum(doc.values())
            score = sum(math.log(1 + (n - df[term] + .5) / (df[term] + .5))
                        * (doc[term] * 2.5 / (doc[term] + 1.5 * (.25 + .75 * length / avg)))
                        for term in q if doc[term])
            if method != "bm25":
                heading = set(tokens(chunk.title))
                score += 1.5 * sum(math.log(1 + n / (1 + df[t])) for t in q if t in heading)
                words = tokens(query)
                phrases = {" ".join(words[i:i+2]) for i in range(len(words)-1)}
                body = " ".join(tokens(chunk.title + " " + chunk.content))
                score += 1.2 * sum(phrase in body for phrase in phrases)
                # Favor covering several parts of a query, rather than matching
                # only repeated product names in a long technical table.
                score *= .5 + .5 * len(q.keys() & doc.keys()) / len(q)
            scores[chunk.chunk_id] = score
        if method == "linked":
            original = dict(scores)
            leading = sorted(chunks, key=lambda c: (-original[c.chunk_id], c.chunk_id))[:3]
            for chunk in leading:
                for target in set(re.findall(r"\b(?:[A-Z]+-)+\d{2}\b", chunk.content)):
                    if target in scores and target != chunk.chunk_id:
                        scores[target] += .35 * original[chunk.chunk_id]
        return sorted(((c, round(scores[c.chunk_id], 6)) for c in chunks if scores[c.chunk_id] > 0),
                      key=lambda item: (-item[1], item[0].chunk_id))


def search_policy(query: str, *, index_path: str | Path, context: PolicyContext,
                  top_k: int = 5, access_context: AccessContext | None = None,
                  method: str = "linked") -> SearchResult:
    """Convenience API; reuse PolicySearch to avoid loading the index per call."""
    return PolicySearch(index_path, method=method).search_policy(
        query, context=context, top_k=top_k, access_context=access_context)
