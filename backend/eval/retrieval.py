"""How often is the page with the answer among the top 5 chunks?

Loads the demo PDFs through the real worker into two tenants of its own, then asks
questions.json and questions_hard.json three ways. Run with: docker compose run --rm eval
"""

import json
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from multiprocessing import get_context
from pathlib import Path
from statistics import median
from uuid import NAMESPACE_URL, UUID, uuid5

import torch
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


def load(tenant_id: UUID, name: str, files: list[Path], details: dict | None = None) -> None:
    """Replace the tenant's documents, so the numbers always describe the current code.
    `details` can give a file's other fields, such as its dates, by file name."""
    with SessionLocal.begin() as session:
        set_tenant(session, tenant_id)
        if session.get(Tenant, tenant_id) is None:
            session.add(Tenant(id=tenant_id, name=f"Eval: {name}"))
            session.flush()
        session.execute(delete(Document).where(Document.tenant_id == tenant_id))
        for path in files:
            document = Document(
                id=uuid5(tenant_id, path.stem),
                tenant_id=tenant_id,
                title=path.stem,
                **(details or {}).get(path.stem, {}),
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


def ask(item: dict, stage: str) -> tuple[int | None, bool | None]:
    """Where the expected page first appears in the top 5 (from 1), and whether any of those
    chunks holds the answer's own words. Only the harder questions record those words."""
    tenant_id = TENANTS[item["tenant"]]
    with SessionLocal() as session:
        set_tenant(session, tenant_id)
        results = search(session, tenant_id, item["question"], TOP, **STAGES[stage])
    pages = [(result.title, result.page) for result in results]
    expected = (item["document"], item["page"])
    place = pages.index(expected) + 1 if expected in pages else None
    if "answer" not in item:
        return place, None
    answer = without_spaces(item["answer"])
    return place, any(
        page == expected and answer in without_spaces(result.text)
        for page, result in zip(pages, results, strict=True)
    )


def without_spaces(text: str) -> str:
    """PDF extraction moves line breaks and loses some spaces, which is not what we grade."""
    return "".join(text.split())


def ask_all(questions: list[dict]) -> dict[str, list]:
    """Several processes at once, because reranking is slow. Used for scores, never times."""
    with ProcessPoolExecutor(
        4, get_context("spawn"), initializer=torch.set_num_threads, initargs=(3,)
    ) as pool:
        waiting = {s: [pool.submit(ask, item, s) for item in questions] for s in STAGES}
        return {stage: [job.result() for job in jobs] for stage, jobs in waiting.items()}


def time_all(questions: list[dict]) -> dict[str, float]:
    """Median seconds per question, one at a time on an otherwise idle machine."""
    embed_question("warm up")
    relevance("warm up", ["warm up"])
    times = {}
    for stage in STAGES:
        taken = []
        for item in questions:
            started = time.perf_counter()
            ask(item, stage)
            taken.append(time.perf_counter() - started)
        times[stage] = median(taken)
    return times


def main() -> None:
    folder = Path(__file__).parent
    original = json.loads((folder / "questions.json").read_text())
    harder = json.loads((folder / "questions_hard.json").read_text())
    questions = original + harder
    if len(FILES["rbi"]) != 6 or len(FILES["requests"]) != 1:
        sys.exit("Demo files are missing. Run this first: python demo/fetch.py")
    for name, files in FILES.items():
        load(TENANTS[name], name, files)
    for name in FILES:
        wait_until_ready(TENANTS[name])
        describe(TENANTS[name], name)
    answers = ask_all(questions)
    times = time_all(questions[::4])

    print("\nPosition of the answer's page in the top 5. - means it is not there.")
    print("* means the page is there, but not the part of it that holds the answer.")
    print("  ".join(f"{stage:>18}" for stage in STAGES))
    for row, item in zip(zip(*answers.values(), strict=True), questions, strict=True):
        cells = [f"{place or '-'}{'*' if place and found is False else ''}" for place, found in row]
        print("  ".join(f"{cell:>18}" for cell in cells), "", item["question"])

    split = len(original)
    for title, part in {
        f"Original {split}": slice(0, split),
        f"Harder {len(harder)}": slice(split, None),
        f"All {len(questions)}": slice(None),
    }.items():
        print(f"\n{title:<18}  {'top 5':>6}  {'first':>6}  {'answer in top 5':>15}  time")
        for stage, rows in answers.items():
            places = [place for place, _ in rows[part]]
            found = [found for _, found in rows[part] if found is not None]
            print(
                f"{stage:<18}  {sum(p is not None for p in places):>6}  {places.count(1):>6}"
                f"  {f'{sum(found)}/{len(found)}' if found else 'not graded':>15}"
                f"  {times[stage] * 1000:.0f} ms"
            )


if __name__ == "__main__":
    main()
