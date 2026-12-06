"""Who the current database work runs for.

In multi-user mode every piece of work runs inside exactly one scope, kept in
a context variable:

- a **user scope** (a Babel user id, plus the request's own token when there
  is one): `db_connection()` authenticates with a user token, so SurrealDB
  table permissions decide what the query can see and change;
- the **system scope**: `db_connection()` signs in as the configured
  SurrealDB user, as upstream always does. Used for startup migrations,
  Babel's provisioning token (`babel_role` = "system") and jobs submitted
  outside a user scope.

Work with no scope at all fails (`BabelContextError`) instead of falling back
to the system connection, so a code path that loses the context (a thread
started without `contextvars.copy_context()`) can never read another
person's data. With multi-user mode off nothing here has any effect.
"""

import time
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Iterator, Literal, Optional

from open_notebook.babel.config import (
    MINTED_TOKEN_LIFETIME_SECONDS,
    TOKEN_REFRESH_MARGIN_SECONDS,
    get_jwt_key,
    is_multiuser_enabled,
    is_valid_owner,
)


class BabelContextError(RuntimeError):
    """Database work was attempted with no user or system scope."""


@dataclass(frozen=True)
class Scope:
    kind: Literal["user", "system"]
    owner: Optional[str] = None
    token: Optional[str] = None
    token_exp: Optional[int] = None

    @property
    def is_user(self) -> bool:
        return self.kind == "user"


_scope: ContextVar[Optional[Scope]] = ContextVar("babel_scope", default=None)


@contextmanager
def user_scope(
    owner: str, token: Optional[str] = None, token_exp: Optional[int] = None
) -> Iterator[Scope]:
    """Run the enclosed work as Babel user `owner`.

    `token` is the request's verified token; without one (worker jobs) a
    short token is minted for each connection.
    """
    if not is_valid_owner(owner):
        raise BabelContextError("Invalid Babel user id")
    scope = Scope(kind="user", owner=owner, token=token, token_exp=token_exp)
    reset = _scope.set(scope)
    try:
        yield scope
    finally:
        _scope.reset(reset)


@contextmanager
def system_scope() -> Iterator[Scope]:
    """Run the enclosed work on the system connection (full access)."""
    scope = Scope(kind="system")
    reset = _scope.set(scope)
    try:
        yield scope
    finally:
        _scope.reset(reset)


def current_scope() -> Optional[Scope]:
    return _scope.get()


def current_owner() -> Optional[str]:
    """The Babel user id of the current user scope, else None."""
    scope = _scope.get()
    return scope.owner if scope is not None and scope.is_user else None


def require_scope() -> Scope:
    """Return the current scope; fail when multi-user work has none."""
    scope = _scope.get()
    if scope is None:
        raise BabelContextError(
            "Database access outside a Babel user or system scope. Threads "
            "must be started with contextvars.copy_context()."
        )
    return scope


def mint_token_for(owner: str) -> str:
    """Mint a short user token for `owner` with the configured key."""
    from open_notebook.babel.jwt import mint_user_token
    from open_notebook.database.repository import (
        get_database_name,
        get_database_namespace,
    )

    return mint_user_token(
        owner,
        get_jwt_key(),
        namespace=get_database_namespace(),
        database=get_database_name(),
        lifetime=MINTED_TOKEN_LIFETIME_SECONDS,
    )


def current_db_token() -> Optional[str]:
    """The token a new database connection must authenticate with.

    None means "sign in as the system user" (multi-user mode off, or the
    system scope). In a user scope, the request's own token while it is
    comfortably valid, else a freshly minted one for the same user, so a
    long request or job never loses its permissions midway.
    """
    if not is_multiuser_enabled():
        return None
    scope = require_scope()
    if not scope.is_user:
        return None
    if (
        scope.token
        and scope.token_exp is not None
        and scope.token_exp - time.time() > TOKEN_REFRESH_MARGIN_SECONDS
    ):
        return scope.token
    assert scope.owner is not None
    return mint_token_for(scope.owner)
