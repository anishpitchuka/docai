"""The language model: Amazon Nova, or a mock that costs nothing and sends nothing anywhere.
The LLM setting chooses. The mock is the default, so nobody calls AWS by accident.

Everything else in the app gets its model from get_model(), which counts every call against
the daily cap. There is no other way to reach a model, so the cap cannot be forgotten.
"""

import re
from calendar import month_name
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Literal, Protocol

from sqlalchemy import text

from app.config import settings
from app.db import SessionLocal

Intent = Literal["current", "as_of", "what_changed", "out_of_scope"]


@dataclass(frozen=True)
class Reading:
    """What a question asks for. A year or month alone means its last day, and "before" means
    the day before. The answer always states the date used, so a wrong reading is visible."""

    intent: Intent
    as_of: date | None = None


@dataclass(frozen=True)
class Claim:
    """One sentence of an answer, with the exact words that support it."""

    text: str
    source: int  # which passage, counted from 1
    quote: str


class Model(Protocol):
    def classify(self, question: str) -> Reading: ...

    def answer(self, question: str, passages: list[str]) -> list[Claim]:
        """An empty list means that the passages do not contain the answer."""

    def compare(self, question: str, versions: list[list[str]]) -> list[Claim]:
        """What each version says, oldest first. `source` counts through all the passages."""


class DailyLimitReached(Exception):
    pass


class ModelFailed(Exception):
    """No usable reply. Kept apart from "not found", which would be a claim about the documents."""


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

    def classify(self, question: str) -> Reading:
        take_model_call()
        return self.model.classify(question)

    def answer(self, question: str, passages: list[str]) -> list[Claim]:
        take_model_call()
        return self.model.answer(question, passages)

    def compare(self, question: str, versions: list[list[str]]) -> list[Claim]:
        take_model_call()
        return self.model.compare(question, versions)


class MockModel:
    """Simple rules in place of a model. It copies the sentence that shares the most words
    with the question, so it tests the flow around a model, not the quality of answers."""

    CHAT = re.compile(r"(hi|hello|hey|thanks|thank you|write|tell me a joke|who are you)\b", re.I)
    CHANGED = re.compile(r"\b(what (has )?changed|differences?|differ|compared (to|with))\b", re.I)
    MONTHS = {name.lower(): number for number, name in enumerate(month_name) if name}
    DATE = re.compile(
        r"\b(?P<when>as of|as on|on|in|by|during|until|since|before) (?:"
        r"(?P<iso>\d{4}-\d\d-\d\d)|"
        rf"(?:(?P<day>\d{{1,2}}) )?(?P<month>{'|'.join(MONTHS)})(?: (?P<day2>\d{{1,2}}),?)? "
        r"(?P<year>(?:19|20)\d\d)|(?P<only_year>(?:19|20)\d\d))\b",
        re.I,
    )
    COMMON = frozenset(
        "about after and any are before but can did does for from get had has have how into its "
        "many may much must not off one our out should that the their them then there they this "
        "was were what when where which who why will with would you your".split()
    )

    def classify(self, question: str) -> Reading:
        if self.CHAT.match(question):
            return Reading("out_of_scope")
        as_of = self.read_date(question)
        if self.CHANGED.search(question):
            return Reading("what_changed", as_of)
        return Reading("as_of" if as_of else "current", as_of)

    def read_date(self, question: str) -> date | None:
        found = self.DATE.search(question)
        if not found:
            return None
        day = found["day"] or found["day2"]
        try:
            if found["iso"]:
                first = last = date.fromisoformat(found["iso"])
            elif found["only_year"]:
                first = date(int(found["only_year"]), 1, 1)
                last = date(first.year, 12, 31)
            else:
                first = date(int(found["year"]), self.MONTHS[found["month"].lower()], int(day or 1))
                next_month = (first.replace(day=1) + timedelta(days=31)).replace(day=1)
                last = first if day else next_month - timedelta(days=1)
        except ValueError:  # such as 31 June
            return None
        return first - timedelta(days=1) if found["when"].lower() == "before" else last

    def answer(self, question: str, passages: list[str]) -> list[Claim]:
        claim = self.best_sentence(question, passages)
        return [claim] if claim else []

    def compare(self, question: str, versions: list[list[str]]) -> list[Claim]:
        """The best sentence of each version, leaving out versions that repeat the last one."""
        claims, before = [], 0
        for passages in versions:
            claim = self.best_sentence(question, passages)
            if claim and not (claims and self.words(claim.text) == self.words(claims[-1].text)):
                claims.append(Claim(claim.text, before + claim.source, claim.quote))
            before += len(passages)
        return claims

    def best_sentence(self, question: str, passages: list[str]) -> Claim | None:
        wanted = self.words(self.CHANGED.sub("", self.DATE.sub("", question)))
        best, best_shared = None, 0
        for source, passage in enumerate(passages, start=1):
            for sentence in re.split(r"(?<=[.;?!])\s+", " ".join(passage.split())):
                shared = len(wanted & self.words(sentence))
                if shared > best_shared:
                    best, best_shared = Claim(sentence, source, sentence), shared
        # A few words in common is often chance. Wrongly saying "not found" is the safer mistake.
        return best if best and best_shared >= len(wanted) * 2 / 3 else None

    def words(self, text: str) -> set[str]:
        found = re.findall(r"[a-z0-9]{3,}", text.lower())
        return {word.removesuffix("s") for word in found if word not in self.COMMON}


def nova() -> Model:
    from app.nova import NovaModel  # only when chosen, so the mock never loads the AWS library

    return NovaModel()


MODELS = {"mock": MockModel, "nova": nova}


def get_model() -> Model:
    return CappedModel(MODELS[settings.llm]())
