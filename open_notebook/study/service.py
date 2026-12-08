"""Study plans: storage and the numbers the pages show.

Every query binds its values as parameters. In Babel's multi-user mode every
query runs with the caller's token, so SurrealDB's permissions limit it to the
caller's own rows (see `open_notebook/babel/schema.py`); the checks here
(parent belongs to the same plan, linked notebook visible) keep the data
consistent and give clean 404s, they are not the isolation boundary.
"""

import re
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, Iterable, List, Optional

from surrealdb import RecordID  # type: ignore

from open_notebook.database.repository import repo_query
from open_notebook.exceptions import InvalidInputError, NotFoundError
from open_notebook.study.markdown_import import ParsedPlan, parse_programme
from open_notebook.study.schema import COURSE_STATUSES, TOPIC_STATUSES, TRACKS

_KEY = re.compile(r"^[A-Za-z0-9_]{1,64}$")

# Fields a client may change, per table (everything else is fixed or derived).
PLAN_FIELDS = ("title", "description", "program_markdown", "weekly_hours", "archived")
COURSE_FIELDS = (
    "code",
    "title",
    "description",
    "notes",
    "difficulty",
    "hours_min",
    "hours_max",
    "priority",
    "status",
    "status_note",
    "track",
    "prerequisites",
    "position",
)
TOPIC_FIELDS = ("title", "description", "notes", "status", "position")
SESSION_FIELDS = ("studied_on", "minutes", "note")

MAX_SESSIONS_LISTED = 500


def record(table: str, value: str) -> RecordID:
    """`table:key` or a bare key → RecordID of that table; anything else is refused."""
    if not isinstance(value, str) or not value:
        raise InvalidInputError(f"Invalid {table} id")
    key = value
    if ":" in value:
        prefix, _, key = value.partition(":")
        if prefix != table:
            raise InvalidInputError(f"Invalid {table} id")
    if not _KEY.match(key):
        raise InvalidInputError(f"Invalid {table} id")
    return RecordID(table, key)


def _iso(value: Any) -> Any:
    if isinstance(value, datetime):
        if value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)
        return value.isoformat()
    return value


def _clean(row: Dict[str, Any]) -> Dict[str, Any]:
    out = {}
    for key, value in row.items():
        if key == "owner":
            continue
        if isinstance(value, RecordID):
            value = str(value)
        out[key] = _iso(value)
    return out


def _rows(result: Any) -> List[Dict[str, Any]]:
    if result is None:
        return []
    if isinstance(result, dict):
        return [result]
    return [r for r in result if isinstance(r, dict)]


async def _next_position(table: str, parent: str, rid: RecordID) -> int:
    # `table` and `parent` are fixed names from this module, never user input.
    result = await repo_query(
        f"SELECT VALUE position FROM {table} WHERE {parent} = $id "
        "ORDER BY position DESC LIMIT 1",
        {"id": rid},
    )
    values = result if isinstance(result, list) else []
    last = values[0] if values else None
    return last + 1 if isinstance(last, int) else 0


async def _one(query: str, vars: Dict[str, Any], what: str) -> Dict[str, Any]:
    rows = _rows(await repo_query(query, vars))
    if not rows:
        raise NotFoundError(f"{what} not found")
    return rows[0]


def _changes(data: Dict[str, Any], allowed: Iterable[str]) -> Dict[str, Any]:
    """Only the allowed keys the client actually sent (None clears a field)."""
    return {k: v for k, v in data.items() if k in allowed}


def _check_choice(value: Any, choices: tuple, what: str) -> None:
    if value is not None and value not in choices:
        raise InvalidInputError(f"Invalid {what}: {value}")


def _check_hours(fields: Dict[str, Any]) -> None:
    low, high = fields.get("hours_min"), fields.get("hours_max")
    if low is not None and high is not None and low > high:
        raise InvalidInputError("hours_min can't be greater than hours_max")


# ---------------------------------------------------------------- plans


def _remaining(course: Dict[str, Any], done: int, total: int) -> tuple:
    if course.get("status") == "completed":
        return 0.0, 0.0
    left = 1.0 - (done / total) if total else 1.0
    low = course.get("hours_min")
    high = course.get("hours_max")
    return (
        (low or 0.0) * left,
        (high if high is not None else (low or 0.0)) * left,
    )


