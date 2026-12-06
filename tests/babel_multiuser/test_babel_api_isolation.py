"""API-level isolation between two Babel users (A and B) on a real SurrealDB.

Requests go through the real multi-user app (api/main.py with
BABEL_MULTIUSER=1): the Babel middleware, the routers, the domain models and
db_connection() authenticating with the request's user token.
"""

import json
import time
from typing import Any, Dict

import httpx
import pytest
import pytest_asyncio
from surrealdb import RecordID

from babel_multiuser.support import USER_A, USER_B, MultiUserEnv, requires_surreal

pytestmark = [requires_surreal, pytest.mark.asyncio(loop_scope="module")]


def client(mu: MultiUserEnv) -> httpx.AsyncClient:
    return httpx.AsyncClient(
        transport=httpx.ASGITransport(app=mu.app), base_url="http://test"
    )


def rows(value: Any):
    if isinstance(value, str):
        raise AssertionError(value)
    return value or []


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def world(mu: MultiUserEnv) -> Dict[str, Any]:
    """A's data created through the API as A."""
    w: Dict[str, Any] = {}
    async with client(mu) as c:
        a = mu.headers(USER_A)
        r = await c.post(
            "/api/notebooks",
            headers=a,
            json={"name": "A quasar notebook", "description": "secret"},
        )
        assert r.status_code == 200, r.text
        w["notebook"] = r.json()["id"]

        r = await c.post(
            "/api/sources",
            headers=a,
            data={
                "type": "text",
                "content": "quasar secret text of A",
                "title": "A quasar text",
                "notebooks": json.dumps([w["notebook"]]),
                "async_processing": "true",
            },
        )
        assert r.status_code == 200, r.text
        w["source"] = r.json()["id"]
        w["source_job"] = r.json()["command_id"]

        r = await c.post(
            "/api/sources",
            headers=a,
            data={
                "type": "upload",
                "notebooks": json.dumps([w["notebook"]]),
                "async_processing": "true",
            },
            files={"file": ("a-report.txt", b"quasar file of A", "text/plain")},
        )
        assert r.status_code == 200, r.text
        w["upload"] = r.json()["id"]

        r = await c.post(
            "/api/notes",
            headers=a,
            json={
                "title": "A quasar note",
                "content": "quasar note body",
                "note_type": "human",
                "notebook_id": w["notebook"],
            },
        )
        assert r.status_code == 200, r.text
        w["note"] = r.json()["id"]

        r = await c.post(
            "/api/chat/sessions",
            headers=a,
            json={"notebook_id": w["notebook"], "title": "A chat"},
        )
        assert r.status_code == 200, r.text
        w["chat"] = r.json()["id"]

        r = await c.post(
            f"/api/sources/{w['source']}/chat/sessions",
            headers=a,
            json={"source_id": w["source"], "title": "A source chat"},
        )
        assert r.status_code == 200, r.text
        w["source_chat"] = r.json()["id"]

        r = await c.post(
            "/api/transformations",
            headers=a,
            json={
                "name": "A private transformation",
                "title": "A private",
                "description": "d",
                "prompt": "p",
            },
        )
        assert r.status_code == 200, r.text
        w["transformation"] = r.json()["id"]

    # Embeddings and a podcast episode the worker would have written for A
    upload = await mu.sys_query(
        "SELECT VALUE asset.file_path FROM $id", {"id": RecordID.parse(w["upload"])}
    )
    w["upload_path"] = rows(upload)[0]
    a_conn = await mu.user_conn(USER_A)
    try:
        rows(
            await a_conn.query(
                "UPDATE $id SET embedding = [1.0, 0.0, 0.0]",
                {"id": RecordID.parse(w["note"])},
            )
        )
        audio_dir = (
            mu.data_dir / "users" / USER_A / "podcasts" / "episodes" / "e1" / "audio"
        )
        audio_dir.mkdir(parents=True)
        (audio_dir / "a.mp3").write_bytes(b"ID3 A audio")
        ep = rows(
            await a_conn.query(
                "CREATE episode SET name = 'A episode', briefing = 'b', content = 'c', "
                "episode_profile = { name: 'x' }, speaker_profile = { name: 'y' }, "
                "audio_file = 'episodes/e1/audio/a.mp3'"
            )
        )
        w["episode"] = str(ep[0]["id"])
    finally:
        await a_conn.close()
    return w


# ---------------------------------------------------------------- authentication


