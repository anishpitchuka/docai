"""Are the answers right, are the citations right, and does it say "not found" when it should?

Asks 100 questions through the real flow, with the mock or with Nova:

    52  each with one expected page, and facts that a right answer must contain
    20  about a date, where only one version of a document is right (from eval.versions)
    28  that the documents do not answer; 8 of these are close to something they do cover

The facts were written from the source pages, and committed, before Nova saw any question. They
are matched as patterns, with no second model as the judge. A pattern can miss a right answer in
other words or pass a wrong one, so every answer is saved in eval/results to be read by a person.

Needs the documents that eval.retrieval and "eval.versions load" put in the database.

    docker compose run --rm eval python -m eval.answers mock
    python -m eval.answers nova       (costs money: see "Using Nova" in the README)
    python -m eval.answers nova retry   (asks again only what ended in an error)
    python -m eval.answers nova regrade (grades the saved answers again, asking nothing)
"""

import json
import re
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from multiprocessing import get_context
from pathlib import Path
from statistics import median, quantiles

import torch
from botocore.exceptions import ClientError

from app import llm
from app.answering import answer_question
from app.config import settings
from eval import versions
from eval.retrieval import TENANTS

FOLDER = Path(__file__).parent
TENANT_IDS = {**TENANTS, "versions": versions.TENANT}
# Dollars per million tokens, from AWS's price list for us-east-1 on 22 December 2026.
PRICE_IN, PRICE_OUT = 0.33, 2.75
# With "day", or the "(1)" of a numbered paragraph would count as the answer.
THREE, ONE = r"\b(three|3)\W+day", r"\b(one|1)\W+day"
FACTS = {
    versions.THREE_DAYS: ([THREE], None),
    versions.ONE_DAY: ([ONE], THREE),
    versions.BOARD: (["board"], "committee"),
    versions.COMMITTEE: (["committee"], None),
}
# What the model said before any checks, and what each call used. One question at a time.
raw: list[llm.Claim] = []
used: list[dict] = []


def questions() -> list[dict]:
    items = []
    for name in ("questions", "questions_hard", "questions_more"):
        items += [{"group": "facts", **q} for q in read(name)]
    for question, day, document, words, uncertain in versions.CASES:
        facts, wrong = FACTS[words]
        items.append(
            dict(group="versions", tenant="versions", question=question, as_of=day, facts=facts)
            | dict(document=document, wrong=wrong, uncertain=uncertain)
        )
    lending, cards = "digital-lending|credit-facilities", "cards|card-directions"
    for question, facts, document in zip(
        versions.CHANGES, ([THREE, ONE], ["board", "committee"]), (lending, cards), strict=True
    ):
        items.append(
            dict(group="versions", tenant="versions", question=question, facts=facts)
            | dict(document=document)
        )
    for name in ("questions_unanswerable", "questions_unanswerable_hard"):
        items += [{"group": "unanswerable", "file": name, **q} for q in read(name)]
    return items


def read(name: str) -> list[dict]:
    return json.loads((FOLDER / f"{name}.json").read_text(encoding="utf-8"))


def watch(name: str) -> None:
    """In each worker: use this model, and keep a copy of what goes through it."""
    torch.set_num_threads(3)
    settings.llm = name
    if name == "nova":
        from app.nova import NovaModel as Base
    else:
        Base = llm.MockModel

    class Watched(Base):
        def answer(self, question, passages):
            claims = super().answer(question, passages)
            raw.extend(claims)
            return claims

        def compare(self, question, versions):
            claims = super().compare(question, versions)
            raw.extend(claims)
            return claims

        def converse(self, **request):
            """New AWS accounts may only make a few calls a minute, so wait when told to."""
            for _ in range(20):
                try:
                    reply = super().converse(**request)
                except ClientError as error:
                    if error.response["Error"]["Code"] != "ThrottlingException":
                        raise
                    time.sleep(10)
                else:
                    # Bedrock's own time, without our waiting.
                    used.append({**reply["usage"], "ms": reply["metrics"]["latencyMs"]})
                    return reply
            raise llm.ModelFailed("still throttled after 20 tries")

    llm.MODELS[name] = Watched


def ask(item: dict) -> dict:
    raw.clear()
    used.clear()
    row = {**item, "as_of": str(item["as_of"]) if item.get("as_of") else None}
    try:
        answer = answer_question(TENANT_IDS[item["tenant"]], item["question"], item.get("as_of"))
    except llm.ModelFailed as error:
        row |= {"status": "error", "answer": str(error), "citations": [], "intent": None}
    else:
        row |= {
            "status": answer.status,
            "intent": answer.intent,
            "answer": answer.answer,
            "citations": [
                {"title": c.title, "page": c.page, "quote": c.quote} for c in answer.citations
            ],
            "flagged_uncertain": answer.uncertain,
        }
    row["claims_made"] = [{"text": c.text, "source": c.source, "quote": c.quote} for c in raw]
    row["calls"] = list(used)
    return row | grade(row)


