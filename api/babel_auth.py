"""Authentication for Babel's multi-user mode (BABEL_MULTIUSER).

Replaces PasswordAuthMiddleware when the mode is on. Every request must carry
`Authorization: Bearer <JWT>` minted by Babel's router (HS512, claims ns, db,
ac = "babel_user", sub = the Babel user id, iat, exp <= iat + 10 min); only
the liveness routes are public. The verified identity is kept in a context
variable for the rest of the request: `db_connection()` then authenticates
with the user's token, so SurrealDB permissions bound every query. A token
with `babel_role` = "system" (sub "system") runs the request on the system
connection; only Babel's router and worker hold the key.

Implemented as raw ASGI so the scope covers the whole request, including
streamed (SSE) response bodies.
"""

import re
from typing import Iterable, Optional, Tuple

from loguru import logger
from starlette.datastructures import Headers
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from open_notebook.babel.config import SYSTEM_ROLE, get_jwt_key
from open_notebook.babel.context import system_scope, user_scope
from open_notebook.babel.jwt import BabelTokenError, verify
from open_notebook.database.repository import (
    ensure_record_id,
    get_database_name,
    get_database_namespace,
    repo_query,
)

# Liveness routes: static answers, no database access.
PUBLIC_PATHS = ("/", "/health")

_WRITE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}

# Global configuration a user token may read but never change. SurrealDB
# refuses these writes anyway (the tables are read-only for users); refusing
# here first gives a clear 403 instead of a silent no-op or a 500.
_GLOBAL_CONFIG_WRITES: Tuple[Tuple[re.Pattern, frozenset], ...] = (
    (re.compile(r"^/api/credentials(/.*)?$"), frozenset(_WRITE_METHODS)),
    (re.compile(r"^/api/models(/.*)?$"), frozenset(_WRITE_METHODS)),
    (re.compile(r"^/api/settings/?$"), frozenset(_WRITE_METHODS)),
    (
        re.compile(r"^/api/transformations/default-prompt/?$"),
        frozenset(_WRITE_METHODS),
    ),
)

# Tables mixing global defaults (no owner) with a person's own rows: a user
# may change their own rows only.
_MIXED_RECORD_WRITE = re.compile(
    r"^/api/(transformations|episode-profiles|speaker-profiles)/([^/]+)/?$"
)
_MIXED_TABLE_BY_SEGMENT = {
    "transformations": "transformation",
    "episode-profiles": "episode_profile",
    "speaker-profiles": "speaker_profile",
}


def _unauthorized(detail: str) -> JSONResponse:
    return JSONResponse(
        status_code=401,
        content={"detail": detail},
        headers={"WWW-Authenticate": "Bearer"},
    )


def _forbidden(detail: str) -> JSONResponse:
    return JSONResponse(status_code=403, content={"detail": detail})


async def _global_write_denial(method: str, path: str) -> Optional[str]:
    """Why a user token may not perform this request, or None.

    Runs inside the user's scope (the mixed-table lookup is a user query).
    """
    if method not in _WRITE_METHODS:
        return None
    for pattern, methods in _GLOBAL_CONFIG_WRITES:
        if method in methods and pattern.match(path):
            return "Global configuration is read-only for Babel users"
    match = _MIXED_RECORD_WRITE.match(path)
    if match and method in {"PUT", "PATCH", "DELETE"}:
        segment, raw_id = match.groups()
        if raw_id in {"execute", "default-prompt"}:
            return None
        table = _MIXED_TABLE_BY_SEGMENT[segment]
        record = raw_id if raw_id.startswith(f"{table}:") else f"{table}:{raw_id}"
        try:
            rows = await repo_query(
                "SELECT owner FROM $id", {"id": ensure_record_id(record)}
            )
        except Exception:
            # Malformed id or lookup failure: the route reports it.
            return None
        if rows and rows[0].get("owner") is None:
            return "Default profiles and transformations are read-only for Babel users"
    return None


class BabelAuthMiddleware:
    """Require a Babel user (or system) token on every non-public request."""

    def __init__(self, app: ASGIApp, public_paths: Iterable[str] = PUBLIC_PATHS):
        self.app = app
        self.public_paths = frozenset(public_paths)
        # Validated at startup by open_notebook.babel.install(); read once.
        self.key = get_jwt_key()

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "lifespan":
            await self.app(scope, receive, send)
            return
        if scope["type"] != "http":
            # No websocket routes exist; refuse rather than run unscoped.
            if scope["type"] == "websocket":
                await send({"type": "websocket.close", "code": 1008})
            return

        path: str = scope.get("path", "")
        method: str = scope.get("method", "GET").upper()
        # Public routes and CORS preflights run with no scope at all: any
        # database access from them fails instead of running as the system.
        if path in self.public_paths or method == "OPTIONS":
            await self.app(scope, receive, send)
            return

        header = Headers(scope=scope).get("authorization")
        if not header:
            await _unauthorized("Missing authorization header")(scope, receive, send)
            return
        auth_scheme, _, token = header.partition(" ")
        if auth_scheme.lower() != "bearer" or not token.strip():
            await _unauthorized("Invalid authorization header format")(
                scope, receive, send
            )
            return
        token = token.strip()
        try:
            claims = verify(
                token,
                self.key,
                namespace=get_database_namespace(),
                database=get_database_name(),
            )
        except BabelTokenError as e:
            logger.debug(f"Refused Babel token: {e}")
            await _unauthorized(str(e))(scope, receive, send)
            return

        if claims.get("babel_role") == SYSTEM_ROLE:
            with system_scope():
                await self.app(scope, receive, send)
            return

        with user_scope(claims["sub"], token=token, token_exp=claims["exp"]):
            denial = await _global_write_denial(method, path)
            if denial:
                await _forbidden(denial)(scope, receive, send)
                return
            await self.app(scope, receive, send)


def verify_command_hooks() -> None:
    """Refuse to start if an API module holds the unpatched job-status reader.

    surreal-commands' get_command_status reads any job through the system
    connection; open_notebook.babel.install() replaces it with one that
    checks the caller owns the job. Modules that import it by name must do so
    after the install (api/main.py installs before importing routers).
    """
    import api.command_service
    import api.podcast_service
    from api.routers import embedding_rebuild
    from open_notebook.babel.commands import patched_get_command_status

    expected = patched_get_command_status()
    for module in (api.command_service, api.podcast_service, embedding_rebuild):
        if getattr(module, "get_command_status", expected) is not expected:
            raise RuntimeError(
                f"{module.__name__} bound surreal-commands' get_command_status "
                "before the Babel hooks were installed"
            )
