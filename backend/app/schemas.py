from datetime import date, datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import UploadFile
from pydantic import AfterValidator, BaseModel, ConfigDict, EmailStr, Field, StringConstraints

Email = Annotated[EmailStr, AfterValidator(str.lower)]
Password = Annotated[str, Field(min_length=10, max_length=128)]
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]

Question = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)]


class Input(BaseModel):
    # Unknown fields, such as a tenant_id, are an error rather than silently ignored.
    model_config = ConfigDict(extra="forbid")


class Output(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class SignupIn(Input):
    organisation: Name
    email: Email
    password: Password


class LoginIn(Input):
    email: Email
    password: str = Field(max_length=128)


class ChangePasswordIn(Input):
    current_password: str = Field(max_length=128)
    new_password: Password


class UserIn(Input):
    email: Email
    role: Literal["admin", "member"] = "member"


class DocumentIn(Input):
    """Only the fields that are sent are changed. A null date clears it."""

    title: Name = None
    effective_date: date | None = None
    # The text was amended on this date by a version that is not uploaded.
    uncertain_from: date | None = None


class UploadIn(Input):
    file: UploadFile
    title: Name | None = None
    effective_date: date | None = None


class SearchIn(Input):
    question: Question
    limit: int = Field(default=5, ge=1, le=20)
    as_of: date | None = None


class AskIn(Input):
    question: Question
    # The date picker. A date written in the question wins over it.
    as_of: date | None = None


class FeedbackIn(Input):
    question: Question
    answer: str = Field(min_length=1, max_length=20_000)
    helpful: bool


class SignupOut(Output):
    open: bool


class TokenOut(Output):
    access_token: str
    token_type: str = "bearer"


class UserOut(Output):
    id: UUID
    tenant_id: UUID
    email: str
    role: str
    must_change_password: bool


class MeOut(UserOut):
    organisation: str


class TemporaryPasswordOut(Output):
    user: UserOut
    temporary_password: str


class LikelyReplacementOut(Output):
    """This document looks like a newer version of that one. Ask the user before linking them."""

    document_id: UUID
    title: str
    effective_date: date | None
    shared: float


class DocumentOut(Output):
    id: UUID
    title: str
    created_by: UUID | None
    created_at: datetime
    status: Literal["queued", "processing", "ready", "failed"]
    error: str | None
    page_count: int | None
    pages_done: int
    ocr_pages: int
    effective_date: date | None
    uncertain_from: date | None
    replaced_by: UUID | None
    may_replace: list[LikelyReplacementOut] = []


class SearchResultOut(Output):
    chunk_id: UUID
    document_id: UUID
    title: str
    page: int
    text: str
    score: float
    effective_date: date | None


class CitationOut(Output):
    number: int
    document_id: UUID
    title: str
    page: int
    quote: str
    effective_date: date | None


class AnswerOut(Output):
    status: Literal["answered", "not_found", "out_of_scope"]
    intent: Literal["current", "as_of", "what_changed", "out_of_scope"]
    answer: str
    citations: list[CitationOut]
    note: str | None
    as_of: date | None
    uncertain: bool


class SpanOut(Output):
    text: str
    changed: bool


class SideOut(Output):
    page: int
    spans: list[SpanOut]


class ChangeOut(Output):
    kind: Literal["changed", "added", "removed"]
    old: SideOut | None
    new: SideOut | None


class ComparisonOut(Output):
    same: int
    changes: list[ChangeOut]
