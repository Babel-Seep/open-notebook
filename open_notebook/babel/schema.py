"""SurrealDB schema for multi-user mode: the access method and permissions.

Applied by the API at every startup, after upstream's migrations, on the
system connection. Every statement is idempotent (OVERWRITE / IF NOT EXISTS),
and none goes through upstream's numbered migrations, so the
`_sbl_migrations` version stays upstream's and later upstream migrations
apply cleanly. Re-applying on each start also restores permissions that an
upstream migration redefining a table (DEFINE TABLE OVERWRITE) would reset.

Table permissions are set with `DEFINE TABLE OVERWRITE`, restating the
table's current definition (read from INFO FOR DB) with Babel's PERMISSIONS
clause. `ALTER TABLE ... PERMISSIONS` is not used: on SurrealDB 2.7 it
updates the stored definition (INFO shows it) but queries can keep using the
cached old one. After applying, `verify_schema()` checks the permissions
actually in force with a probe user token and refuses to start otherwise.

The access method is a RECORD access method that accepts Babel's externally
signed HS512 tokens and turns each into a record user `babel_user:<sub>`.
A `TYPE JWT` access method would accept the same tokens but authenticate
them as a database-level *system* user (role Viewer), which bypasses table
permissions entirely; see ADR-BABEL-001.
"""

from typing import Any, Dict, Iterable, List, Mapping

from loguru import logger

from open_notebook.babel.config import (
    ACCESS_NAME,
    JOB_OWNER_KEY,
    MAX_TOKEN_LIFETIME_SECONDS,
    get_jwt_key,
)

# A person's own data: visible and writable only by its owner.
USER_TABLES: List[str] = [
    "notebook",
    "source",
    "source_embedding",
    "source_insight",
    "note",
    "chat_session",
    "episode",
    # study plans (open_notebook/study): plan -> courses -> topics, sessions
    "study_plan",
    "study_course",
    "study_topic",
    "study_session",
]

# Graph edges between a person's records (RELATE in -> edge -> out).
USER_RELATIONS: List[str] = ["reference", "artifact", "refers_to"]

# Mixed tables: rows with no owner are global defaults (seeded by migrations
# or provisioned by Babel), readable by everyone and writable only by the
# system connection; rows with an owner are that person's own.
MIXED_TABLES: List[str] = ["transformation", "episode_profile", "speaker_profile"]

# Global configuration: read-only for users.
GLOBAL_TABLES: List[str] = ["model", "credential", "open_notebook"]

# System-only tables: no access at all for users.
SYSTEM_TABLES: List[str] = ["_sbl_migrations", "podcast_config"]

# The surreal-commands queue: written only by the system connection; a user
# may read the jobs submitted in their scope (status of their own sources and
# podcasts).
COMMAND_TABLE = "command"

ALL_COVERED_TABLES: List[str] = (
    USER_TABLES
    + USER_RELATIONS
    + MIXED_TABLES
    + GLOBAL_TABLES
    + SYSTEM_TABLES
    + [COMMAND_TABLE]
)

# Tables upstream's migrations define explicitly. Missing ones mean the
# migrations did not run; the schema is then refused rather than letting a
# DEFINE FIELD create the table implicitly with the wrong shape.
REQUIRED_TABLES: List[str] = (
    USER_TABLES + USER_RELATIONS + MIXED_TABLES + ["credential"]
)

_OWN = "owner = $token.sub"

# On create, a child row must point at a parent row the same person owns.
_CREATE_PARENT_CHECKS: Dict[str, str] = {
    "source_embedding": " AND source.owner = $token.sub",
    "source_insight": " AND source.owner = $token.sub",
    # a course only in an own plan, linked (if at all) to an own notebook
    "study_course": (
        " AND plan.owner = $token.sub"
        " AND (notebook = NONE OR notebook.owner = $token.sub)"
    ),
    # a topic only under an own course of the same own plan
    "study_topic": (
        " AND plan.owner = $token.sub AND course.owner = $token.sub"
        " AND course.plan = plan"
    ),
    # a session only in an own plan, on (if any) an own course of that plan and
    # an own topic of that course
    "study_session": (
        " AND plan.owner = $token.sub"
        " AND (course = NONE OR (course.owner = $token.sub AND course.plan = plan))"
        " AND (topic = NONE OR (topic.owner = $token.sub AND topic.course = course))"
    ),
}

# On update, links a person may change must still point at their own rows
# (the parent links themselves are READONLY in open_notebook/study/schema.py).
_UPDATE_CHECKS: Dict[str, str] = {
    "study_course": " AND (notebook = NONE OR notebook.owner = $token.sub)",
}
_RELATION_CHECK = " AND in.owner = $token.sub AND out.owner = $token.sub"

