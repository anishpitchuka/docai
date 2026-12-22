"""Find the chunks that best answer a question, within one tenant and as of one date."""

from dataclasses import dataclass, replace
from datetime import date
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.config import settings
from app.ranking import embed_question, relevance
from app.versions import today

# Both searches and both joins filter by tenant. The filter sits inside each search, before
# its LIMIT, so another tenant's chunks cannot even take up places in the candidate list.
#
# in_force does the same for versions: a document counts from its effective date until its
# replacement's. One with no effective date has always counted. "What changed" needs a chosen
# version instead, in force or not, so it passes the document's id.
#
# by_words matches any word of the question, not all of them: people ask in sentences, and
# few chunks contain every word. plainto_tsquery joins words with &, so that becomes |.
#
# The two scores are on different scales and cannot be added. Reciprocal rank fusion adds
# 1 / (60 + position) from each list instead, so a chunk that both searches like wins.
SEARCH = text("""
    WITH in_force AS (
        SELECT d.id
        FROM documents d
        LEFT JOIN documents newer ON newer.id = d.replaced_by AND newer.tenant_id = :tenant_id
        WHERE d.tenant_id = :tenant_id
          AND CASE WHEN CAST(:document_id AS uuid) IS NOT NULL THEN d.id = :document_id
              ELSE (d.effective_date IS NULL OR d.effective_date <= :as_of)
                   AND (newer.id IS NULL OR newer.effective_date > :as_of) END
    ),
    by_meaning AS (
        SELECT id, row_number() OVER (ORDER BY embedding <=> CAST(:embedding AS vector), id) AS place
        FROM chunks
        WHERE tenant_id = :tenant_id AND document_id IN (SELECT id FROM in_force)
        ORDER BY place
        LIMIT :candidates
    ),
    question AS (
        SELECT replace(plainto_tsquery('english', :question)::text, ' & ', ' | ')::tsquery AS words
    ),
    by_words AS (
        SELECT c.id, row_number() OVER (ORDER BY ts_rank(c.words, q.words) DESC, c.id) AS place
        FROM chunks c, question q
        WHERE c.tenant_id = :tenant_id AND c.words @@ q.words AND :use_words
          AND c.document_id IN (SELECT id FROM in_force)
        ORDER BY place
        LIMIT :candidates
    )
    SELECT c.id, c.document_id, d.title, c.page, c.text, d.effective_date,
           d.uncertain_from,
           coalesce(1.0 / (60 + m.place), 0) + coalesce(1.0 / (60 + w.place), 0) AS score
    FROM by_meaning m
    FULL JOIN by_words w ON w.id = m.id
    JOIN chunks c ON c.id = coalesce(m.id, w.id) AND c.tenant_id = :tenant_id
    JOIN documents d ON d.id = c.document_id AND d.tenant_id = :tenant_id
    ORDER BY score DESC, m.place
    LIMIT :limit
""")


@dataclass(frozen=True)
class Result:
    chunk_id: UUID
    document_id: UUID
    title: str
    page: int
    text: str
    effective_date: date | None
    uncertain_from: date | None
    score: float


def search(
    session: Session,
    tenant_id: UUID,
    question: str,
    limit: int = 5,
    *,
    as_of: date | None = None,
    document_id: UUID | None = None,
    candidates: int | None = None,
    use_words: bool = True,
    rerank: bool | None = None,
) -> list[Result]:
    """Best results first, from the documents in force on `as_of`, which is today by default.
    Give a `document_id` to search only that document, whatever its dates.

    Reranks if the setting says so. The last two switches exist so the eval can compare the
    stages."""
    if rerank is None:
        rerank = settings.rerank
    rows = session.execute(
        SEARCH,
        {
            "tenant_id": tenant_id,
            "as_of": as_of or today(),
            "document_id": document_id,
            "question": question,
            "embedding": str(embed_question(question)),
            "use_words": use_words,
            "candidates": settings.search_candidates,
            "limit": (candidates or settings.rerank_candidates) if rerank else limit,
        },
    )
    results = [Result(*row[:7], score=float(row.score)) for row in rows]
    if rerank and results:
        scores = relevance(question, [result.text for result in results])
        results = [replace(r, score=s) for r, s in zip(results, scores, strict=True)]
        results.sort(key=lambda result: result.score, reverse=True)
    return results[:limit]
