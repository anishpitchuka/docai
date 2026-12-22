"""Answer a question from the tenant's documents, in three steps:

    classify -> retrieve -> generate
        |           |
        +-----------+--> stop early if there is nothing to answer from

The model never gets the last word. It must quote the passage behind each sentence, and code
checks that the quote is really there. What fails the check is removed, and if nothing is
left, the answer is "not found".
"""

from dataclasses import dataclass
from datetime import date
from typing import Literal, TypedDict
from uuid import UUID

from langgraph.graph import END, START, StateGraph
from langgraph.runtime import Runtime

from app.config import settings
from app.db import SessionLocal, set_tenant
from app.llm import Claim, Intent, get_model
from app.search import Result, search
from app.versions import lineage, today

NOT_FOUND = "I could not find the answer to this in your documents."
OUT_OF_SCOPE = "I can only answer questions about your documents."
NO_DATE = "Please say which date you mean, for example: as of 1 March 2024."
# A shorter quote, such as "the", would be found almost anywhere and prove nothing.
MIN_QUOTE = 10


@dataclass(frozen=True)
class Citation:
    number: int  # matches the [1] in the answer
    document_id: UUID
    title: str
    page: int
    quote: str
    effective_date: date | None


@dataclass(frozen=True)
class Answer:
    status: Literal["answered", "not_found", "out_of_scope"]
    intent: Intent
    answer: str
    citations: tuple[Citation, ...] = ()
    note: str | None = None
    as_of: date | None = None  # the date the answer is for, if it is not simply today
    uncertain: bool = False  # the right version for that date may be missing; the note says why


class State(TypedDict, total=False):
    """What the steps pass along. Each step returns only the keys it adds."""

    question: str
    as_of: date | None  # starts as the date picker's, which the question can override
    intent: Intent
    passages: list[Result]
    answer: Answer


@dataclass(frozen=True)
class Context:
    """Set by our code from the login token. Kept out of State, which steps can change."""

    tenant_id: UUID


def classify(state: State) -> State:
    reading = get_model().classify(state["question"])
    intent, as_of = reading.intent, reading.as_of or state["as_of"]
    if intent == "out_of_scope":
        return {"intent": intent, "answer": Answer("out_of_scope", intent, OUT_OF_SCOPE)}
    if intent == "current" and as_of:
        intent = "as_of"
    if intent == "as_of" and not as_of:
        return {"intent": intent, "answer": Answer("not_found", intent, NO_DATE)}
    return {"intent": intent, "as_of": as_of}


def retrieve(state: State, runtime: Runtime[Context]) -> State:
    tenant_id, question = runtime.context.tenant_id, state["question"]
    with SessionLocal() as session:
        set_tenant(session, tenant_id)
        passages = search(
            session, tenant_id, question, settings.answer_passages, as_of=state["as_of"]
        )
        if not passages or too_weak(passages):
            return {"passages": [], "answer": not_found(state, passages)}
        if state["intent"] == "what_changed":
            versions = lineage(
                session, tenant_id, passages[0].document_id, settings.compared_versions
            )
            if len(versions) == 1:
                note = f"'{passages[0].title}' has no earlier version to compare it with."
                answer = Answer("not_found", state["intent"], NOT_FOUND, note=note)
                return {"passages": [], "answer": answer}
            passages = []
            for version in versions:
                found = search(
                    session,
                    tenant_id,
                    question,
                    limit=2,
                    document_id=version.id,
                    candidates=settings.compared_candidates,
                )
                if found and not too_weak(found):
                    passages += found
    return {"passages": passages}


def not_found(state: State, passages: list[Result]) -> Answer:
    return finish(state, "not_found", NOT_FOUND, passages)


def finish(state: State, status, answer: str, sources: list[Result], citations=()) -> Answer:
    """Add what the reader should know about dates: the one used, and any reason for doubt."""
    as_of, doubts = state["as_of"], find_doubts(state, sources)
    notes = list(doubts)
    if as_of and state["intent"] == "what_changed":
        notes.insert(0, f"This looks at versions up to {written(as_of)}.")
    elif as_of:
        notes.insert(0, f"This is from the documents in force on {written(as_of)}.")
    return Answer(
        status,
        state["intent"],
        answer,
        tuple(citations),
        note=" ".join(notes) or None,
        as_of=as_of,
        uncertain=bool(doubts),
    )


def find_doubts(state: State, sources: list[Result]) -> list[str]:
    """Documents that may not hold the right text for the date in question."""
    day, doubts = state["as_of"] or today(), {}
    for source in sources:
        if source.uncertain_from and source.uncertain_from <= day:
            doubts[source.document_id] = (
                f"Uncertain: '{source.title}' was amended on {written(source.uncertain_from)} "
                "and that version is not uploaded."
            )
        elif state["intent"] == "as_of" and source.effective_date is None:
            doubts[source.document_id] = (
                f"Uncertain: '{source.title}' has no effective date, so it may not have applied."
            )
    return list(doubts.values())


def written(day: date | None) -> str:
    return f"{day.day} {day:%B %Y}" if day else "an unknown date"


def too_weak(passages: list[Result]) -> bool:
    """Only the reranker's score says how good a match is. Without it, scores are just
    positions in a list, so it is left to the model to say that the answer is not there."""
    return settings.rerank and passages[0].score < settings.min_relevance


def generate(state: State) -> State:
    passages, intent = state["passages"], state["intent"]
    if intent == "what_changed":
        versions: dict[UUID, list[str]] = {}
        for passage in passages:
            versions.setdefault(passage.document_id, []).append(passage.text)
        claims = get_model().compare(state["question"], list(versions.values()))
    else:
        claims = get_model().answer(state["question"], [passage.text for passage in passages])
    claims = [claim for claim in claims if is_supported(claim, passages)]
    if not claims:
        return {"answer": not_found(state, passages)}
    sources = [passages[claim.source - 1] for claim in claims]
    sentences, citations = [], []
    for number, (claim, source) in enumerate(zip(claims, sources, strict=True), start=1):
        # The date comes from the database, like the title and page. The model never states it.
        since = f"From {written(source.effective_date)}: " if intent == "what_changed" else ""
        sentences.append(f"{since}{claim.text} [{number}]")
        citations.append(
            Citation(
                number,
                source.document_id,
                source.title,
                source.page,
                claim.quote,
                source.effective_date,
            )
        )
    # A gap in any compared version could hide a change, even if that version is not quoted.
    checked = passages if intent == "what_changed" else sources
    return {"answer": finish(state, "answered", " ".join(sentences), checked, citations)}


def is_supported(claim: Claim, passages: list[Result]) -> bool:
    """Does the passage exist, and does it contain the quote? Line breaks do not matter."""
    if not 1 <= claim.source <= len(passages):
        return False
    quote = " ".join(claim.quote.split())
    return len(quote) >= MIN_QUOTE and quote in " ".join(passages[claim.source - 1].text.split())


def build():
    graph = StateGraph(State, context_schema=Context)
    for step in (classify, retrieve, generate):
        graph.add_node(step.__name__, step)
    graph.add_edge(START, "classify")
    graph.add_conditional_edges("classify", unless_answered("retrieve"), ["retrieve", END])
    graph.add_conditional_edges("retrieve", unless_answered("generate"), ["generate", END])
    graph.add_edge("generate", END)
    return graph.compile()


def unless_answered(following: str):
    return lambda state: END if "answer" in state else following


GRAPH = build()


def answer_question(tenant_id: UUID, question: str, as_of: date | None = None) -> Answer:
    state = {"question": question, "as_of": as_of}
    return GRAPH.invoke(state, context=Context(tenant_id))["answer"]