async def test_requests_without_a_valid_token_are_refused(mu: MultiUserEnv):
    now = int(time.time())
    bad_tokens = {
        "missing": None,
        "garbage": "not-a-jwt",
        "wrong key": mu.token(USER_A, key="ab" * 64),
        "expired": mu.token(USER_A, iat=now - 900, exp=now - 300),
        "too long": mu.token(USER_A, iat=now, exp=now + 3600),
        "wrong ac": mu.token(USER_A, ac="something_else"),
        "wrong db": mu.token(USER_A, db="another_db"),
        "wrong ns": mu.token(USER_A, ns="another_ns"),
        "not a uuid": mu.token("alice"),
        "uppercase uuid": mu.token(USER_A.upper()),
        "id claim": mu.token(USER_A, id="babel_user:someone"),
        "roles claim": mu.token(USER_A, rl=["Owner"]),
        "bad role": mu.token(USER_A, babel_role="admin"),
        "system role, user sub": mu.token(USER_A, babel_role="system"),
    }
    async with client(mu) as c:
        for label, token in bad_tokens.items():
            headers = {"Authorization": f"Bearer {token}"} if token else {}
            r = await c.get("/api/notebooks", headers=headers)
            assert r.status_code == 401, f"{label}: {r.status_code} {r.text}"
        r = await c.get(
            "/api/notebooks", headers={"Authorization": f"Basic {mu.token(USER_A)}"}
        )
        assert r.status_code == 401
        for path in ["/api/config", "/api/auth/status", "/docs", "/openapi.json"]:
            assert (await c.get(path)).status_code == 401, path


async def test_liveness_routes_stay_public(mu: MultiUserEnv):
    async with client(mu) as c:
        assert (await c.get("/health")).status_code == 200
        assert (await c.get("/")).status_code == 200


async def test_session_endpoint_reports_role(mu: MultiUserEnv):
    async with client(mu) as c:
        r = await c.get("/api/babel/session", headers=mu.headers(USER_B))
        assert r.json() == {
            "multi_user": True,
            "role": "user",
            "owner": USER_B,
            "global_config_read_only": True,
        }
        r = await c.get(
            "/api/babel/session",
            headers={"Authorization": f"Bearer {mu.system_token()}"},
        )
        assert r.json()["role"] == "system"
        assert r.json()["global_config_read_only"] is False


# ---------------------------------------------------------------- isolation


async def test_records_are_stamped_with_the_requesting_user(
    mu: MultiUserEnv, world: Dict[str, Any]
):
    for key in [
        "notebook",
        "source",
        "upload",
        "note",
        "chat",
        "source_chat",
        "transformation",
        "episode",
    ]:
        owner = rows(
            await mu.sys_query(
                "SELECT VALUE owner FROM $id", {"id": RecordID.parse(world[key])}
            )
        )
        assert owner == [USER_A], key
    edges = rows(
        await mu.sys_query("SELECT VALUE owner FROM reference, artifact, refers_to")
    )
    assert edges and set(edges) == {USER_A}


async def test_b_lists_nothing_of_a(mu: MultiUserEnv, world: Dict[str, Any]):
    b = mu.headers(USER_B)
    async with client(mu) as c:
        for path in [
            "/api/notebooks",
            "/api/sources",
            "/api/notes",
            "/api/podcasts/episodes",
            "/api/recently-viewed",
        ]:
            r = await c.get(path, headers=b)
            assert r.status_code == 200, (path, r.text)
            assert world["notebook"] not in r.text and "quasar" not in r.text, path
            assert world["episode"] not in r.text, path
        r = await c.get("/api/transformations", headers=b)
        assert world["transformation"] not in r.text
        assert len(r.json()) >= 6  # the seeded global defaults are visible
        # A still sees everything
        r = await c.get("/api/notebooks", headers=mu.headers(USER_A))
        assert world["notebook"] in r.text


