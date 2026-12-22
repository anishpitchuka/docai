"""How often is the page with the answer among the top 5 chunks?

Loads the demo PDFs through the real worker into two tenants of its own, then asks
eval/questions.json three ways. Run with: docker compose run --rm eval
"""

import json
import sys
import time
from pathlib import Path
from uuid import NAMESPACE_URL, UUID, uuid5

from sqlalchemy import delete, func, select

from app import storage
from app.db import SessionLocal, set_tenant
from app.models import Chunk, Document, Tenant
from app.ranking import embed_question, embedder, relevance
from app.search import search

TOP = 5
STAGES = {
    "vector only": {"use_words": False, "rerank": False},
    "hybrid": {"use_words": True, "rerank": False},
    "hybrid + reranking": {"use_words": True, "rerank": True},
}
FILES = {
    "rbi": sorted(Path("/demo/pdfs").glob("*.pdf")),
    "requests": sorted(Path("/demo").glob("requests-*.pdf")),
}
# Fixed ids, so each run replaces the last one's documents.
TENANTS = {name: uuid5(NAMESPACE_URL, f"docai-eval-{name}") for name in FILES}


def load(tenant_id: UUID, name: str, files: list[Path]) -> None:
    """Replace the tenant's documents, so the numbers always describe the current code."""
    with SessionLocal.begin() as session:
        set_tenant(session, tenant_id)
        if session.get(Tenant, tenant_id) is None:
            session.add(Tenant(id=tenant_id, name=f"Eval: {name}"))
            session.flush()
        session.execute(delete(Document).where(Document.tenant_id == tenant_id))
        for path in files:
            document = Document(
                id=uuid5(tenant_id, path.stem), tenant_id=tenant_id, title=path.stem
            )
            with path.open("rb") as source:
                storage.save(tenant_id, document.id, source)
            session.add(document)


def wait_until_ready(tenant_id: UUID) -> None:
    """The worker container does the processing, exactly as it does for an upload."""
    while True:
        with SessionLocal() as session:
            set_tenant(session, tenant_id)
            states = session.execute(
                select(Document.title, Document.status, Document.error).where(
                    Document.tenant_id == tenant_id
                )
            ).all()
        failed = [state for state in states if state.status == "failed"]
        if failed:
            sys.exit(f"could not process {failed}")
        if all(state.status == "ready" for state in states):
            return
        time.sleep(1)


def describe(tenant_id: UUID, name: str) -> None:
    with SessionLocal() as session:
        set_tenant(session, tenant_id)
        texts = session.scalars(select(Chunk.text).where(Chunk.tenant_id == tenant_id)).all()
        pages = session.scalar(
            select(func.sum(Document.page_count)).where(Document.tenant_id == tenant_id)
        )
    model = embedder()
    lengths = [len(ids) for ids in model.tokenizer(texts, verbose=False)["input_ids"]]
    cut = sum(length > model.max_seq_length for length in lengths)
    print(f"{name}: {pages} pages, {len(texts)} chunks, {cut} longer than the embedder reads")


def place_of_answer(item: dict, options: dict) -> int | None:
    """The position (from 1) of the first chunk from the expected page, if in the top 5."""
    tenant_id = TENANTS[item["tenant"]]
    with SessionLocal() as session:
        set_tenant(session, tenant_id)
        results = search(session, tenant_id, item["question"], TOP, **options)
    pages = [(result.title, result.page) for result in results]
    expected = (item["document"], item["page"])
    return pages.index(expected) + 1 if expected in pages else None


def main() -> None:
    questions = json.loads(Path(__file__).with_name("questions.json").read_text())
    if len(FILES["rbi"]) != 6 or len(FILES["requests"]) != 1:
        sys.exit("Demo files are missing. Run this first: python demo/fetch.py")
    for name, files in FILES.items():
        load(TENANTS[name], name, files)
    for name in FILES:
        wait_until_ready(TENANTS[name])
        describe(TENANTS[name], name)
    # Load both models now, so they do not count towards the first question's time.
    embed_question("warm up")
    relevance("warm up", ["warm up"])

    places, seconds = {}, {}
    for stage, options in STAGES.items():
        started = time.perf_counter()
        places[stage] = [place_of_answer(item, options) for item in questions]
        seconds[stage] = (time.perf_counter() - started) / len(questions)

    print("\nPosition of the answer's page in the top 5 (- means it is not there)")
    print("  ".join(f"{stage:>18}" for stage in STAGES))
    for row, item in zip(zip(*places.values(), strict=True), questions, strict=True):
        print("  ".join(f"{place or '-':>18}" for place in row), "", item["question"])
    print()
    for stage, found in places.items():
        hits = [place for place in found if place]
        print(
            f"{stage:<18}  in top {TOP}: {len(hits)}/{len(found)} ({len(hits) / len(found):.0%})"
            f"   first: {hits.count(1)}/{len(found)}   {seconds[stage] * 1000:.0f} ms per question"
        )


if __name__ == "__main__":
    main()
