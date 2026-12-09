# Babel multi-user mode

One shared Open Notebook instance for every Babel user, each person isolated from the others by SurrealDB permissions. Off unless `BABEL_MULTIUSER` is set: without it, nothing here runs and the app behaves exactly like upstream. Why it works this way: [ADR-BABEL-001](decisions/ADR-BABEL-001-multi-user-surrealdb-permissions.md).

## Contract with Babel

### Environment (API and worker)

| Variable | Value |
|---|---|
| `BABEL_MULTIUSER` | `1` (also `true`, `yes`, `on`) |
| `BABEL_USER_JWT_KEY` (or `BABEL_USER_JWT_KEY_FILE`) | 64 to 1024 hex characters. The HS512 secret is the **ASCII text of this string** (not hex-decoded), as SurrealDB uses it. Same value in Babel's router, the API and the worker |
| `OPEN_NOTEBOOK_PASSWORD` | must be **unset** (startup refuses otherwise) |
| `SURREAL_URL`, `SURREAL_USER`, `SURREAL_PASSWORD`, `SURREAL_NAMESPACE`, `SURREAL_DATABASE` | as today. The system user must be able to define access methods on the database (OWNER role at database level or above) |
| `BABEL_AI_RELAY_URL` | optional, comma-separated base URLs of Babel's AI relay (e.g. `https://relay.internal/v1`). When set, only AI requests to these URLs carry `X-Babel-Notebook-User`; unset, every AI request made through Esperanto does |
| `CORS_ORIGINS` | optional, as upstream |

### Request header

Every request except `GET /` and `GET /health` carries `Authorization: Bearer <JWT>`, minted by Babel's router (which drops any browser `Authorization`). Missing or invalid → `401`.

JWT: header `{"alg": "HS512", "typ": "JWT"}`; claims

| Claim | Value |
|---|---|
| `ns`, `db` | the configured `SURREAL_NAMESPACE` / `SURREAL_DATABASE` |
| `ac` | `babel_user` |
| `sub` | the Babel user id, a UUID in canonical **lowercase** form |
| `iat`, `exp` | integers (seconds); `exp > now`, `exp - iat ≤ 600`, `iat ≤ now + 30 s` |
| `nbf`, `iss`, `aud`, `jti` | optional |

Any other claim is refused, in particular `id`, `rl` and upper-case `NS`/`DB`/`AC`.