# Profile names were unique across the whole table; with private profiles
# they are unique per owner (globals share owner NONE), so two people can
# both keep a "My profile".
_PER_OWNER_UNIQUE_NAMES = {
    "episode_profile": "idx_episode_profile_name",
    "speaker_profile": "idx_speaker_profile_name",
}

# Fixed id of the synthetic user verify_schema() probes with. It never owns
# anything.
PROBE_OWNER = "00000000-0000-4000-8000-000000000000"


def table_permissions() -> Dict[str, str]:
    """The PERMISSIONS clause of every covered table."""
    perms: Dict[str, str] = {}
    for table in USER_TABLES:
        create_check = _OWN + _CREATE_PARENT_CHECKS.get(table, "")
        if table in _UPDATE_CHECKS:
            perms[table] = (
                f"PERMISSIONS FOR select, delete WHERE {_OWN} "
                f"FOR update WHERE {_OWN}{_UPDATE_CHECKS[table]} "
                f"FOR create WHERE {create_check}"
            )
            continue
        perms[table] = (
            f"PERMISSIONS FOR select, update, delete WHERE {_OWN} "
            f"FOR create WHERE {create_check}"
        )
    for table in USER_RELATIONS:
        perms[table] = (
            f"PERMISSIONS FOR select, update, delete WHERE {_OWN} "
            f"FOR create WHERE {_OWN}{_RELATION_CHECK}"
        )
    for table in MIXED_TABLES:
        perms[table] = (
            f"PERMISSIONS FOR select WHERE owner = NONE OR {_OWN} "
            f"FOR create, update, delete WHERE {_OWN}"
        )
    for table in GLOBAL_TABLES:
        perms[table] = "PERMISSIONS FOR select FULL FOR create, update, delete NONE"
    for table in SYSTEM_TABLES:
        perms[table] = "PERMISSIONS NONE"
    perms[COMMAND_TABLE] = (
        f"PERMISSIONS FOR select WHERE context.{JOB_OWNER_KEY} = $token.sub "
        "FOR create, update, delete NONE"
    )
    return perms


def overwrite_table_statement(table: str, definition: str, permissions: str) -> str:
    """Restate `definition` (from INFO FOR DB) with new permissions.

    INFO prints `DEFINE TABLE <name> TYPE ... SCHEMA... PERMISSIONS ...`;
    everything before PERMISSIONS (table type, relation ends, schema mode)
    is kept as is.
    """
    prefix = f"DEFINE TABLE {table} "
    marker = " PERMISSIONS "
    if not definition.startswith(prefix) or marker not in definition:
        raise RuntimeError(f"Unexpected definition of table {table}: {definition}")
    head = definition[len(prefix) : definition.index(marker)]
    # A comment, view or changefeed could hide the marker or need care;
    # none of upstream's tables has one. Refuse rather than guess.
    if any(word in head for word in (" COMMENT ", " AS ", "CHANGEFEED", "DROP")):
        raise RuntimeError(f"Unsupported definition of table {table}: {definition}")
    return f"DEFINE TABLE OVERWRITE {table} {head} {permissions};"


def _owner_field(table: str) -> str:
    # DEFAULT fills the owner from the authenticated token (NONE on the system
    # connection); READONLY makes it immutable once the row exists, for the
    # system connection too. The create permission refuses a row whose owner
    # is not the caller's.
    return (
        f"DEFINE FIELD OVERWRITE owner ON TABLE {table} "
        "TYPE option<string> DEFAULT $token.sub READONLY;"
    )


def uncovered_tables(existing_tables: Iterable[str]) -> List[str]:
    """Tables Babel's rules don't classify (own, mixed, global or system)."""
    return sorted(set(existing_tables) - set(ALL_COVERED_TABLES))


def _refuse_uncovered(existing_tables: Iterable[str]) -> None:
    # A table nobody classified could carry any permissions (an upstream
    # migration defining it PERMISSIONS FULL would expose it to every user).
    unknown = uncovered_tables(existing_tables)
    if unknown:
        raise RuntimeError(
            "Tables not covered by Babel's permission rules: "
            + ", ".join(unknown)
            + ". Classify them in open_notebook/babel/schema.py before starting "
            "in multi-user mode."
        )