async def test_b_cannot_read_change_or_delete_a_records(
    mu: MultiUserEnv, world: Dict[str, Any]
):
    b = mu.headers(USER_B)
    nb, src, note = world["notebook"], world["source"], world["note"]
    requests = [
        ("GET", f"/api/notebooks/{nb}", None),
        ("GET", f"/api/notebooks/{nb}/delete-preview", None),
        ("PUT", f"/api/notebooks/{nb}", {"name": "pwned"}),
        ("DELETE", f"/api/notebooks/{nb}", None),
        ("GET", f"/api/sources?notebook_id={nb}", None),
        ("GET", f"/api/notes?notebook_id={nb}", None),
        ("GET", f"/api/sources/{src}", None),
        ("GET", f"/api/sources/{src}/status", None),
        ("GET", f"/api/sources/{src}/insights", None),
        ("PUT", f"/api/sources/{src}", {"title": "pwned"}),
        ("POST", f"/api/sources/{src}/retry", None),
        (
            "POST",
            f"/api/sources/{src}/insights",
            {"transformation_id": world["transformation"]},
        ),
        ("DELETE", f"/api/sources/{src}", None),
        ("GET", f"/api/notes/{note}", None),
        ("PUT", f"/api/notes/{note}", {"content": "pwned"}),
        ("DELETE", f"/api/notes/{note}", None),
        ("POST", f"/api/notebooks/{nb}/sources/{src}", None),
        ("DELETE", f"/api/notebooks/{nb}/sources/{src}", None),
        ("GET", f"/api/transformations/{world['transformation']}", None),
        ("PUT", f"/api/transformations/{world['transformation']}", {"prompt": "pwned"}),
        ("DELETE", f"/api/transformations/{world['transformation']}", None),
        ("POST", "/api/embed", {"item_id": note, "item_type": "note"}),
    ]
    async with client(mu) as c:
        for method, path, body in requests:
            r = await c.request(method, path, headers=b, json=body)
            assert r.status_code in (400, 403, 404, 422, 500), (
                method,
                path,
                r.status_code,
                r.text,
            )
            assert "quasar" not in r.text, (method, path, r.text)
            assert r.status_code != 200, (method, path)

    # Nothing of A changed or disappeared
    for key, field, value in [
        ("notebook", "name", "A quasar notebook"),
        ("source", "title", "A quasar text"),
        ("note", "content", "quasar note body"),
        ("transformation", "prompt", "p"),
    ]:
        current = rows(
            await mu.sys_query(
                f"SELECT VALUE {field} FROM $id", {"id": RecordID.parse(world[key])}
            )
        )
        assert current == [value], key
    links = rows(
        await mu.sys_query(
            "SELECT * FROM reference WHERE in = $s", {"s": RecordID.parse(src)}
        )
    )
    assert len(links) == 1


async def test_search_is_isolated(
    mu: MultiUserEnv, world: Dict[str, Any], monkeypatch: pytest.MonkeyPatch
):
    import api.routers.search as search_router
    import open_notebook.utils.embedding as embedding_utils

    async def fake_embedding(*args, **kwargs):
        return [1.0, 0.0, 0.0]

    async def fake_embedding_model():
        return object()

    monkeypatch.setattr(embedding_utils, "generate_embedding", fake_embedding)
    monkeypatch.setattr(
        search_router.model_manager, "get_embedding_model", fake_embedding_model
    )
    async with client(mu) as c:
        for kind in ["text", "vector"]:
            body = {"query": "quasar", "type": kind, "minimum_score": 0.0}
            r = await c.post("/api/search", headers=mu.headers(USER_A), json=body)
            assert r.status_code == 200, r.text
            assert r.json()["total_count"] >= 1, (kind, r.text)
            r = await c.post("/api/search", headers=mu.headers(USER_B), json=body)
            assert r.status_code == 200, r.text
            assert r.json()["total_count"] == 0, (kind, r.text)
            scoped = {**body, "notebook_ids": [world["notebook"]]}
            r = await c.post("/api/search", headers=mu.headers(USER_B), json=scoped)
            assert r.status_code in (404, 422), (kind, r.text)