def grade(row: dict) -> dict:
    if row["group"] == "unanswerable":
        return {"correct": row["status"] in ("not_found", "out_of_scope")}
    # The [1] after each sentence is ours, not the model's, and could match a "1" in the facts.
    text = re.sub(r"\[\d+\]", "", row["answer"]).lower()
    correct = (
        row["status"] == "answered"
        and all(re.search(fact, text) for fact in row["facts"])
        and not (row.get("wrong") and re.search(row["wrong"], text))
    )
    cited = [
        bool(re.match(rf"({row['document']})", c["title"])) and row.get("page") in (None, c["page"])
        for c in row["citations"]
    ]
    return {"correct": correct, "cited_right": cited}


def report(rows: list[dict]) -> None:
    for row in rows:
        mark = "ok" if row["correct"] else "MISS"
        pages = ", ".join(f"{c['title']} p{c['page']}" for c in row["citations"])
        print(f"{mark:<5}{row['question']}\n     {row['answer']}\n     {pages}")
    print()
    for group, title in (
        ("facts", "Right answer, one expected page"),
        ("versions", "Right answer, right version"),
        ("unanswerable", 'Said "not found" when it should'),
    ):
        part = [row for row in rows if row["group"] == group]
        print(f"{title:<42}{sum(row['correct'] for row in part)} of {len(part)}")
    hard = [r for r in rows if r.get("file") == "questions_unanswerable_hard"]
    passed = sum(row["correct"] for row in hard)
    print(f"{'  of which close to a covered subject':<42}{passed} of {len(hard)}")
    can = [row for row in rows if row["group"] != "unanswerable"]
    refused = sum(row["status"] in ("not_found", "out_of_scope") for row in can)
    wrong = sum(row["status"] == "answered" and not row["correct"] for row in can)
    cited = [right for row in can for right in row["cited_right"]]
    print(f"{'Answerable, but said not found':<42}{refused} of {len(can)}")
    print(f"{'Answerable, but answered wrongly':<42}{wrong} of {len(can)}")
    print(f"{'Citations of the expected page or version':<42}{sum(cited)} of {len(cited)}")
    made = sum(len(row["claims_made"]) for row in rows)
    kept = sum(len(row["citations"]) for row in rows)
    print(f"{'Quotes found word for word in the passage':<42}{kept} of {made}")
    print(f"{'Errors':<42}{sum(row['status'] == 'error' for row in rows)}")
    calls = [call for row in rows for call in row["calls"]]
    if calls:
        tokens_in, tokens_out = (sum(c[k] for c in calls) for k in ("inputTokens", "outputTokens"))
        cost = (tokens_in * PRICE_IN + tokens_out * PRICE_OUT) / 1e6
        print(f"{len(calls)} calls, {tokens_in} tokens in, {tokens_out} out, ${cost:.4f}")
        times = [call["ms"] / 1000 for call in calls if "ms" in call]
        if len(times) > 1:
            p95 = quantiles(times, n=20)[-1]
            print(f"Time per call: median {median(times):.1f} s, p95 {p95:.1f} s, of {len(times)}")


def main() -> None:
    name, *options = sys.argv[1:]
    items, saved = questions(), FOLDER / "results" / f"{name}.json"
    rows: list[dict] = []
    if options == ["regrade"]:
        rows = json.loads(saved.read_text(encoding="utf-8"))
        # Only the marking rules. An item's own "answer" is the source's words, not the model's.
        for row, item in zip(rows, items, strict=True):
            row |= {key: item[key] for key in ("facts", "wrong") if key in item}
        rows = [row | grade(row) for row in rows]
        saved.write_text(json.dumps(rows, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
        report(rows)
        return
    if options == ["retry"]:
        rows = json.loads(saved.read_text(encoding="utf-8"))
        assert [row["question"] for row in rows] == [item["question"] for item in items]
    elif options:  # a cheap trial: every nth question
        items = items[:: int(options[0])]
    waiting = [n for n in range(len(items)) if not rows or rows[n]["status"] == "error"]
    rows = rows or [{} for _ in items]
    # Two at a time for Nova, because of the limit on calls a minute.
    with ProcessPoolExecutor(
        2 if name == "nova" else 4, get_context("spawn"), initializer=watch, initargs=(name,)
    ) as pool:
        for n, row in zip(waiting, pool.map(ask, [items[n] for n in waiting]), strict=True):
            rows[n] = row
    if options in ([], ["retry"]):
        text = json.dumps(rows, indent=1, ensure_ascii=False)
        saved.write_text(text + "\n", encoding="utf-8")
    report(rows)


if __name__ == "__main__":
    main()
