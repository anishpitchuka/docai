from fastapi import APIRouter, HTTPException

from app.answering import answer_question
from app.deps import CurrentUser, SessionDep
from app.llm import DailyLimitReached
from app.schemas import AnswerOut, AskIn

router = APIRouter(prefix="/ask", tags=["ask"])


@router.post("")
def ask(body: AskIn, user: CurrentUser, session: SessionDep) -> AnswerOut:
    """Answer from the organisation's documents, citing pages, or say it was not found."""
    tenant_id = user.tenant_id
    # Hands the database connection back, so none is held while waiting for the model.
    session.commit()
    try:
        return AnswerOut.model_validate(answer_question(tenant_id, body.question))
    except DailyLimitReached:
        raise HTTPException(
            429, "The daily limit on questions has been reached. Please try again tomorrow."
        ) from None
