"""Cross-question fact cache introduced by the 2026-06-24 pipeline overhaul.

Stores high-confidence facts that have been verified during one question and
makes them available to subsequent questions inside the same domain run. The
cache is intentionally simple: no persistence, no LLM calls. Anti-pollution
invariants are enforced inside :meth:`FactCache.write`.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable


_ALLOWED_STATUSES = frozenset({"true", "false"})
_ALLOWED_CONFIDENCES = frozenset({"high", "medium"})


@dataclass(frozen=True)
class FactEntry:
    qid: str
    doc_id: str
    fact_kind: str
    term: str
    page: int
    snippet: str
    status: str
    confidence: str


class FactCache:
    """In-memory store keyed by ``(doc_id, term)``.

    Multiple ``FactEntry`` values may share the same key (different qids /
    fact_kinds). Lookups return them in insertion order.
    """

    def __init__(self, domain: str):
        self.domain = domain
        # key=(doc_id, term) -> list[FactEntry]
        self._store: dict[tuple[str, str], list[FactEntry]] = {}

    def write(
        self,
        *,
        qid: str,
        doc_id: str,
        fact_kind: str,
        term: str,
        page: int,
        snippet: str,
        status: str,
        confidence: str,
    ) -> bool:
        """Insert one fact. Returns True if the entry passed all invariants."""

        status_norm = (status or "").lower()
        confidence_norm = (confidence or "").lower()
        if status_norm not in _ALLOWED_STATUSES:
            return False
        if confidence_norm not in _ALLOWED_CONFIDENCES:
            return False
        if not doc_id or not term or page <= 0:
            return False
        entry = FactEntry(
            qid=qid,
            doc_id=str(doc_id),
            fact_kind=str(fact_kind or ""),
            term=str(term),
            page=int(page),
            snippet=str(snippet or ""),
            status=status_norm,
            confidence=confidence_norm,
        )
        bucket = self._store.setdefault((entry.doc_id, entry.term), [])
        # Dedup: skip if an existing entry has the same (qid, page) — avoids
        # accumulating duplicates when answer_question writes the same fact
        # across multiple support_refs or retries.
        for existing in bucket:
            if existing.qid == entry.qid and existing.page == entry.page:
                return False
        bucket.append(entry)
        return True

    def lookup(self, doc_id: str, term: str) -> list[FactEntry]:
        return list(self._store.get((str(doc_id), str(term)), []))

    def reset(self) -> None:
        self._store.clear()

    def render_for_prompt(
        self,
        doc_ids: Iterable[str],
        terms: Iterable[str],
        *,
        max_entries: int = 5,
        max_chars_per_entry: int = 200,
    ) -> str:
        """Render up to ``max_entries`` facts (matching doc_ids ∩ terms) as prompt text."""

        doc_filter = {str(d) for d in doc_ids}
        term_filter = [str(t) for t in terms if str(t)]
        seen_keys: set[tuple[str, str, int]] = set()
        lines: list[str] = []
        for term in term_filter:
            for doc_id in doc_filter:
                for entry in self._store.get((doc_id, term), []):
                    key = (entry.doc_id, entry.term, entry.page)
                    if key in seen_keys:
                        continue
                    seen_keys.add(key)
                    snippet = entry.snippet.replace("\n", " ").strip()
                    if len(snippet) > max_chars_per_entry:
                        snippet = snippet[:max_chars_per_entry]
                    lines.append(
                        f"[已核事实] doc={entry.doc_id} p.{entry.page} {entry.term}: {snippet}"
                    )
                    if len(lines) >= max_entries:
                        return "\n".join(lines)
        return "\n".join(lines)