async def test_b_cannot_chat_into_a_notebook_or_source(
    mu: MultiUserEnv, world: Dict[str, Any]
):
    b = mu.headers(USER_B)
    nb, src = world["notebook"], world["source"]
    chat, schat = world["chat"], world["source_chat"]
    requests = [
        ("GET", f"/api/chat/sessions?notebook_id={nb}", None),
        ("POST", "/api/chat/sessions", {"notebook_id": nb}),
        ("GET", f"/api/chat/sessions/{chat}", None),
        ("PUT", f"/api/chat/sessions/{chat}", {"title": "pwned"}),
        ("DELETE", f"/api/chat/sessions/{chat}", None),
        (
            "POST",
            "/api/chat/execute",
            {"session_id": chat, "message": "hi", "context": {}},
        ),
        ("POST", "/api/chat/context", {"notebook_id": nb, "context_config": {}}),
        ("GET", f"/api/sources/{src}/chat/sessions", None),
        ("POST", f"/api/sources/{src}/chat/sessions", {"source_id": src, "title": "x"}),
        ("GET", f"/api/sources/{src}/chat/sessions/{schat}", None),
        (
            "POST",
            f"/api/sources/{src}/chat/sessions/{schat}/messages",
            {"message": "hi"},
        ),
        ("DELETE", f"/api/sources/{src}/chat/sessions/{schat}", None),
    ]
    async with client(mu) as c:
        for method, path, body in requests:
            r = await c.request(method, path, headers=b, json=body)
            assert r.status_code in (403, 404), (method, path, r.status_code, r.text)
    sessions = rows(
        await mu.sys_query(
            "SELECT VALUE title FROM chat_session WHERE owner = $a", {"a": USER_A}
        )
    )
    assert sorted(sessions) == ["A chat", "A source chat"]
    assert (
        rows(
            await mu.sys_query(
                "SELECT * FROM chat_session WHERE owner = $b", {"b": USER_B}
            )
        )
        == []
    )


async def test_uploaded_files_are_per_user_and_private(
    mu: MultiUserEnv, world: Dict[str, Any]
):
    from pathlib import Path

    path = Path(world["upload_path"])
    assert path.resolve().is_relative_to(
        (mu.data_dir / "users" / USER_A / "uploads").resolve()
    )
    assert path.read_bytes() == b"quasar file of A"
    upload = world["upload"]
    async with client(mu) as c:
        r = await c.get(f"/api/sources/{upload}/download", headers=mu.headers(USER_A))
        assert r.status_code == 200 and r.content == b"quasar file of A"
        r = await c.get(f"/api/sources/{upload}/download", headers=mu.headers(USER_B))
        assert r.status_code == 404
        r = await c.head(f"/api/sources/{upload}/download", headers=mu.headers(USER_B))
        assert r.status_code == 404
        # B pointing a new source at A's file (legacy file_path field)
        r = await c.post(
            "/api/sources/json",
            headers=mu.headers(USER_B),
            json={"type": "upload", "file_path": str(path), "async_processing": True},
        )
        assert r.status_code == 400, r.text
        # B's own upload lands in B's folder
        r = await c.post(
            "/api/sources",
            headers=mu.headers(USER_B),
            data={"type": "upload", "async_processing": "true"},
            files={"file": ("a-report.txt", b"B file", "text/plain")},
        )
        assert r.status_code == 200, r.text
    b_path = rows(
        await mu.sys_query(
            "SELECT VALUE asset.file_path FROM $id",
            {"id": RecordID.parse(r.json()["id"])},
        )
    )[0]
    assert (
        Path(b_path)
        .resolve()
        .is_relative_to((mu.data_dir / "users" / USER_B / "uploads").resolve())
    )
    assert path.read_bytes() == b"quasar file of A"


async def test_podcast_episodes_and_audio_are_private(
    mu: MultiUserEnv, world: Dict[str, Any]
):
    ep = world["episode"]
    async with client(mu) as c:
        r = await c.get(
            f"/api/podcasts/episodes/{ep}/audio", headers=mu.headers(USER_A)
        )
        assert r.status_code == 200 and r.content == b"ID3 A audio"
        for method, path in [
            ("GET", f"/api/podcasts/episodes/{ep}"),
            ("GET", f"/api/podcasts/episodes/{ep}/audio"),
            ("DELETE", f"/api/podcasts/episodes/{ep}"),
            ("POST", f"/api/podcasts/episodes/{ep}/retry"),
        ]:
            r = await c.request(method, path, headers=mu.headers(USER_B))
            assert r.status_code == 404, (method, path, r.status_code, r.text)
    assert rows(
        await mu.sys_query("SELECT VALUE name FROM $id", {"id": RecordID.parse(ep)})
    ) == ["A episode"]
    assert (
        mu.data_dir
        / "users"
        / USER_A
        / "podcasts"
        / "episodes"
        / "e1"
        / "audio"
        / "a.mp3"
    ).exists()


async def test_audio_path_cannot_escape_the_owner_folder(mu: MultiUserEnv):
    b_audio = mu.data_dir / "users" / USER_B / "podcasts" / "episodes" / "b1" / "audio"
    b_audio.mkdir(parents=True)
    (b_audio / "b.mp3").write_bytes(b"B audio")
    a_conn = await mu.user_conn(USER_A)
    try:
        ep = rows(
            await a_conn.query(
                "CREATE episode SET name = 'escape', briefing = 'b', content = 'c', "
                "episode_profile = {}, speaker_profile = {}, audio_file = $f",
                {"f": f"../../{USER_B}/podcasts/episodes/b1/audio/b.mp3"},
            )
        )
    finally:
        await a_conn.close()
    async with client(mu) as c:
        r = await c.get(
            f"/api/podcasts/episodes/{ep[0]['id']}/audio", headers=mu.headers(USER_A)
        )
        assert r.status_code == 403, r.text