def build_schema_statements(existing_tables: Mapping[str, str]) -> List[str]:
    """Owner fields, table permissions and indexes (no secrets).

    `existing_tables` maps table names to their INFO FOR DB definitions.
    Refuses tables that no rule covers.
    """
    _refuse_uncovered(existing_tables)
    missing = [table for table in REQUIRED_TABLES if table not in existing_tables]
    if missing:
        raise RuntimeError(
            "Babel schema needs upstream's migrations first; missing tables: "
            + ", ".join(missing)
        )
    stmts: List[str] = []
    for table, permissions in table_permissions().items():
        definition = existing_tables.get(table)
        if definition is None:
            # Implicit tables that have no row yet (`command` before the
            # first job): define them as SurrealDB would, permissions first.
            stmts.append(f"DEFINE TABLE {table} TYPE ANY SCHEMALESS {permissions};")
        else:
            stmts.append(overwrite_table_statement(table, definition, permissions))

    for table in USER_TABLES + USER_RELATIONS + MIXED_TABLES:
        stmts.append(_owner_field(table))

    for table, old_index in _PER_OWNER_UNIQUE_NAMES.items():
        stmts.append(f"REMOVE INDEX IF EXISTS {old_index} ON TABLE {table};")
        stmts.append(
            f"DEFINE INDEX IF NOT EXISTS babel_{table}_owner_name ON TABLE {table} "
            "FIELDS owner, name UNIQUE;"
        )
    return stmts


def build_access_statement(key: str) -> str:
    """DEFINE ACCESS for Babel user tokens. `key` must be validated hex."""
    return (
        f"DEFINE ACCESS OVERWRITE {ACCESS_NAME} ON DATABASE TYPE RECORD "
        f"WITH JWT ALGORITHM HS512 KEY '{key}' "
        "AUTHENTICATE { "
        "IF $token.babel_role != NONE OR $token.id != NONE "
        "OR !type::is::string($token.sub) OR !string::is::uuid($token.sub) "
        "OR $token.sub != string::lowercase($token.sub) "
        "OR !type::is::number($token.iat) OR !type::is::number($token.exp) "
        f"OR $token.exp - $token.iat > {MAX_TOKEN_LIFETIME_SECONDS} "
        "{ THROW 'Invalid Babel user token'; }; "
        "RETURN type::thing('babel_user', $token.sub); "
        "} "
        "DURATION FOR SESSION 15m;"
    )


def _check(result: Any, statement: str) -> Any:
    # The SDK returns an error message string instead of raising for some
    # statement failures.
    if isinstance(result, str):
        # Never echo the access statement: it carries the key.
        shown = "DEFINE ACCESS" if "DEFINE ACCESS" in statement else statement
        raise RuntimeError(f"Babel schema statement failed ({shown}): {result}")
    return result


async def apply_schema() -> None:
    """Define the access method and permissions, then verify them.

    Must run in the system scope, after upstream's migrations.
    """
    from open_notebook.database.repository import db_connection

    key = get_jwt_key()
    async with db_connection() as connection:
        info = _check(await connection.query("INFO FOR DB;"), "INFO FOR DB")
        tables = dict((info or {}).get("tables", {})) if isinstance(info, dict) else {}
        statements = build_schema_statements(tables) + [build_access_statement(key)]
        for statement in statements:
            _check(await connection.query(statement), statement)
    await verify_schema()
    logger.info(
        f"Babel multi-user schema applied: access method '{ACCESS_NAME}', "
        f"permissions on {len(ALL_COVERED_TABLES)} tables"
    )


async def _count(query: str) -> int:
    from open_notebook.database.repository import repo_query

    rows = await repo_query(query)
    return int(rows[0]["n"]) if rows else 0


async def verify_schema() -> None:
    """Check the permissions in force with a probe user that owns nothing.

    The probe must see exactly the global rows the system sees and none of
    anybody's own rows. Raises RuntimeError otherwise. Runs from the system
    scope and opens a user scope for the probe.
    """
    from open_notebook.babel.context import user_scope

    global_queries = {
        f"{table} (global)": f"SELECT count() AS n FROM {table} GROUP ALL"
        for table in GLOBAL_TABLES
    }
    for table in MIXED_TABLES:
        global_queries[f"{table} (defaults)"] = (
            f"SELECT count() AS n FROM {table} WHERE owner = NONE GROUP ALL"
        )
    private_queries = {
        table: f"SELECT count() AS n FROM {table} GROUP ALL"
        for table in USER_TABLES + USER_RELATIONS + SYSTEM_TABLES + [COMMAND_TABLE]
    }

    from open_notebook.database.repository import repo_query

    info = await repo_query("INFO FOR DB;")
    tables: Dict[str, Any] = (
        (info or {}).get("tables", {}) if isinstance(info, dict) else {}
    )
    _refuse_uncovered(tables)

    expected = {name: await _count(q) for name, q in global_queries.items()}
    problems: List[str] = []
    with user_scope(PROBE_OWNER):
        for name, query in global_queries.items():
            seen = await _count(query)
            if seen != expected[name]:
                problems.append(f"{name}: user sees {seen} of {expected[name]} rows")
        for name, query in private_queries.items():
            seen = await _count(query)
            if seen:
                problems.append(f"{name}: user sees {seen} rows it does not own")
    if problems:
        raise RuntimeError("Babel permissions are not in force: " + "; ".join(problems))
