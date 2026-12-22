"""Does the evidence check tell questions the documents answer from ones they do not?

A question is stopped when its best chunk scores below `min_relevance`. This tests only that
check, not the language model that reads the chunks afterwards. It uses the documents that
eval.retrieval loaded, so run that first, then:

    docker compose run --rm eval python -m eval.not_found
"""

import json
from concurrent.futures import ProcessPoolExecutor
from multiprocessing import get_context
from pathlib import Path

import torch

from app.config import settings
from app.db import SessionLocal, set_tenant
from app.search import search
from eval.retrieval import TENANTS


def best_score(item: dict) -> float:
    tenant_id = TENANTS[item["tenant"]]
    with SessionLocal() as session:
        set_tenant(session, tenant_id)
        return search(session, tenant_id, item["question"], 1, rerank=True)[0].score


def main() -> None:
    folder = Path(__file__).parent
    files = {
        "answerable": ("questions.json", "questions_hard.json"),
        "unanswerable": ("questions_unanswerable.json",),
    }
    groups = {
        group: [item for name in names for item in json.loads((folder / name).read_text())]
        for group, names in files.items()
    }
    with ProcessPoolExecutor(
        4, get_context("spawn"), initializer=torch.set_num_threads, initargs=(3,)
    ) as pool:
        scores = {group: list(pool.map(best_score, items)) for group, items in groups.items()}
    for group, items in groups.items():
        print(f"\n{group}, weakest first")
        for score, item in sorted(zip(scores[group], items, strict=True), key=lambda row: row[0]):
            print(f"{score:7.2f}  {item['question']}")
    print(f"\nStopped as not found, at a minimum score of {settings.min_relevance}:")
    for group, values in scores.items():
        print(f"{group:<13} {sum(v < settings.min_relevance for v in values)} of {len(values)}")


if __name__ == "__main__":
    main()