async def test_jobs_are_private(mu: MultiUserEnv, world: Dict[str, Any]):
    job = world["source_job"]
    context = rows(
        await mu.sys_query("SELECT VALUE context FROM $id", {"id": RecordID.parse(job)})
    )
    assert context == [{"babel_owner": USER_A}]
    async with client(mu) as c:
        r = await c.get(f"/api/commands/jobs/{job}", headers=mu.headers(USER_A))
        assert r.status_code == 200 and r.json()["status"] == "new"
        r = await c.get(f"/api/commands/jobs/{job}", headers=mu.headers(USER_B))
        assert r.status_code == 404, r.text
        r = await c.get(f"/api/podcasts/jobs/{job}", headers=mu.headers(USER_B))
        assert r.status_code != 200 and "babel_owner" not in r.text
        r = await c.get(
            f"/api/embeddings/rebuild/{job}/status", headers=mu.headers(USER_B)
        )
        assert r.status_code != 200
        # a non-command record id is never read as a job
        r = await c.get(
            f"/api/commands/jobs/{world['notebook']}", headers=mu.headers(USER_A)
        )
        assert r.status_code == 404
        # the source list shows A the status of A's own job (FETCH command)
        r = await c.get("/api/sources", headers=mu.headers(USER_A))
        statuses = {s["id"]: s["status"] for s in r.json()}
        assert statuses[world["source"]] == "new"


# ---------------------------------------------------------------- global config


async def test_global_config_is_read_only_for_users(mu: MultiUserEnv):
    b = mu.headers(USER_B)
    writes = [
        (
            "POST",
            "/api/models",
            {"name": "x", "provider": "openai", "type": "language"},
        ),
        ("DELETE", "/api/models/model:anything", None),
        ("PUT", "/api/models/defaults", {"default_chat_model": "model:x"}),
        ("POST", "/api/models/sync", None),
        ("POST", "/api/models/auto-assign", None),
        (
            "POST",
            "/api/credentials",
            {"name": "x", "provider": "openai", "api_key": "k"},
        ),
        ("PUT", "/api/credentials/credential:x", {"name": "x"}),
        ("DELETE", "/api/credentials/credential:x", None),
        ("POST", "/api/credentials/migrate-from-env", None),
        ("PUT", "/api/settings", {"default_content_processing_engine_url": "jina"}),
        (
            "PUT",
            "/api/transformations/default-prompt",
            {"transformation_instructions": "pwned"},
        ),
    ]
    async with client(mu) as c:
        for method, path, body in writes:
            r = await c.request(method, path, headers=b, json=body)
            assert r.status_code == 403, (method, path, r.status_code, r.text)
        for path in [
            "/api/models",
            "/api/models/defaults",
            "/api/credentials",
            "/api/settings",
            "/api/transformations/default-prompt",
            "/api/episode-profiles",
            "/api/speaker-profiles",
        ]:
            r = await c.get(path, headers=b)
            assert r.status_code == 200, (path, r.text)

        globals_tr = [
            t for t in (await c.get("/api/transformations", headers=b)).json()
        ]
        target = globals_tr[0]["id"]
        for method, body in [("PUT", {"prompt": "pwned"}), ("DELETE", None)]:
            r = await c.request(
                method, f"/api/transformations/{target}", headers=b, json=body
            )
            assert r.status_code == 403, r.text
        profiles = (await c.get("/api/episode-profiles", headers=b)).json()
        r = await c.delete(f"/api/episode-profiles/{profiles[0]['id']}", headers=b)
        assert r.status_code == 403
        speakers = (await c.get("/api/speaker-profiles", headers=b)).json()
        r = await c.delete(f"/api/speaker-profiles/{speakers[0]['id']}", headers=b)
        assert r.status_code == 403
    prompt = rows(
        await mu.sys_query(
            "SELECT VALUE transformation_instructions FROM open_notebook:default_prompts"
        )
    )
    assert prompt and prompt[0] != "pwned"
    assert (
        rows(await mu.sys_query("SELECT * FROM transformation WHERE prompt = 'pwned'"))
        == []
    )