**System token** (Babel's provisioning of global configuration, admin tasks): same key and claims with `sub = "system"` and `babel_role = "system"`. The request then runs on the system connection (full access, global writes allowed). Only Babel's router and worker may hold the key.

### What a user token can do

- Own data (notebooks, sources, chunks, insights, notes, chat sessions, podcast episodes, their edges): full access to their own rows only.
- Transformations and podcast profiles: read the shared defaults, create, change and delete their own. Changing or deleting a default → `403`.
- Global configuration (models, credentials, default models, content settings, default transformation prompt): read-only. `POST/PUT/PATCH/DELETE` under `/api/models`, `/api/credentials`, `PUT /api/settings`, `PUT /api/transformations/default-prompt` → `403`.
- Jobs: `GET /api/commands/jobs/{id}` only for their own jobs (`404` otherwise).

In multi-user mode the list routes `GET /api/transformations`, `GET /api/episode-profiles` and `GET /api/speaker-profiles` add `owner` to each item: the Babel user id, or `null` for a shared default. With the system token they list everyone's, so Babel's provisioning can tell the defaults from people's own. Single-record responses and single-user mode keep upstream's shape (no `owner` key).

### AI calls: who they are for

Every AI request the instance makes through Esperanto (chat, including the LangChain clients Esperanto builds; embeddings; text-to-speech; speech-to-text), from the API and from the worker (podcast-creator and content-core included), carries **`X-Babel-Notebook-User: <owner>`** when it runs for a person: the request's or job's `sub`. System work sends no header. Babel's relay uses it to attribute usage, apply per-person limits and refuse deactivated people, so a deactivated person's queued jobs stop calling the AI. The header is set by an httpx request hook on the clients Esperanto creates (`open_notebook/babel/ai_attribution.py`), from the scope at the moment each request is sent. LangChain clients not built by Esperanto's OpenAI-style providers (Anthropic, Google) don't get it; the relay is OpenAI-compatible.

`GET /api/babel/session` (multi-user mode only) returns `{multi_user, role, owner, global_config_read_only}`; the frontend uses it to show Models, Settings and the default prompt read-only.

## How it works

| Piece | Where |
|---|---|
| Token verification, 401/403, user/system scope per request | `api/babel_auth.py` (replaces `PasswordAuthMiddleware`) |
| Scope (context variable), token for each connection, fail-closed | `open_notebook/babel/context.py`, hook in `db_connection()` |
| Access method, owner fields, permissions, self-check | `open_notebook/babel/schema.py`, applied at every API start after migrations |
| Jobs: owner in the job context, worker runs in the owner's scope, job status ownership | `open_notebook/babel/commands.py` (patches surreal-commands at import) |
| Per-user files | `open_notebook/babel/paths.py`: `<DATA_FOLDER>/users/<owner>/uploads` and `.../podcasts` |
| Session endpoint | `api/routers/babel.py` |
| `X-Babel-Notebook-User` on AI calls | `open_notebook/babel/ai_attribution.py` (hook on Esperanto's httpx clients) |
| `owner` in profile/transformation listings | `api/babel_owner.py` |
| Frontend read-only pages | `frontend/src/components/babel/GlobalConfigReadOnly.tsx` |

### Tables

| Kind | Tables | User token |
|---|---|---|
| Own data | `notebook`, `source`, `source_embedding`, `source_insight`, `note`, `chat_session`, `episode`, `study_plan`, `study_course`, `study_topic`, `study_session` | select/update/delete where `owner = $token.sub`; create only with that owner (chunks and insights only under an own source; a course only in an own plan and linked only to an own notebook — on update too; a topic only under an own course of the same plan; a session only on an own plan, course and topic that belong together) |
| Own edges | `reference`, `artifact`, `refers_to` | same, and create only between two own records |
| Mixed | `transformation`, `episode_profile`, `speaker_profile` | select defaults (owner NONE) and own; write own only. Profile names unique per owner |
| Global, read-only | `model`, `credential`, `open_notebook` (default models, default prompts, content settings, legacy provider configs) | select only |
| Job queue | `command` | select where `context.babel_owner = $token.sub`; no writes |
| System only | `_sbl_migrations`, `podcast_config`, any table not listed | nothing |

`owner` is `option<string> DEFAULT $token.sub READONLY`: filled from the token, never changed afterwards.

### Rules for code changes

- In multi-user mode `db_connection()` refuses to run without a scope. A thread you start must carry the context: `executor.submit(contextvars.copy_context().run, fn)` (`asyncio.to_thread` already does).
- Every table must be classified in `open_notebook/babel/schema.py` (own, mixed, global or system): at startup the API refuses to run while the database has a table no rule covers, so a new upstream table can't slip in with permissive permissions.
- Code that must write global records during a user request needs `with system_scope():` around that write, deliberately.

## Migrating a single-user database (once per person)

Run inside the API container (so `./data` is the shared data folder), after the API has started once with `BABEL_MULTIUSER=1`, with the same `SURREAL_*` variables as the API. Preferably while nobody uses the instance.

From a database on a SurrealDB server (password in `BABEL_MIGRATE_SOURCE_PASSWORD`, else `SURREAL_PASSWORD`):

```bash
BABEL_MIGRATE_SOURCE_PASSWORD=... python -m open_notebook.babel.migrate_user \
  --owner 3f2b8c1e-7d4a-4e5b-9c6d-0a1b2c3d4e5f \
  --source-url ws://surrealdb:8000/rpc \
  --source-namespace open_notebook --source-database person_db \
  [--source-user root] [--source-signin database] \
  --source-data-dir /migrate/person/data \
  --dry-run          # then again without it
```

From an export (`surreal export ... person.surql`), loaded into an in-memory SurrealDB:

```bash
python -m open_notebook.babel.migrate_user --owner <uuid> \
  --source-file /migrate/person.surql --source-data-dir /migrate/person/data
```

Other options: `--move-files` (move instead of copy), `--drop-unsafe-files` (see below), `--target-data-dir` / `--stored-data-dir` (when running outside the container: where the shared data folder is here, and where the API sees it, e.g. `/app/data`), `--skip-version-check`.

It copies the person's records with their ids and timestamps and `owner` set; maps transformations and podcast profiles identical to the shared defaults onto them and imports the others as the person's own (renamed `<name> (imported)` when a default has the name); re-points model links to the shared models with the same provider, name and type; clears job links; copies uploads to `users/<owner>/uploads` (re-pointing the sources), podcast audio to `users/<owner>/podcasts`, and the person's chat histories into the shared `sqlite-db/checkpoints.sqlite`. Global configuration is not imported. A rerun skips what is already there; a record id that belongs to somebody else aborts before anything is written. The JSON summary lists counts and warnings (missing files, orphans). Embeddings made with a different embedding model than the shared one need **Advanced → Rebuild embeddings** by that person.

**The legacy database is untrusted.** Stored file paths are never followed as given: an upload is taken only from `<source-data-dir>/uploads/<file name>`, podcast audio only from `<source-data-dir>/podcasts/episodes/…` (just the referenced audio file), chat history only from `<source-data-dir>/sqlite-db/checkpoints.sqlite`; every path segment must be a plain name (no `..`, `.`, empty, absolute or NUL), nothing below `--source-data-dir` may be a symbolic link, and files are opened with `O_NOFOLLOW`. A record whose path breaks a rule makes the run fail before anything is written, naming the record; `--drop-unsafe-files` imports such records without their file instead. A new chat session whose id already has history in the shared checkpoint database (a deleted session's) is refused too.

The source database must be at the same migration version as the shared one (start the old instance on the same Open Notebook version first).

## Tests

- `tests/test_babel_multiuser_unit.py`: token verification, configuration, scopes, paths, job context (no database; runs in CI).
- `tests/babel_multiuser/`: isolation against a real SurrealDB 2.7 (database permissions, API routes, worker jobs, the per-person import). Skipped unless `BABEL_TEST_SURREAL_URL` is set:

```bash
docker run -d --name on-multiuser-surrealdb-test -p 127.0.0.1:18000:8000 \
  surrealdb/surrealdb:v2.7.0 start --user root --pass root memory
BABEL_TEST_SURREAL_URL=ws://127.0.0.1:18000/rpc uv run pytest tests/babel_multiuser
```

## Documents editor

Babel runs ONLYOFFICE Docs next to the instance, on its OWN address (`office.<Babel's host>`; Babel-platform `apps/notebook-host/src/office.ts`), never on the notebook's: a flaw in the editor can't reach a person's notebook. The frontend asks `GET /__office/status` on its own origin (answered by Babel's host, not by this API); when on, a source whose file is Word/Excel/PowerPoint shows **Open in editor** → `/sources/<id>/document`, which asks `GET /__office/open?source=<id>` for a one-time link `https://office.<host>/__office/editor#<ticket>` and frames it (sandboxed: no top navigation). That page, served by Babel's host on the office address, trades the ticket for that address's own session and the editor's settings, signed for that person's own file. Saves go from the editor to the host, which replaces the upload and calls `POST /api/sources/<id>/retry` with the person's token. Nothing here runs without Babel's host: the status call fails and the button stays hidden (`frontend/src/lib/office.ts`).

## Word sources: pictures and equations

content-core reads a `.docx` with python-docx, text only: the pictures and Word's equations (OMML) are dropped. When
pandoc is installed (the Docker image installs it), `open_notebook/babel/docx_media.py` reads a `.docx` instead
(`content_process` → `_read_docx`): `pandoc --sandbox --from=docx --to=commonmark_x-attributes-raw_html`, so the
equations come as `$…$` LaTeX (the source page renders them with KaTeX) and tables as pipe tables. The pictures pandoc
extracts are copied to the owner's `data/users/<owner>/media/<source key>/` as `img0001.png`… and linked as
`/api/sources/<id>/media/<name>`; that route serves only those names, only after the source loaded with the caller's
own access (SurrealDB permissions), with `nosniff` and `default-src 'none'`. Only raster pictures a browser shows are
kept (EMF/WMF/SVG, a picture the document links to elsewhere, more than 2000 or over 25 MB: their caption instead);
a new reading replaces the source's pictures whole, and deleting the source removes them. pandoc failing (or missing)
leaves the file to content-core as before. Tests: `tests/test_babel_docx_media.py` (the pandoc run is skipped where
pandoc is not installed).

## Known limits (phase 1)

- Transformation and podcast-profile pages don't mark which entries are shared defaults; editing one is refused with 403.
- The LangGraph chat checkpoints share one SQLite file; access is gated by the chat session record (owned), not by the file.
- Startup self-check counts rows per table as a probe user (a scan per table): startup time grows with data.
