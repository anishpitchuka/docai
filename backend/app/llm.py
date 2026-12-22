"""The language model. For now a mock, so nothing leaves this machine and nothing costs money.

Everything else in the app gets its model from get_model(), which counts every call against
the daily cap. There is no other way to reach a model, so the cap cannot be forgotten.
"""

import re
from dataclasses import dataclass
from typing import Literal, Protocol

from sqlalchemy import text

from app.config import settings
from app.db import SessionLocal

Intent = Literal["current", "as_of", "what_changed", "out_of_scope"]


@dataclass(frozen=True)
class Claim:
    """One sentence of an answer, with the exact words that support it."""

    text: str
    source: int  # which passage, counted from 1
    quote: str


class Model(Protocol):
    def classify(self, question: str) -> Intent: ...

    def answer(self, question: str, passages: list[str]) -> list[Claim]:
        """An empty list means that the passages do not contain the answer."""


class DailyLimitReached(Exception):
    pass


def take_model_call() -> None:
    """Count one call, or refuse it. Saved in its own transaction before the call is made, so
    a call that then fails is still counted: it may still have cost money."""
    with SessionLocal.begin() as session:
        allowed = session.scalar(
            text("SELECT take_model_call(:cap)"), {"cap": settings.daily_model_calls}
        )
    if not allowed:
        raise DailyLimitReached


class CappedModel:
    def __init__(self, model: Model) -> None:
        self.model = model

    def classify(self, question: str) -> Intent:
        take_model_call()
        return self.model.classify(question)

    def answer(self, question: str, passages: list[str]) -> list[Claim]:
        take_model_call()
        return self.model.answer(question, passages)


class MockModel:
    """Simple rules in place of a model. It copies the sentence that shares the most words
    with the question, so it tests the flow around a model, not the quality of answers."""

    CHAT = re.compile(r"(hi|hello|hey|thanks|thank you|write|tell me a joke|who are you)\b", re.I)
    CHANGED = re.compile(r"\b(what (has )?changed|differences?|differ|compared (to|with))\b", re.I)
    AS_OF = re.compile(r"\b(as of|as on|(in|before|during|until) (19|20)\d\d)\b", re.I)
    COMMON = frozenset(
        "about after and any are before but can did does for from get had has have how into its "
        "many may much must not off one our out should that the their them then there they this "
        "was were what when where which who why will with would you your".split()
    )

    def classify(self, question: str) -> Intent:
        if self.CHAT.match(question):
            return "out_of_scope"
        if self.CHANGED.search(question):
            return "what_changed"
        if self.AS_OF.search(question):
            return "as_of"
        return "current"

    def answer(self, question: str, passages: list[str]) -> list[Claim]:
        wanted = self.words(question)
        best, best_shared = None, 0
        for source, passage in enumerate(passages, start=1):
            for sentence in re.split(r"(?<=[.;?!])\s+", " ".join(passage.split())):
                shared = len(wanted & self.words(sentence))
                if shared > best_shared:
                    best, best_shared = Claim(sentence, source, sentence), shared
        # A few words in common is often chance. Wrongly saying "not found" is the safer mistake.
        return [best] if best and best_shared >= len(wanted) * 2 / 3 else []

    def words(self, text: str) -> set[str]:
        found = re.findall(r"[a-z0-9]{3,}", text.lower())
        return {word.removesuffix("s") for word in found if word not in self.COMMON}


MODELS = {"mock": MockModel}


def get_model() -> Model:
    return CappedModel(MODELS[settings.llm]())
