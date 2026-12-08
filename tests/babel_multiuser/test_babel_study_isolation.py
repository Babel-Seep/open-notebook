"""Study plans in multi-user mode: each person sees and changes only their own.

Through the real multi-user app (API routes) and directly on SurrealDB with
user tokens (the permission rules themselves), on a real SurrealDB 2.7.
"""

from pathlib import Path
from typing import Any, Dict

import httpx
import pytest
import pytest_asyncio
from surrealdb import RecordID

from babel_multiuser.support import USER_A, USER_B, MultiUserEnv, requires_surreal

pytestmark = [requires_surreal, pytest.mark.asyncio(loop_scope="module")]

PROGRAMME = (
    Path(__file__).parent.parent / "fixtures" / "study_programme.md"
).read_text(encoding="utf-8")


def client(mu: MultiUserEnv) -> httpx.AsyncClient:
    return httpx.AsyncClient(
        transport=httpx.ASGITransport(app=mu.app), base_url="http://test"
    )


def rows(value: Any):
    if isinstance(value, str):
        raise AssertionError(value)
    if value is None:
        return []
    return value if isinstance(value, list) else [value]


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def world(mu: MultiUserEnv) -> Dict[str, Any]:
    """A imports the programme; B has a notebook and a plan of its own."""
    w: Dict[str, Any] = {}
    async with client(mu) as c:
        a, b = mu.headers(USER_A), mu.headers(USER_B)
        r = await c.post(
            "/api/study/plans/import", headers=a, json={"markdown": PROGRAMME}
        )
        assert r.status_code == 200, r.text
        plan = r.json()
        w["plan"] = plan
        w["course"] = plan["courses"][3]  # ST04
        w["topic"] = w["course"]["topics"][0]
        r = await c.post(
            "/api/notebooks", headers=b, json={"name": "B nebula", "description": "b"}
        )
        assert r.status_code == 200, r.text
        w["b_notebook"] = r.json()["id"]
        r = await c.post("/api/study/plans", headers=b, json={"title": "B plan"})
        assert r.status_code == 200, r.text
        w["b_plan"] = r.json()
        r = await c.post(
            f"/api/study/plans/{w['b_plan']['id']}/courses",
            headers=b,
            json={"code": "B1", "title": "B course"},
        )
        assert r.status_code == 200, r.text
        w["b_course"] = r.json()["courses"][0]
    return w


async def test_import_builds_the_whole_plan(world: Dict[str, Any]):
    plan = world["plan"]
    assert plan["title"] == "Applied Statistics Programme"
    assert len(plan["courses"]) == 6
    assert plan["core"]["courses_total"] == 5
    assert plan["core"]["courses_completed"] == 1
    assert plan["core"]["topics_done"] == 4
    assert plan["core"]["topics_total"] == 18
    assert plan["optional"]["topics_total"] == 2
    assert plan["core"]["hours_remaining_min"] == 85
    assert plan["core"]["hours_remaining_max"] == 120
    assert plan["program_markdown"] == PROGRAMME


async def test_progress_sessions_and_notebook(mu: MultiUserEnv, world: Dict[str, Any]):
    a = mu.headers(USER_A)
    course, topic = world["course"], world["topic"]
    async with client(mu) as c:
        r = await c.patch(
            f"/api/study/topics/{topic['id']}", headers=a, json={"status": "done"}
        )
        assert r.status_code == 200, r.text
        st04 = next(x for x in r.json()["courses"] if x["id"] == course["id"])
        assert st04["topics_done"] == 1
        assert st04["status"] == "in_progress"  # was «next»
        assert next(t for t in st04["topics"] if t["id"] == topic["id"])["completed_at"]
        assert st04["active_at"]
        # ST02 was already in progress; ST04, worked on last, is the one up next
        r = await c.get("/api/study/plans", headers=a)
        assert r.json()[0]["focus_course"]["code"] == "ST04"

        r = await c.post(
            f"/api/study/plans/{world['plan']['id']}/sessions",
            headers=a,
            json={
                "minutes": 90,
                "course_id": course["id"],
                "topic_id": topic["id"],
                "note": "CAPM",
            },
        )
        assert r.status_code == 200, r.text
        r = await c.get(f"/api/study/plans/{world['plan']['id']}", headers=a)
        plan = r.json()
        assert plan["minutes_logged"] == 90
        assert plan["minutes_last_7_days"] == 90
        assert (
            next(x for x in plan["courses"] if x["id"] == course["id"])[
                "minutes_logged"
            ]
            == 90
        )
        r = await c.get(f"/api/study/plans/{world['plan']['id']}/sessions", headers=a)
        assert [s["course_code"] for s in r.json()] == ["ST04"]

        r = await c.post(f"/api/study/courses/{course['id']}/notebook", headers=a)
        assert r.status_code == 200, r.text
        linked = next(x for x in r.json()["courses"] if x["id"] == course["id"])
        assert linked["notebook_name"] == "ST04 — Inference"
        r = await c.get("/api/notebooks", headers=a)
        assert linked["notebook_id"] in {n["id"] for n in r.json()}

        # a topic of another course can't be logged under this one
        other = world["plan"]["courses"][0]["topics"][0]
        r = await c.post(
            f"/api/study/plans/{world['plan']['id']}/sessions",
            headers=a,
            json={"minutes": 10, "course_id": course["id"], "topic_id": other["id"]},
        )
        assert r.status_code == 404


