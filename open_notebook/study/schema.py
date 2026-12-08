"""Tables of study plans: plan → courses → topics, and logged study sessions.

Defined at every API start, after upstream's numbered migrations and outside
them (like Babel's multi-user schema), so the `_sbl_migrations` version stays
upstream's and later upstream migrations apply cleanly. Every statement is
idempotent.

Tables start with `PERMISSIONS NONE`: in multi-user mode Babel's schema
(`open_notebook/babel/schema.py`) then restates them with the owner rules —
a person sees and changes only their own plans — and nothing is readable by a
user token before that runs. In single-user mode the API's system connection
ignores table permissions.

Links to the parent (`plan`, `course`) are READONLY: a course can't be moved
into another plan, nor a topic into another course, after it is created, so
the ownership checked on create stays true.
"""

from typing import List

STUDY_TABLES: List[str] = ["study_plan", "study_course", "study_topic", "study_session"]

COURSE_STATUSES = ("planned", "next", "in_progress", "completed", "paused")
TOPIC_STATUSES = ("todo", "in_progress", "done", "review")
TRACKS = ("core", "optional")


def _in(values: tuple) -> str:
    return "[" + ", ".join(f"'{v}'" for v in values) + "]"


def _timestamps(table: str) -> List[str]:
    return [
        f"DEFINE FIELD OVERWRITE created ON TABLE {table} TYPE datetime "
        "DEFAULT time::now() READONLY;",
        f"DEFINE FIELD OVERWRITE updated ON TABLE {table} TYPE datetime "
        "VALUE time::now();",
    ]


def _text(table: str, name: str, limit: int, optional: bool = True) -> str:
    kind = "option<string>" if optional else "string"
    check = (
        f"$value = NONE OR string::len($value) <= {limit}"
        if optional
        else f"string::len($value) > 0 AND string::len($value) <= {limit}"
    )
    return f"DEFINE FIELD OVERWRITE {name} ON TABLE {table} TYPE {kind} ASSERT {check};"


