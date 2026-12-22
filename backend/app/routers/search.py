from fastapi import APIRouter

from app.deps import AskingUser, SessionDep
from app.schemas import SearchIn, SearchResultOut
from app.search import search

router = APIRouter(prefix="/search", tags=["search"])


@router.post("")
def search_documents(
    body: SearchIn, user: AskingUser, session: SessionDep
) -> list[SearchResultOut]:
    """The passages that best match a question, best first."""
    results = search(session, user.tenant_id, body.question, body.limit, as_of=body.as_of)
    return [SearchResultOut.model_validate(result) for result in results]