def focus_course(courses: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """The course to work on now: the one marked next, else the course in
    progress worked on last (`active_at`), else the first in progress."""
    marked = next((c for c in courses if c.get("status") == "next"), None)
    if marked:
        return marked
    started = [c for c in courses if c.get("status") == "in_progress"]
    if not started:
        return None
    touched = [c for c in started if c.get("active_at")]
    if touched:
        return max(touched, key=lambda c: str(c["active_at"]))
    return started[0]


def _track_stats(courses: List[Dict[str, Any]], track: str) -> Dict[str, Any]:
    picked = [c for c in courses if c.get("track", "core") == track]
    topics_total = sum(c["topics_total"] for c in picked)
    topics_done = sum(c["topics_done"] for c in picked)
    remaining = [_remaining(c, c["topics_done"], c["topics_total"]) for c in picked]
    return {
        "courses_total": len(picked),
        "courses_completed": sum(1 for c in picked if c.get("status") == "completed"),
        "topics_total": topics_total,
        "topics_done": topics_done,
        "hours_remaining_min": round(sum(r[0] for r in remaining), 1),
        "hours_remaining_max": round(sum(r[1] for r in remaining), 1),
        "minutes_logged": sum(c["minutes_logged"] for c in picked),
    }


async def list_plans() -> List[Dict[str, Any]]:
    plans = _rows(
        await repo_query(
            "SELECT id, title, description, weekly_hours, archived, created, updated "
            "FROM study_plan ORDER BY updated DESC"
        )
    )
    if not plans:
        return []
    # only the listed plans' rows, through the plan indexes (never a scan of
    # everybody's rows filtered by permission)
    plan_ids = [record("study_plan", str(p["id"])) for p in plans]
    courses = _rows(
        await repo_query(
            "SELECT id, plan, code, title, status, track, hours_min, hours_max, position, "
            "active_at "
            "FROM study_course WHERE plan IN $plans ORDER BY position",
            {"plans": plan_ids},
        )
    )
    topic_counts = _rows(
        await repo_query(
            "SELECT course, status, count() AS n FROM study_topic WHERE plan IN $plans "
            "GROUP BY course, status",
            {"plans": plan_ids},
        )
    )
    minutes = _rows(
        await repo_query(
            "SELECT plan, course, math::sum(minutes) AS minutes FROM study_session "
            "WHERE plan IN $plans GROUP BY plan, course",
            {"plans": plan_ids},
        )
    )
    per_course: Dict[str, Dict[str, int]] = {}
    for row in topic_counts:
        counts = per_course.setdefault(str(row["course"]), {"total": 0, "done": 0})
        counts["total"] += int(row.get("n") or 0)
        if row.get("status") == "done":
            counts["done"] += int(row.get("n") or 0)
    minutes_by_plan: Dict[str, int] = {}
    minutes_by_course: Dict[str, int] = {}
    for row in minutes:
        m = int(row.get("minutes") or 0)
        minutes_by_plan[str(row["plan"])] = minutes_by_plan.get(str(row["plan"]), 0) + m
        if row.get("course") is not None:
            minutes_by_course[str(row["course"])] = m
    by_plan: Dict[str, List[Dict[str, Any]]] = {}
    for course in courses:
        counts = per_course.get(str(course["id"]), {"total": 0, "done": 0})
        course = _clean(course)
        course["topics_total"] = counts["total"]
        course["topics_done"] = counts["done"]
        course["minutes_logged"] = minutes_by_course.get(str(course["id"]), 0)
        by_plan.setdefault(str(course["plan"]), []).append(course)

    out = []
    for plan in plans:
        plan = _clean(plan)
        plan_courses = by_plan.get(plan["id"], [])
        focus = focus_course(plan_courses)
        plan["core"] = _track_stats(plan_courses, "core")
        plan["optional"] = _track_stats(plan_courses, "optional")
        plan["minutes_logged"] = minutes_by_plan.get(plan["id"], 0)
        plan["focus_course"] = (
            {"id": focus["id"], "code": focus.get("code"), "title": focus.get("title")}
            if focus
            else None
        )
        out.append(plan)
    return out


async def _create(table: str, data: Dict[str, Any]) -> Dict[str, Any]:
    # `table` is one of the fixed study tables, never user input.
    content = {k: v for k, v in data.items() if v is not None}
    rows = _rows(await repo_query(f"CREATE {table} CONTENT $data", {"data": content}))
    if not rows:
        raise NotFoundError(f"Could not create {table}")
    return rows[0]


async def create_plan(fields: Dict[str, Any]) -> Dict[str, Any]:
    data = _changes(fields, PLAN_FIELDS)
    data.setdefault("archived", False)
    row = await _create("study_plan", data)
    return await get_plan(str(row["id"]))


async def _update(rid: RecordID, changes: Dict[str, Any], what: str) -> Dict[str, Any]:
    if not changes:
        return await _one("SELECT * FROM ONLY $id", {"id": rid}, what)
    rows = _rows(
        await repo_query("UPDATE $id MERGE $data", {"id": rid, "data": changes})
    )
    if not rows:
        raise NotFoundError(f"{what} not found")
    return rows[0]


async def update_plan(plan_id: str, fields: Dict[str, Any]) -> Dict[str, Any]:
    rid = record("study_plan", plan_id)
    await _update(rid, _changes(fields, PLAN_FIELDS), "Study plan")
    return await get_plan(plan_id)


async def delete_plan(plan_id: str) -> None:
    rid = record("study_plan", plan_id)
    await _one("SELECT id FROM ONLY $id", {"id": rid}, "Study plan")
    await repo_query(
        "DELETE study_session WHERE plan = $id; DELETE study_topic WHERE plan = $id; "
        "DELETE study_course WHERE plan = $id; DELETE $id;",
        {"id": rid},
    )


async def get_plan(plan_id: str) -> Dict[str, Any]:
    rid = record("study_plan", plan_id)
    plan = _clean(await _one("SELECT * FROM ONLY $id", {"id": rid}, "Study plan"))
    courses = [
        _clean(c)
        for c in _rows(
            await repo_query(
                "SELECT * FROM study_course WHERE plan = $id ORDER BY position, created",
                {"id": rid},
            )
        )
    ]
    topics = [
        _clean(t)
        for t in _rows(
            await repo_query(
                "SELECT * FROM study_topic WHERE plan = $id ORDER BY position, created",
                {"id": rid},
            )
        )
    ]
    minutes = _rows(
        await repo_query(
            "SELECT course, topic, math::sum(minutes) AS minutes FROM study_session "
            "WHERE plan = $id GROUP BY course, topic",
            {"id": rid},
        )
    )
    since = (date.today() - timedelta(days=6)).isoformat()
    recent = _rows(
        await repo_query(
            "SELECT math::sum(minutes) AS minutes FROM study_session "
            "WHERE plan = $id AND studied_on >= $since GROUP ALL",
            {"id": rid, "since": since},
        )
    )
    notebook_ids = [
        record("notebook", c["notebook"]) for c in courses if c.get("notebook")
    ]
    names: Dict[str, str] = {}
    if notebook_ids:
        # only the caller's own notebooks are visible: a link to anything else
        # (or a deleted notebook) shows as a missing notebook
        for row in _rows(
            await repo_query(
                "SELECT id, name FROM notebook WHERE id IN $ids", {"ids": notebook_ids}
            )
        ):
            names[str(row["id"])] = row.get("name") or ""

    by_course: Dict[str, int] = {}
    by_topic: Dict[str, int] = {}
    total_minutes = 0
    for row in minutes:
        m = int(row.get("minutes") or 0)
        total_minutes += m
        if row.get("course") is not None:
            key = str(row["course"])
            by_course[key] = by_course.get(key, 0) + m
        if row.get("topic") is not None:
            key = str(row["topic"])
            by_topic[key] = by_topic.get(key, 0) + m

    topics_by_course: Dict[str, List[Dict[str, Any]]] = {}
    for topic in topics:
        topic["minutes_logged"] = by_topic.get(topic["id"], 0)
        topics_by_course.setdefault(topic["course"], []).append(topic)

    for course in courses:
        course_topics = topics_by_course.get(course["id"], [])
        course["topics"] = course_topics
        course["topics_total"] = len(course_topics)
        course["topics_done"] = sum(
            1 for t in course_topics if t.get("status") == "done"
        )
        course["minutes_logged"] = by_course.get(course["id"], 0)
        notebook = course.pop("notebook", None)
        course["notebook_id"] = notebook
        course["notebook_name"] = names.get(notebook) if notebook else None
        course["notebook_missing"] = bool(notebook) and notebook not in names

    plan["courses"] = courses
    plan["core"] = _track_stats(courses, "core")
    plan["optional"] = _track_stats(courses, "optional")
    plan["minutes_logged"] = total_minutes
    plan["minutes_last_7_days"] = int((recent[0].get("minutes") if recent else 0) or 0)
    return plan


async def import_plan(markdown: str, title: Optional[str] = None) -> Dict[str, Any]:
    parsed: ParsedPlan = parse_programme(markdown)
    plan = await _create(
        "study_plan",
        {
            "title": (title or "").strip() or parsed.title,
            "description": parsed.description,
            "program_markdown": markdown,
            "archived": False,
        },
    )
    plan_rid = record("study_plan", str(plan["id"]))
    try:
        now = datetime.now(timezone.utc)
        for position, course in enumerate(parsed.courses):
            created = await _create(
                "study_course",
                {
                    "plan": plan_rid,
                    "position": position,
                    "code": course.code,
                    "title": course.title,
                    "description": course.description,
                    "difficulty": course.difficulty,
                    "hours_min": course.hours_min,
                    "hours_max": course.hours_max,
                    "priority": course.priority,
                    "status": course.status,
                    "status_note": course.status_note,
                    "track": course.track,
                    "prerequisites": course.prerequisites,
                },
            )
            if not course.topics:
                continue
            course_rid = record("study_course", str(created["id"]))
            rows = []
            for index, topic in enumerate(course.topics):
                row: Dict[str, Any] = {
                    "plan": plan_rid,
                    "course": course_rid,
                    "position": index,
                    "title": topic.title,
                    "status": "done" if topic.done else "todo",
                }
                if topic.description:
                    row["description"] = topic.description
                if topic.done:
                    row["completed_at"] = now
                rows.append(row)
            await repo_query("INSERT INTO study_topic $rows", {"rows": rows})
    except Exception:
        await delete_plan(str(plan["id"]))
        raise
    return await get_plan(str(plan["id"]))


# ---------------------------------------------------------------- courses


async def _plan_of_course(course_rid: RecordID) -> Dict[str, Any]:
    return await _one(
        "SELECT id, plan, code, title, status, notebook, hours_min, hours_max "
        "FROM ONLY $id",
        {"id": course_rid},
        "Course",
    )


def _validate_course_fields(fields: Dict[str, Any]) -> None:
    _check_choice(fields.get("status"), COURSE_STATUSES, "course status")
    _check_choice(fields.get("track"), TRACKS, "track")
    _check_hours(fields)


async def create_course(plan_id: str, fields: Dict[str, Any]) -> Dict[str, Any]:
    plan_rid = record("study_plan", plan_id)
    await _one("SELECT id FROM ONLY $id", {"id": plan_rid}, "Study plan")
    data = _changes(fields, COURSE_FIELDS)
    _validate_course_fields(data)
    if data.get("position") is None:
        data["position"] = await _next_position("study_course", "plan", plan_rid)
    data["plan"] = plan_rid
    await _create("study_course", data)
    return await get_plan(plan_id)


async def _notebook_link(notebook_id: Optional[str]) -> Optional[RecordID]:
    if not notebook_id:
        return None
    rid = record("notebook", notebook_id)
    await _one("SELECT id FROM ONLY $id", {"id": rid}, "Notebook")
    return rid


async def update_course(course_id: str, fields: Dict[str, Any]) -> Dict[str, Any]:
    rid = record("study_course", course_id)
    current = await _plan_of_course(rid)
    changes = _changes(fields, COURSE_FIELDS)
    _validate_course_fields(changes)
    if "hours_min" in changes or "hours_max" in changes:
        merged = {
            "hours_min": changes.get("hours_min", current.get("hours_min")),
            "hours_max": changes.get("hours_max", current.get("hours_max")),
        }
        _check_hours(merged)
    if "notebook_id" in fields:
        # linked only to a notebook the caller can see (their own)
        changes["notebook"] = await _notebook_link(fields.get("notebook_id"))
    await _update(rid, changes, "Course")
    return await get_plan(str(current["plan"]))


async def delete_course(course_id: str) -> str:
    rid = record("study_course", course_id)
    current = await _plan_of_course(rid)
    await repo_query(
        "DELETE study_session WHERE course = $id; DELETE study_topic WHERE course = $id; "
        "DELETE $id;",
        {"id": rid},
    )
    return str(current["plan"])


async def create_course_notebook(course_id: str) -> Dict[str, Any]:
    """A new notebook for the course (its sources, notes and chat), linked to it."""
    from open_notebook.domain.notebook import Notebook

    rid = record("study_course", course_id)
    current = await _plan_of_course(rid)
    if current.get("notebook"):
        existing = _rows(
            await repo_query(
                "SELECT id FROM $nb",
                {"nb": record("notebook", str(current["notebook"]))},
            )
        )
        if existing:
            raise InvalidInputError("This course already has a notebook")
    plan = await _one(
        "SELECT title FROM ONLY $id",
        {"id": record("study_plan", str(current["plan"]))},
        "Study plan",
    )
    name = " — ".join(p for p in (current.get("code"), current.get("title")) if p)
    notebook = Notebook(name=name[:300] or "—", description=plan.get("title") or "")
    await notebook.save()
    if not notebook.id:
        raise NotFoundError("Could not create the notebook")
    await _update(rid, {"notebook": record("notebook", notebook.id)}, "Course")
    return await get_plan(str(current["plan"]))


# ---------------------------------------------------------------- topics


async def create_topic(course_id: str, fields: Dict[str, Any]) -> Dict[str, Any]:
    course_rid = record("study_course", course_id)
    course = await _plan_of_course(course_rid)
    data = _changes(fields, TOPIC_FIELDS)
    _check_choice(data.get("status"), TOPIC_STATUSES, "topic status")
    if data.get("position") is None:
        data["position"] = await _next_position("study_topic", "course", course_rid)
    if data.get("status") == "done":
        data["completed_at"] = datetime.now(timezone.utc)
    data["plan"] = record("study_plan", str(course["plan"]))
    data["course"] = course_rid
    await _create("study_topic", data)
    status = data.get("status")
    if status and status != "todo":
        await _course_worked_on(course_rid, started=True)
    return await get_plan(str(course["plan"]))


async def _course_worked_on(course_rid: RecordID, started: bool) -> None:
    """Note when a course was last worked on; starting a topic (or logging time)
    on a course still to study puts the course in progress."""
    await repo_query("UPDATE $id SET active_at = time::now()", {"id": course_rid})
    if started:
        await repo_query(
            "UPDATE $id SET status = 'in_progress' WHERE status IN ['planned', 'next']",
            {"id": course_rid},
        )


async def update_topic(topic_id: str, fields: Dict[str, Any]) -> Dict[str, Any]:
    rid = record("study_topic", topic_id)
    current = await _one(
        "SELECT id, plan, course, status FROM ONLY $id", {"id": rid}, "Topic"
    )
    changes = _changes(fields, TOPIC_FIELDS)
    _check_choice(changes.get("status"), TOPIC_STATUSES, "topic status")
    status = changes.get("status")
    if status is not None and status != current.get("status"):
        changes["completed_at"] = (
            datetime.now(timezone.utc) if status == "done" else None
        )
    await _update(rid, changes, "Topic")
    if status is not None and status != current.get("status"):
        await _course_worked_on(
            record("study_course", str(current["course"])), started=status != "todo"
        )
    return await get_plan(str(current["plan"]))


async def delete_topic(topic_id: str) -> str:
    rid = record("study_topic", topic_id)
    current = await _one("SELECT id, plan FROM ONLY $id", {"id": rid}, "Topic")
    await repo_query("DELETE study_session WHERE topic = $id; DELETE $id;", {"id": rid})
    return str(current["plan"])


# ---------------------------------------------------------------- sessions


async def list_sessions(plan_id: str, limit: int = 200) -> List[Dict[str, Any]]:
    rid = record("study_plan", plan_id)
    await _one("SELECT id FROM ONLY $id", {"id": rid}, "Study plan")
    limit = max(1, min(int(limit), MAX_SESSIONS_LISTED))
    rows = _rows(
        await repo_query(
            "SELECT id, course, topic, studied_on, minutes, note, created, "
            "course.code AS course_code, course.title AS course_title, "
            "topic.title AS topic_title FROM study_session WHERE plan = $id "
            "ORDER BY studied_on DESC, created DESC LIMIT $limit",
            {"id": rid, "limit": limit},
        )
    )
    return [_clean(r) for r in rows]


async def create_session(plan_id: str, fields: Dict[str, Any]) -> Dict[str, Any]:
    plan_rid = record("study_plan", plan_id)
    await _one("SELECT id FROM ONLY $id", {"id": plan_rid}, "Study plan")
    data = _changes(fields, SESSION_FIELDS)
    data["plan"] = plan_rid
    if not data.get("studied_on"):
        data["studied_on"] = date.today().isoformat()
    course_id = fields.get("course_id")
    topic_id = fields.get("topic_id")
    if topic_id and not course_id:
        raise InvalidInputError("A topic needs its course")
    if course_id:
        course_rid = record("study_course", course_id)
        await _one(
            "SELECT id FROM ONLY $id WHERE plan = $plan",
            {"id": course_rid, "plan": plan_rid},
            "Course",
        )
        data["course"] = course_rid
        if topic_id:
            topic_rid = record("study_topic", topic_id)
            await _one(
                "SELECT id FROM ONLY $id WHERE course = $course",
                {"id": topic_rid, "course": course_rid},
                "Topic",
            )
            data["topic"] = topic_rid
    row = await _create("study_session", data)
    if course_id:
        await _course_worked_on(data["course"], started=True)
    return _clean(row)


async def delete_session(session_id: str) -> None:
    rid = record("study_session", session_id)
    await _one("SELECT id FROM ONLY $id", {"id": rid}, "Study session")
    await repo_query("DELETE $id", {"id": rid})
