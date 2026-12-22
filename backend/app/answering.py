"""Answer a question from the tenant's documents, in three steps:

    classify -> retrieve -> generate
        |           |
        +-----------+--> stop early if there is nothing to answer from

The model never gets the last word. It must quote the passage behind each sentence, and code
checks that the quote is really there. What fails the check is removed, and if nothing is
left, the answer is "not found".
"""

from dataclasses import dataclass
from typing import Literal, TypedDict
from uuid import UUID

from langgraph.graph import END, START, StateGraph
from langgraph.runtime import Runtime

from app.config import settings
from app.db import SessionLocal, set_tenant
from app.llm import Claim, Intent, get_model
from app.search import Result, search

NOT_FOUND = "I could not find the answer to this in your documents."
OUT_OF_SCOPE = "I can only answer questions about your documents."
NO_VERSIONS = (
    "DocAI does not track document versions yet, so this answer may come from an old or a new one."
)
# A shorter quote, such as "the", would be found almost anywhere and prove nothing.
MIN_QUOTE = 10


@dataclass(frozen=True)
class Citation:
    number: int  # matches the [1] in the answer
    document_id: UUID
    title: str
    page: int
    quote: str


@dataclass(frozen=True)
class Answer:
    status: Literal["answered", "not_found", "out_of_scope"]
    intent: Intent
    answer: str
    citations: tuple[Citation, ...] = ()
    note: str | None = None


class State(TypedDict, total=False):
    """What the steps pass along. Each step returns only the keys it adds."""

    question: str
    intent: Intent
    passages: list[Result]
    answer: Answer


@dataclass(frozen=True)
class Context:
    """Set by our code from the login token. Kept out of State, which steps can change."""

    tenant_id: UUID


def classify(state: State) -> State:
    intent = get_model().classify(state["question"])
    if intent == "out_of_scope":
        return {"intent": intent, "answer": Answer("out_of_scope", intent, OUT_OF_SCOPE)}
    return {"intent": intent}


def retrieve(state: State, runtime: Runtime[Context]) -> State:
    tenant_id = runtime.context.tenant_id
    with SessionLocal() as session:
        set_tenant(session, tenant_id)
        passages = search(session, tenant_id, state["question"], settings.answer_passages)
    if not passages or too_weak(passages):
        return {"passages": [], "answer": Answer("not_found", state["intent"], NOT_FOUND)}
    return {"passages": passages}


def too_weak(passages: list[Result]) -> bool:
    """Only the reranker's score says how good a match is. Without it, scores are just
    positions in a list, so it is left to the model to say that the answer is not there."""
    return settings.rerank and passages[0].score < settings.min_relevance


def generate(state: State) -> State:
    passages, intent = state["passages"], state["intent"]
    claims = get_model().answer(state["question"], [passage.text for passage in passages])
    claims = [claim for claim in claims if is_supported(claim, passages)]
    if not claims:
        return {"answer": Answer("not_found", intent, NOT_FOUND)}
    citations = []
    for number, claim in enumerate(claims, start=1):
        source = passages[claim.source - 1]
        citations.append(
            Citation(number, source.document_id, source.title, source.page, claim.quote)
        )
    return {
        "answer": Answer(
            "answered",
            intent,
            " ".join(f"{claim.text} [{n}]" for n, claim in enumerate(claims, start=1)),
            tuple(citations),
            note=None if intent == "current" else NO_VERSIONS,
        )
    }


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


def answer_question(tenant_id: UUID, question: str) -> Answer:
    return GRAPH.invoke({"question": question}, context=Context(tenant_id))["answer"]