async def test_users_keep_private_copies_of_default_profiles(mu: MultiUserEnv):
    async with client(mu) as c:
        profiles = (
            await c.get("/api/episode-profiles", headers=mu.headers(USER_A))
        ).json()
        source = profiles[0]["id"]
        ra = await c.post(
            f"/api/episode-profiles/{source}/duplicate", headers=mu.headers(USER_A)
        )
        rb = await c.post(
            f"/api/episode-profiles/{source}/duplicate", headers=mu.headers(USER_B)
        )
        assert ra.status_code == 200, ra.text
        assert rb.status_code == 200, rb.text  # same name, different owner
        assert ra.json()["name"] == rb.json()["name"]
        mine = (await c.get("/api/episode-profiles", headers=mu.headers(USER_B))).json()
        assert ra.json()["id"] not in {p["id"] for p in mine}
        r = await c.put(
            f"/api/episode-profiles/{rb.json()['id']}",
            headers=mu.headers(USER_B),
            json={
                **{
                    k: v
                    for k, v in rb.json().items()
                    if k not in ("id", "speaker_config_name")
                },
                "description": "mine",
            },
        )
        assert r.status_code == 200, r.text
        r = await c.delete(
            f"/api/episode-profiles/{ra.json()['id']}", headers=mu.headers(USER_B)
        )
        assert r.status_code in (404, 500)
    owners = rows(
        await mu.sys_query(
            "SELECT VALUE owner FROM $id", {"id": RecordID.parse(ra.json()["id"])}
        )
    )
    assert owners == [USER_A]


async def test_system_token_uses_the_system_connection(
    mu: MultiUserEnv, world: Dict[str, Any]
):
    system = {"Authorization": f"Bearer {mu.system_token()}"}
    async with client(mu) as c:
        r = await c.get(f"/api/notebooks/{world['notebook']}", headers=system)
        assert r.status_code == 200
        r = await c.put(
            "/api/transformations/default-prompt",
            headers=system,
            json={"transformation_instructions": "provisioned by Babel"},
        )
        assert r.status_code == 200, r.text
        r = await c.get(
            "/api/transformations/default-prompt", headers=mu.headers(USER_B)
        )
        assert r.json()["transformation_instructions"] == "provisioned by Babel"


async def test_forged_owner_fields_are_ignored(mu: MultiUserEnv):
    async with client(mu) as c:
        r = await c.post(
            "/api/notebooks",
            headers=mu.headers(USER_B),
            json={"name": "B nb", "description": "", "owner": USER_A},
        )
        assert r.status_code == 200
    owner = rows(
        await mu.sys_query(
            "SELECT VALUE owner FROM $id", {"id": RecordID.parse(r.json()["id"])}
        )
    )
    assert owner == [USER_B]


async def test_schema_reapplies_on_restart(mu: MultiUserEnv):
    async with mu.app.router.lifespan_context(mu.app):
        pass
    async with client(mu) as c:
        r = await c.get("/api/notebooks", headers=mu.headers(USER_B))
        assert r.status_code == 200
        assert "quasar" not in r.text


async def test_listings_show_who_owns_profiles_and_transformations(
    mu: MultiUserEnv, world: Dict[str, Any]
):
    system = {"Authorization": f"Bearer {mu.system_token()}"}
    async with client(mu) as c:
        mine = (await c.get("/api/transformations", headers=mu.headers(USER_A))).json()
        owners = {t["id"]: t["owner"] for t in mine}
        assert owners[world["transformation"]] == USER_A
        assert sum(1 for o in owners.values() if o is None) >= 6  # shared defaults
        theirs = (
            await c.get("/api/transformations", headers=mu.headers(USER_B))
        ).json()
        assert world["transformation"] not in {t["id"] for t in theirs}
        everything = (await c.get("/api/transformations", headers=system)).json()
        assert {t["id"]: t["owner"] for t in everything}[
            world["transformation"]
        ] == USER_A
        for path in ["/api/episode-profiles", "/api/speaker-profiles"]:
            listed = (await c.get(path, headers=system)).json()
            assert listed and all("owner" in p for p in listed), path
            assert any(p["owner"] is None for p in listed), path
        # Single-record responses keep upstream's shape
        one = (
            await c.get(
                f"/api/transformations/{world['transformation']}",
                headers=mu.headers(USER_A),
            )
        ).json()
        assert "owner" not in one
