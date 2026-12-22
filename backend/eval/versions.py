"""Do real RBI documents give the right version before, on and after each change?

Loads the demo circulars and the directions that replaced them, checks that the worker suggests
each real replacement, confirms them as a user would, and asks. The mock model answers, so this
tests which version is used, not how well answers are written.

    docker compose run --rm eval python -m eval.versions load    (about 3 minutes, once)
    docker compose run --rm eval python -m eval.versions
"""

import sys
from concurrent.futures import ProcessPoolExecutor
from datetime import date
from functools import partial
from multiprocessing import get_context
from pathlib import Path
from uuid import NAMESPACE_URL, uuid5

import torch
from sqlalchemy import delete, select

from app.answering import answer_question
from app.config import settings
from app.db import SessionLocal, set_tenant
from app.models import Document, LikelyReplacement
from app.search import search
from app.versions import check_can_replace
from eval.retrieval import load, wait_until_ready

TENANT = uuid5(NAMESPACE_URL, "docai-eval-versions")
FOLDER = Path("/demo/pdfs")

# Dates are from the documents themselves. RBI also amended the credit facilities directions on
# 1 April, 23 June, 1 July and 15 July 2026. Those texts are not loaded, hence uncertain_from.
# The 2022 card directions are only on RBI's site as amended on 7 March 2024.
DOCUMENTS = {
    "failed-transactions-2019": {"effective_date": date(2019, 10, 15)},
    "digital-lending-2022": {"effective_date": date(2022, 9, 2)},
    "card-directions-2022": {"effective_date": date(2024, 3, 7)},
    "card-amendment-2024": {"effective_date": date(2024, 3, 7)},
    "digital-lending-2025": {"effective_date": date(2025, 5, 8)},
    "cards-2025-11": {"effective_date": date(2025, 11, 28)},
    "credit-facilities-2025-11": {
        "effective_date": date(2025, 11, 28),
        "uncertain_from": date(2026, 4, 1),
    },
    "cards-2026-10": {"effective_date": date(2026, 10, 1)},
    "credit-facilities-2026-10": {"effective_date": date(2026, 10, 1)},
}

# Old, new, and why. See "The RBI versions" in the README for the full quotes.
REPLACED = [
    ("digital-lending-2022", "digital-lending-2025", "named in Annex III"),
    ("digital-lending-2025", "credit-facilities-2025-11", "repealed by subject, para 451"),
    ("card-directions-2022", "cards-2025-11", "repealed by subject, para 93"),
    ("card-amendment-2024", "cards-2025-11", "repealed by subject, para 93"),
    ("cards-2025-11", "cards-2026-10", "same directions, updated text"),
    ("credit-facilities-2025-11", "credit-facilities-2026-10", "same directions, updated text"),
]

COOLING = "What is the minimum cooling off period for a digital loan, in days?"
POLICY = "Who approves the policy for the issuance and conduct of credit cards?"
# Question, date, the only document that may be cited, words its quote must have, uncertain.
# Written from the source pages before the first run.
THREE_DAYS, ONE_DAY = "not be less than three days", "not being less than one day"
BOARD, COMMITTEE = "Board approved policy", "any Committee"
CASES = [
    (COOLING, date(2025, 5, 7), "digital-lending-2022", THREE_DAYS, False),
    (COOLING, date(2025, 5, 8), "digital-lending-2025", ONE_DAY, False),
    (COOLING, date(2025, 5, 9), "digital-lending-2025", ONE_DAY, False),
    (COOLING, date(2025, 11, 27), "digital-lending-2025", ONE_DAY, False),
    (COOLING, date(2025, 11, 28), "credit-facilities-2025-11", ONE_DAY, False),
    (COOLING, date(2025, 11, 29), "credit-facilities-2025-11", ONE_DAY, False),
    (COOLING, date(2026, 3, 31), "credit-facilities-2025-11", ONE_DAY, False),
    (COOLING, date(2026, 6, 15), "credit-facilities-2025-11", ONE_DAY, True),
    (COOLING, date(2026, 9, 30), "credit-facilities-2025-11", ONE_DAY, True),
    (COOLING, date(2026, 10, 1), "credit-facilities-2026-10", ONE_DAY, False),
    (COOLING, None, "credit-facilities-2026-10", ONE_DAY, False),
    (POLICY, date(2025, 11, 27), "card-directions-2022", BOARD, False),
    (POLICY, date(2025, 11, 28), "cards-2025-11", BOARD, False),
    (POLICY, date(2025, 11, 29), "cards-2025-11", BOARD, False),
    (POLICY, date(2026, 9, 30), "cards-2025-11", BOARD, False),
    (POLICY, date(2026, 10, 1), "cards-2026-10", COMMITTEE, False),
    (POLICY, date(2026, 10, 2), "cards-2026-10", COMMITTEE, False),
    (POLICY, None, "cards-2026-10", COMMITTEE, False),
]
CHANGES = [
    "What changed in the minimum cooling off period for a digital loan, in days?",
    "What changed in who approves the policy for the issuance and conduct of credit cards?",
]


