# ADR-BABEL-001: Multi-user isolation through SurrealDB record-user permissions

- **Status**: Accepted (Babel fork only; not proposed upstream)
- **Date**: 2026-12
- **Related**: Babel-platform #36 (phase 1), [PDR-001](PDR-001-single-user-first.md), [babel-multi-user.md](../babel-multi-user.md)

## Context

Babel wants one shared Open Notebook instance for every Babel user, each person seeing only their own notebooks, sources, notes, chats and podcasts. Upstream is single-user ([PDR-001](PDR-001-single-user-first.md)): one system sign-in, about 96 raw `repo_query()` calls across 24 files and no owner anywhere. Filtering by hand in every query would be a large, fragile diff that every upstream release could silently break, and one missed query would leak a colleague's data.

Every database call already goes through `db_connection()` (no pooling), and SurrealDB can authenticate a connection with an externally signed JWT and enforce table permissions per record user.

## Decision

**Isolation is enforced by SurrealDB permissions, not by query filters.** With `BABEL_MULTIUSER=1`:

- Babel's router signs a short HS512 JWT per request (`ns`, `db`, `ac = babel_user`, `sub` = Babel user id, `iat`, `exp` ≤ 10 min). The API verifies it (`api/babel_auth.py`) and keeps the identity in a context variable; `db_connection()` then calls `authenticate(token)` instead of signing in, so every query of the request runs as that record user.
- The access method is `DEFINE ACCESS babel_user ON DATABASE TYPE RECORD WITH JWT ALGORITHM HS512 KEY … AUTHENTICATE { … RETURN babel_user:<sub> }`, applied at startup from `BABEL_USER_JWT_KEY`. Not `TYPE JWT`: on SurrealDB 2.7 a `TYPE JWT` token without an `id` claim authenticates as a **database-level system user with the Viewer role**, which reads every table and ignores table permissions (verified against v2.7.0). The token Babel signs is the same either way.
- Every table holding a person's data gets `owner` (`DEFAULT $token.sub`, `READONLY`) and `PERMISSIONS … WHERE owner = $token.sub`; creating a row with another owner, or attaching a row to another person's parent, is refused. Defaults (owner NONE) in transformations and podcast profiles are readable by all; global configuration is read-only; the job queue is readable only for one's own jobs. Permissions are set with `DEFINE TABLE OVERWRITE`, restating each table's definition: `ALTER TABLE … PERMISSIONS` changes the stored definition on 2.7 but queries can keep the cached one. A probe-user self-check refuses to start when the permissions in force differ from the intended ones.
- Work with no scope fails closed: in multi-user mode `db_connection()` refuses to run outside a user or system scope instead of falling back to the system sign-in. Startup migrations, the `babel_role = system` token and jobs without an owner run in an explicit system scope.
- Jobs carry their owner in the surreal-commands `context`; the worker runs each job in that user's scope with a token it mints itself (hooks on the library, `open_notebook/babel/commands.py`).
- All Babel code lives under `open_notebook/babel/`, `api/babel_auth.py` and `api/routers/babel.py`; upstream files are touched only at hook points, and with the variable unset the app behaves exactly like upstream.

## Alternatives considered

- **Filter every query by owner in Python**: rejected; ~96 call sites, easy to miss one, and every upstream merge could add an unfiltered query.
- **One database (or instance) per person**: rejected; Babel wants one shared instance and shared global configuration (models, credentials).
- **`TYPE JWT` access method, as first specified**: rejected; it bypasses table permissions (see Decision).
- **The API minting its own database tokens and ignoring Babel's**: not needed; the database verifies Babel's own token, the API only refreshes it with the same key when a long request outlives it.

## Consequences

- A forgotten query can no longer leak data: SurrealDB filters it. A thread that loses the context fails instead of reading as the system (the chat graphs now copy the context into their helper threads).
- Each query pays per-row permission checks; vector search still scans every user's embeddings before filtering. Fine at Babel's scale; watch it as data grows.
- Upstream migrations that redefine a table reset its permissions; the startup re-application and self-check restore them before serving.
- Writes to global configuration need the system token. Upstream code that writes global records during a user action would now fail; none was found in 1.16.0, and the admin routes return 403 to users.
- Existing single-user databases need a one-off import per person (`python -m open_notebook.babel.migrate_user`).
