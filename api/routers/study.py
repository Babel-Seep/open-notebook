"""Study plans: a programme of courses and topics, with progress and study time.

Errors are typed (`open_notebook.exceptions`) and reach the global handlers:
NotFoundError → 404, InvalidInputError → 400. Every request body is bounded
by the models below; the stored fields carry the same limits as ASSERTs
(open_notebook/study/schema.py).
"""

from datetime import date
from typing import Any, Dict, List, Literal, Optional

from fastapi import APIRouter, Query
from pydantic import BaseModel, ConfigDict, Field, field_validator

from open_notebook.study import service
from open_notebook.study.markdown_import import MAX_MARKDOWN_CHARS

router = APIRouter()

CourseStatus = Literal["planned", "next", "in_progress", "completed", "paused"]
TopicStatus = Literal["todo", "in_progress", "done", "review"]
Track = Literal["core", "optional"]


class _Body(BaseModel):
    model_config = ConfigDict(extra="forbid")


def _strip_required(value: Optional[str]) -> Optional[str]:
    if value is None:
        return None
    value = value.strip()
    if not value:
        raise ValueError("must not be empty")
    return value


class PlanCreate(_Body):
    title: str = Field(min_length=1, max_length=300)
    description: Optional[str] = Field(default=None, max_length=20_000)
    program_markdown: Optional[str] = Field(default=None, max_length=MAX_MARKDOWN_CHARS)
    weekly_hours: Optional[float] = Field(default=None, ge=0, le=168)

    _title = field_validator("title")(_strip_required)


class PlanUpdate(_Body):
    title: Optional[str] = Field(default=None, min_length=1, max_length=300)
    description: Optional[str] = Field(default=None, max_length=20_000)
    program_markdown: Optional[str] = Field(default=None, max_length=MAX_MARKDOWN_CHARS)
    weekly_hours: Optional[float] = Field(default=None, ge=0, le=168)
    archived: Optional[bool] = None

    _title = field_validator("title")(_strip_required)


class PlanImport(_Body):
    markdown: str = Field(min_length=1, max_length=MAX_MARKDOWN_CHARS)
    title: Optional[str] = Field(default=None, max_length=300)


class CourseCreate(_Body):
    code: Optional[str] = Field(default=None, max_length=32)
    title: str = Field(min_length=1, max_length=300)
    description: Optional[str] = Field(default=None, max_length=20_000)
    notes: Optional[str] = Field(default=None, max_length=50_000)
    difficulty: Optional[int] = Field(default=None, ge=1, le=5)
    hours_min: Optional[float] = Field(default=None, ge=0, le=100_000)
    hours_max: Optional[float] = Field(default=None, ge=0, le=100_000)
    priority: Optional[str] = Field(default=None, max_length=120)
    status: Optional[CourseStatus] = None
    status_note: Optional[str] = Field(default=None, max_length=120)
    track: Optional[Track] = None
    prerequisites: Optional[str] = Field(default=None, max_length=2_000)
    position: Optional[int] = Field(default=None, ge=0, le=100_000)

    _title = field_validator("title")(_strip_required)


class CourseUpdate(CourseCreate):
    title: Optional[str] = Field(default=None, min_length=1, max_length=300)  # type: ignore[assignment]
    # a notebook of the caller's to link, or null to unlink
    notebook_id: Optional[str] = Field(default=None, max_length=100)


class TopicCreate(_Body):
    title: str = Field(min_length=1, max_length=300)
    description: Optional[str] = Field(default=None, max_length=20_000)
    notes: Optional[str] = Field(default=None, max_length=50_000)
    status: Optional[TopicStatus] = None
    position: Optional[int] = Field(default=None, ge=0, le=100_000)

    _title = field_validator("title")(_strip_required)


class TopicUpdate(TopicCreate):
    title: Optional[str] = Field(default=None, min_length=1, max_length=300)  # type: ignore[assignment]