def study_schema_statements() -> List[str]:
    """DEFINE statements for the study tables (no secrets, no user input)."""
    s: List[str] = []
    for table in STUDY_TABLES:
        s.append(
            f"DEFINE TABLE IF NOT EXISTS {table} TYPE NORMAL SCHEMAFULL PERMISSIONS NONE;"
        )

    # study_plan
    s += [
        _text("study_plan", "title", 300, optional=False),
        _text("study_plan", "description", 20_000),
        _text("study_plan", "program_markdown", 500_000),
        "DEFINE FIELD OVERWRITE weekly_hours ON TABLE study_plan TYPE option<number> "
        "ASSERT $value = NONE OR ($value >= 0 AND $value <= 168);",
        "DEFINE FIELD OVERWRITE archived ON TABLE study_plan TYPE bool DEFAULT false;",
        *_timestamps("study_plan"),
    ]

    # study_course
    s += [
        "DEFINE FIELD OVERWRITE plan ON TABLE study_course TYPE record<study_plan> READONLY;",
        _text("study_course", "code", 32),
        _text("study_course", "title", 300, optional=False),
        _text("study_course", "description", 20_000),
        _text("study_course", "notes", 50_000),
        "DEFINE FIELD OVERWRITE difficulty ON TABLE study_course TYPE option<int> "
        "ASSERT $value = NONE OR ($value >= 1 AND $value <= 5);",
        "DEFINE FIELD OVERWRITE hours_min ON TABLE study_course TYPE option<number> "
        "ASSERT $value = NONE OR ($value >= 0 AND $value <= 100000);",
        "DEFINE FIELD OVERWRITE hours_max ON TABLE study_course TYPE option<number> "
        "ASSERT $value = NONE OR ($value >= 0 AND $value <= 100000);",
        _text("study_course", "priority", 120),
        "DEFINE FIELD OVERWRITE status ON TABLE study_course TYPE string "
        f"DEFAULT 'planned' ASSERT $value IN {_in(COURSE_STATUSES)};",
        _text("study_course", "status_note", 120),
        "DEFINE FIELD OVERWRITE track ON TABLE study_course TYPE string "
        f"DEFAULT 'core' ASSERT $value IN {_in(TRACKS)};",
        _text("study_course", "prerequisites", 2_000),
        "DEFINE FIELD OVERWRITE notebook ON TABLE study_course TYPE option<record<notebook>>;",
        "DEFINE FIELD OVERWRITE position ON TABLE study_course TYPE int DEFAULT 0;",
        # last time the person worked on it (a topic's status, a session):
        # «up next» falls back to the course in progress touched last
        "DEFINE FIELD OVERWRITE active_at ON TABLE study_course TYPE option<datetime>;",
        *_timestamps("study_course"),
        "DEFINE INDEX IF NOT EXISTS idx_study_course_plan ON TABLE study_course FIELDS plan;",
    ]

    # study_topic
    s += [
        "DEFINE FIELD OVERWRITE plan ON TABLE study_topic TYPE record<study_plan> READONLY;",
        "DEFINE FIELD OVERWRITE course ON TABLE study_topic TYPE record<study_course> READONLY;",
        _text("study_topic", "title", 300, optional=False),
        _text("study_topic", "description", 20_000),
        _text("study_topic", "notes", 50_000),
        "DEFINE FIELD OVERWRITE status ON TABLE study_topic TYPE string "
        f"DEFAULT 'todo' ASSERT $value IN {_in(TOPIC_STATUSES)};",
        "DEFINE FIELD OVERWRITE completed_at ON TABLE study_topic TYPE option<datetime>;",
        "DEFINE FIELD OVERWRITE position ON TABLE study_topic TYPE int DEFAULT 0;",
        *_timestamps("study_topic"),
        "DEFINE INDEX IF NOT EXISTS idx_study_topic_plan ON TABLE study_topic FIELDS plan;",
        "DEFINE INDEX IF NOT EXISTS idx_study_topic_course ON TABLE study_topic FIELDS course;",
    ]

    # study_session: time spent studying, optionally on one course / topic
    s += [
        "DEFINE FIELD OVERWRITE plan ON TABLE study_session TYPE record<study_plan> READONLY;",
        "DEFINE FIELD OVERWRITE course ON TABLE study_session "
        "TYPE option<record<study_course>> READONLY;",
        "DEFINE FIELD OVERWRITE topic ON TABLE study_session "
        "TYPE option<record<study_topic>> READONLY;",
        "DEFINE FIELD OVERWRITE studied_on ON TABLE study_session TYPE string "
        "ASSERT $value = /^\\d{4}-\\d{2}-\\d{2}$/;",
        "DEFINE FIELD OVERWRITE minutes ON TABLE study_session TYPE int "
        "ASSERT $value >= 1 AND $value <= 1440;",
        _text("study_session", "note", 2_000),
        *_timestamps("study_session"),
        "DEFINE INDEX IF NOT EXISTS idx_study_session_plan ON TABLE study_session FIELDS plan;",
        "DEFINE INDEX IF NOT EXISTS idx_study_session_course ON TABLE study_session FIELDS course;",
        "DEFINE INDEX IF NOT EXISTS idx_study_session_topic ON TABLE study_session FIELDS topic;",
        "DEFINE INDEX IF NOT EXISTS idx_study_course_notebook ON TABLE study_course FIELDS notebook;",
    ]
    return s


async def apply_study_schema() -> None:
    """Define the study tables. Runs on the system connection at startup."""
    from open_notebook.database.repository import db_connection

    async with db_connection() as connection:
        for statement in study_schema_statements():
            result = await connection.query(statement)
            if isinstance(result, str):
                raise RuntimeError(
                    f"Study schema statement failed ({statement}): {result}"
                )