def load_documents() -> None:
    paths = {path.stem: path for path in FOLDER.rglob("*.pdf")}
    missing = DOCUMENTS.keys() - paths.keys()
    if missing:
        sys.exit(f"Missing {sorted(missing)}. Run this first: python demo/fetch.py")
    load(TENANT, "versions", [paths[name] for name in DOCUMENTS], DOCUMENTS)
    wait_until_ready(TENANT)
    with SessionLocal.begin() as session:
        set_tenant(session, TENANT)
        named = {d.title: d for d in session.scalars(select(Document))}
        titles = {d.id: title for title, d in named.items()}
        guesses = {
            (titles[g.older_id], titles[g.document_id]): g.shared
            for g in session.scalars(select(LikelyReplacement))
        }
        print("Suggested by the worker:")
        for (older, newer), shared in sorted(guesses.items()):
            print(f"  {shared:4.0%}  {older} -> {newer}")
        print("\nReal replacements, confirmed here as a user would:")
        for older, newer, reason in REPLACED:
            check_can_replace(named[newer], named[older])
            named[older].replaced_by = named[newer].id
            found = "suggested" if (older, newer) in guesses else "NOT SUGGESTED"
            print(f"  {found:<14} {older} -> {newer} ({reason})")
        session.execute(delete(LikelyReplacement).where(LikelyReplacement.tenant_id == TENANT))
        extra = guesses.keys() - {(older, newer) for older, newer, _ in REPLACED}
        print(f"Suggested but not a direct replacement: {len(extra)}")


def check(case: tuple) -> tuple[tuple[bool, bool, bool], str, bool]:
    question, day, document, words, uncertain = case
    answer = answer_question(TENANT, question, day)
    cited = {citation.title for citation in answer.citations}
    with SessionLocal() as session:
        set_tenant(session, TENANT)
        found = search(session, TENANT, question, settings.answer_passages, as_of=day)
    marks = (
        cited == {document} and answer.uncertain == uncertain,
        any(r.title == document and words in " ".join(r.text.split()) for r in found),
        any(words in " ".join(citation.quote.split()) for citation in answer.citations),
    )
    return marks, ", ".join(cited) or answer.status, answer.uncertain


def main() -> None:
    if "load" in sys.argv:
        load_documents()
        return
    with ProcessPoolExecutor(
        4, get_context("spawn"), initializer=torch.set_num_threads, initargs=(3,)
    ) as pool:
        cases = list(pool.map(check, CASES))
        changes = list(pool.map(partial(answer_question, TENANT), CHANGES))
    print("version = cites only the version in force, and is marked uncertain when it should be")
    print("passages = the text given to the model holds the answer")
    print("sentence = the mock model quoted the sentence with the answer\n")
    print("version  passages  sentence")
    for (question, day, *_), (marks, cited, uncertain) in zip(CASES, cases, strict=True):
        cells = "  ".join(
            f"{'ok' if mark else 'FAIL':<{w}}" for mark, w in zip(marks, (7, 8, 8), strict=True)
        )
        flag = " (uncertain)" if uncertain else ""
        print(f"{cells}  {str(day or 'today'):<10}  {cited}{flag}  | {question}")
    totals = [sum(marks[i] for marks, *_ in cases) for i in range(3)]
    print(f"\nOf {len(CASES)}: version {totals[0]}, passages {totals[1]}, sentence {totals[2]}")
    for question, answer in zip(CHANGES, changes, strict=True):
        print(f"\n{question}\n{answer.answer}")
        for citation in answer.citations:
            print(f"  [{citation.number}] {citation.title}, page {citation.page}")
        print(f"  note: {answer.note}")


if __name__ == "__main__":
    main()