async def test_b_sees_nothing_of_a(mu: MultiUserEnv, world: Dict[str, Any]):
    b = mu.headers(USER_B)
    plan = world["plan"]
    async with client(mu) as c:
        r = await c.get("/api/study/plans", headers=b)
        assert [p["id"] for p in r.json()] == [world["b_plan"]["id"]]
        assert r.json()[0]["core"]["topics_total"] == 0
        assert (
            await c.get(f"/api/study/plans/{plan['id']}", headers=b)
        ).status_code == 404
        r = await c.get(f"/api/study/plans/{plan['id']}/sessions", headers=b)
        assert r.status_code == 404


async def test_b_cannot_change_or_delete_a(mu: MultiUserEnv, world: Dict[str, Any]):
    b = mu.headers(USER_B)
    plan, course, topic = world["plan"], world["course"], world["topic"]
    async with client(mu) as c:
        calls = [
            c.patch(
                f"/api/study/plans/{plan['id']}", headers=b, json={"title": "pwned"}
            ),
            c.delete(f"/api/study/plans/{plan['id']}", headers=b),
            c.post(
                f"/api/study/plans/{plan['id']}/courses", headers=b, json={"title": "x"}
            ),
            c.patch(
                f"/api/study/courses/{course['id']}", headers=b, json={"title": "pwned"}
            ),
            c.delete(f"/api/study/courses/{course['id']}", headers=b),
            c.post(f"/api/study/courses/{course['id']}/notebook", headers=b),
            c.post(
                f"/api/study/courses/{course['id']}/topics",
                headers=b,
                json={"title": "x"},
            ),
            c.patch(
                f"/api/study/topics/{topic['id']}", headers=b, json={"status": "todo"}
            ),
            c.delete(f"/api/study/topics/{topic['id']}", headers=b),
            c.post(
                f"/api/study/plans/{plan['id']}/sessions",
                headers=b,
                json={"minutes": 5},
            ),
            # B's own plan, A's course: refused too
            c.post(
                f"/api/study/plans/{world['b_plan']['id']}/sessions",
                headers=b,
                json={"minutes": 5, "course_id": course["id"]},
            ),
        ]
        for call in calls:
            r = await call
            assert r.status_code == 404, (r.request.method, r.request.url, r.text)
        r = await c.get(f"/api/study/plans/{plan['id']}", headers=mu.headers(USER_A))
        after = r.json()
        assert after["title"] == plan["title"]
        assert len(after["courses"]) == 6
        st04 = next(x for x in after["courses"] if x["id"] == course["id"])
        assert st04["title"] == course["title"]
        assert (
            next(t for t in st04["topics"] if t["id"] == topic["id"])["status"]
            == "done"
        )


async def test_a_cannot_link_b_notebook(mu: MultiUserEnv, world: Dict[str, Any]):
    async with client(mu) as c:
        r = await c.patch(
            f"/api/study/courses/{world['course']['id']}",
            headers=mu.headers(USER_A),
            json={"notebook_id": world["b_notebook"]},
        )
        assert r.status_code == 404


async def test_ids_of_other_tables_are_refused(mu: MultiUserEnv, world: Dict[str, Any]):
    a = mu.headers(USER_A)
    async with client(mu) as c:
        # a notebook id where a course id belongs: never reaches the database
        r = await c.patch(
            f"/api/study/courses/{world['b_notebook']}", headers=a, json={"title": "x"}
        )
        assert r.status_code == 400
        r = await c.get("/api/study/plans/study_plan:..%2Fx", headers=a)
        assert r.status_code in (400, 404)