class SessionCreate(_Body):
    minutes: int = Field(ge=1, le=1440)
    studied_on: Optional[date] = None
    note: Optional[str] = Field(default=None, max_length=2_000)
    course_id: Optional[str] = Field(default=None, max_length=100)
    topic_id: Optional[str] = Field(default=None, max_length=100)


def _sent(body: BaseModel, required_non_null: tuple = ()) -> Dict[str, Any]:
    """Fields the client sent; null clears a field, except required ones."""
    data = body.model_dump(exclude_unset=True)
    for key in required_non_null:
        if key in data and data[key] is None:
            data.pop(key)
    return data


# ------------------------------------------------------------------ plans


@router.get("/study/plans")
async def list_plans() -> List[Dict[str, Any]]:
    return await service.list_plans()


@router.post("/study/plans")
async def create_plan(body: PlanCreate) -> Dict[str, Any]:
    return await service.create_plan(_sent(body))


@router.post("/study/plans/import")
async def import_plan(body: PlanImport) -> Dict[str, Any]:
    return await service.import_plan(body.markdown, body.title)


@router.get("/study/plans/{plan_id}")
async def get_plan(plan_id: str) -> Dict[str, Any]:
    return await service.get_plan(plan_id)


@router.patch("/study/plans/{plan_id}")
async def update_plan(plan_id: str, body: PlanUpdate) -> Dict[str, Any]:
    return await service.update_plan(plan_id, _sent(body, ("title", "archived")))


@router.delete("/study/plans/{plan_id}")
async def delete_plan(plan_id: str) -> Dict[str, bool]:
    await service.delete_plan(plan_id)
    return {"deleted": True}


# ---------------------------------------------------------------- courses


@router.post("/study/plans/{plan_id}/courses")
async def create_course(plan_id: str, body: CourseCreate) -> Dict[str, Any]:
    return await service.create_course(plan_id, _sent(body))


@router.patch("/study/courses/{course_id}")
async def update_course(course_id: str, body: CourseUpdate) -> Dict[str, Any]:
    return await service.update_course(
        course_id, _sent(body, ("title", "status", "track", "position"))
    )


@router.delete("/study/courses/{course_id}")
async def delete_course(course_id: str) -> Dict[str, Any]:
    plan_id = await service.delete_course(course_id)
    return await service.get_plan(plan_id)


@router.post("/study/courses/{course_id}/notebook")
async def create_course_notebook(course_id: str) -> Dict[str, Any]:
    return await service.create_course_notebook(course_id)


# ----------------------------------------------------------------- topics


@router.post("/study/courses/{course_id}/topics")
async def create_topic(course_id: str, body: TopicCreate) -> Dict[str, Any]:
    return await service.create_topic(course_id, _sent(body))


@router.patch("/study/topics/{topic_id}")
async def update_topic(topic_id: str, body: TopicUpdate) -> Dict[str, Any]:
    return await service.update_topic(
        topic_id, _sent(body, ("title", "status", "position"))
    )


@router.delete("/study/topics/{topic_id}")
async def delete_topic(topic_id: str) -> Dict[str, Any]:
    plan_id = await service.delete_topic(topic_id)
    return await service.get_plan(plan_id)


# --------------------------------------------------------------- sessions


@router.get("/study/plans/{plan_id}/sessions")
async def list_sessions(
    plan_id: str, limit: int = Query(200, ge=1, le=service.MAX_SESSIONS_LISTED)
) -> List[Dict[str, Any]]:
    return await service.list_sessions(plan_id, limit)


@router.post("/study/plans/{plan_id}/sessions")
async def create_session(plan_id: str, body: SessionCreate) -> Dict[str, Any]:
    data = _sent(body)
    if data.get("studied_on") is not None:
        data["studied_on"] = data["studied_on"].isoformat()
    return await service.create_session(plan_id, data)


@router.delete("/study/sessions/{session_id}")
async def delete_session(session_id: str) -> Dict[str, bool]:
    await service.delete_session(session_id)
    return {"deleted": True}
