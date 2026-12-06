"""Session information for Babel's multi-user mode.

Registered only when BABEL_MULTIUSER is on. The frontend reads it to show the
global configuration pages read-only to Babel users.
"""

from typing import Literal, Optional

from fastapi import APIRouter
from pydantic import BaseModel

from open_notebook.babel.context import current_scope

router = APIRouter(prefix="/babel", tags=["babel"])


class BabelSessionResponse(BaseModel):
    multi_user: bool = True
    role: Literal["user", "system"]
    owner: Optional[str] = None
    global_config_read_only: bool


@router.get("/session", response_model=BabelSessionResponse)
async def get_babel_session() -> BabelSessionResponse:
    scope = current_scope()
    is_user = scope is None or scope.is_user
    return BabelSessionResponse(
        role="user" if is_user else "system",
        owner=scope.owner if scope is not None else None,
        global_config_read_only=is_user,
    )
