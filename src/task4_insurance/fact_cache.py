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

# Per-domain synonym map used to widen render_for_prompt matching.
# Keep entries narrow & domain-specific so research vocabulary does not
# leak into financial_contracts and cause hallucinations.
TERM_EQUIVALENCE: dict[str, dict[str, tuple[str, ...]]] = {
    "research": {
        "客户资金杠杆": ("除客户资金杠杆", "客户资金外杠杆"),
        "除客户资金杠杆": ("客户资金杠杆", "客户资金外杠杆"),
        "占比": ("贡献率", "份额"),
        "贡献率": ("占比", "份额"),
    },
    "financial_reports": {
        "现金分红": ("利润分配", "派发现金分红", "每10股派"),
        "利润分配": ("现金分红", "派发现金分红", "每10股派"),
        "每10股派": ("现金分红", "利润分配", "派发现金分红"),
        "净利润 50%": ("按净利润 50%", "净利润的 50%", "净利润 50% 即"),
    },
    # 其它 domain 暂留空；按错题报告中的"术语漂移"实例逐步补充。
    "financial_contracts": {},
    "regulatory": {},
    "insurance": {},
}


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

    def lookup_by_doc(self, doc_id: str) -> list[FactEntry]:
        """Return every entry stored under ``doc_id`` regardless of term."""

        target = str(doc_id)
        results: list[FactEntry] = []
        for (entry_doc, _term), bucket in self._store.items():
            if entry_doc == target:
                results.extend(bucket)
        return results

    def _expand_terms(self, term: str) -> list[str]:
        """Term + domain-scoped synonyms (per TERM_EQUIVALENCE)."""

        equiv = TERM_EQUIVALENCE.get(self.domain, {})
        expansions: list[str] = [term]
        for syn in equiv.get(term, ()):  # type: ignore[arg-type]
            if syn not in expansions:
                expansions.append(syn)
        return expansions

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
        for raw_term in term_filter:
            for candidate in self._expand_terms(raw_term):
                for doc_id in doc_filter:
                    for entry in self._store.get((doc_id, candidate), []):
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

    def render_by_doc(
        self,
        doc_ids: Iterable[str],
        *,
        max_entries: int = 5,
        max_chars_per_entry: int = 200,
    ) -> str:
        """Render facts grouped by doc_id, regardless of term/synonym matching."""

        doc_filter = {str(d) for d in doc_ids}
        seen_keys: set[tuple[str, str, int]] = set()
        lines: list[str] = []
        for doc_id in doc_filter:
            for entry in self.lookup_by_doc(doc_id):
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