async def test_database_refuses_cross_owner_rows(
    mu: MultiUserEnv, world: Dict[str, Any]
):
    """The permission rules alone, without the API's checks."""
    a_plan = RecordID.parse(world["plan"]["id"])
    a_course = RecordID.parse(world["course"]["id"])
    b_plan = RecordID.parse(world["b_plan"]["id"])
    b_course = RecordID.parse(world["b_course"]["id"])
    b_notebook = RecordID.parse(world["b_notebook"])
    a = await mu.user_conn(USER_A)
    b = await mu.user_conn(USER_B)
    try:
        # B: a course in A's plan, a topic under A's course, a session on A's plan
        await b.query("CREATE study_course SET plan = $p, title = 'x'", {"p": a_plan})
        await b.query(
            "CREATE study_topic SET plan = $p, course = $c, title = 'x'",
            {"p": b_plan, "c": a_course},
        )
        await b.query(
            "CREATE study_session SET plan = $p, studied_on = '2026-12-08', minutes = 5",
            {"p": a_plan},
        )
        # B: a session on its own plan but A's course
        await b.query(
            "CREATE study_session SET plan = $p, course = $c, studied_on = '2026-12-08', minutes = 5",
            {"p": b_plan, "c": a_course},
        )
        # A: a course linked to B's notebook, on create and on update
        await a.query(
            "CREATE study_course SET plan = $p, title = 'x', notebook = $n",
            {"p": a_plan, "n": b_notebook},
        )
        await a.query("UPDATE $c SET notebook = $n", {"c": a_course, "n": b_notebook})
        # A: a topic whose course is in another plan than the one it names
        await a.query(
            "CREATE study_topic SET plan = $p, course = $c, title = 'x'",
            {"p": a_plan, "c": b_course},
        )
        # B moving its own course into A's plan: the link is READONLY
        await b.query("UPDATE $c SET plan = $p", {"c": b_course, "p": a_plan})
    finally:
        await a.close()
        await b.close()

    count = rows(
        await mu.sys_query(
            "SELECT count() AS n FROM study_course WHERE plan = $p AND title = 'x' GROUP ALL",
            {"p": a_plan},
        )
    )
    assert count == []
    assert rows(await mu.sys_query("SELECT * FROM study_topic WHERE title = 'x'")) == []
    sessions = rows(await mu.sys_query("SELECT * FROM study_session WHERE minutes = 5"))
    assert sessions == []
    linked = rows(await mu.sys_query("SELECT VALUE notebook FROM $c", {"c": a_course}))
    assert linked and linked[0] != b_notebook
    moved = rows(await mu.sys_query("SELECT VALUE plan FROM $c", {"c": b_course}))
    assert moved == [b_plan]


async def test_delete_plan_removes_its_rows(mu: MultiUserEnv, world: Dict[str, Any]):
    b = mu.headers(USER_B)
    async with client(mu) as c:
        r = await c.delete(f"/api/study/plans/{world['b_plan']['id']}", headers=b)
        assert r.status_code == 200
    left = rows(
        await mu.sys_query(
            "SELECT count() AS n FROM study_course WHERE owner = $b GROUP ALL",
            {"b": USER_B},
        )
    )
    assert left == []


async def test_owner_adds_a_topic_and_logs_on_it(
    mu: MultiUserEnv, world: Dict[str, Any]
):
    a = mu.headers(USER_A)
    course = world["plan"]["courses"][0]
    async with client(mu) as c:
        r = await c.post(
            f"/api/study/courses/{course['id']}/topics",
            headers=a,
            json={"title": "Extra topic", "status": "in_progress"},
        )
        assert r.status_code == 200, r.text
        after = next(x for x in r.json()["courses"] if x["id"] == course["id"])
        assert after["topics"][-1]["title"] == "Extra topic"
        assert after["status"] == "in_progress"


async def test_deleting_a_linked_notebook_frees_the_course(
    mu: MultiUserEnv, world: Dict[str, Any]
):
    a = mu.headers(USER_A)
    course = world["plan"]["courses"][1]
    async with client(mu) as c:
        r = await c.post(f"/api/study/courses/{course['id']}/notebook", headers=a)
        assert r.status_code == 200, r.text
        linked = next(x for x in r.json()["courses"] if x["id"] == course["id"])
        r = await c.delete(f"/api/notebooks/{linked['notebook_id']}", headers=a)
        assert r.status_code == 200, r.text
        r = await c.patch(
            f"/api/study/courses/{course['id']}", headers=a, json={"title": "Renamed"}
        )
        assert r.status_code == 200, r.text
        after = next(x for x in r.json()["courses"] if x["id"] == course["id"])
        assert after["title"] == "Renamed"
        assert after["notebook_id"] is None
        # and it can get a new notebook
        r = await c.post(f"/api/study/courses/{course['id']}/notebook", headers=a)
        assert r.status_code == 200, r.text
