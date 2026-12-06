"""Worker-side isolation: jobs carry their owner and run with their permissions.

Jobs are submitted exactly as the API submits them (surreal-commands'
submit_command, inside a user scope) and executed exactly as the worker runs
them: CommandService.execute_command(id, name, args, context) with the args
and context read back from the `command` record.
"""

from typing import Any, Dict, Optional

import pytest
import pytest_asyncio
from surrealdb import RecordID

from babel_multiuser.support import USER_A, USER_B, MultiUserEnv, requires_surreal

pytestmark = [requires_surreal, pytest.mark.asyncio(loop_scope="module")]


def rows(value: Any):
    if isinstance(value, str):
        raise AssertionError(value)
    return value or []


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def seeded(mu: MultiUserEnv) -> MultiUserEnv:
    a = await mu.user_conn(USER_A)
    try:
        for statement in [
            "CREATE source:a_src SET title = 'A source', full_text = 'A text', topics = []",
            "CREATE note:a_note SET title = 'A note', content = 'A note body', note_type = 'human'",
        ]:
            rows(await a.query(statement))
    finally:
        await a.close()
    return mu


def submit(name: str, args: Dict[str, Any], context: Optional[dict] = None) -> str:
    from surreal_commands import submit_command

    return str(submit_command("open_notebook", name, args, context))


async def run_like_the_worker(mu: MultiUserEnv, command_id: str) -> Dict[str, Any]:
    """Execute a queued job the way surreal-commands' worker does."""
    from surreal_commands.core.service import command_service

    import commands  # noqa: F401  (registers the commands, installs the hooks)

    record = rows(
        await mu.sys_query("SELECT * FROM $id", {"id": RecordID.parse(command_id)})
    )[0]
    await command_service.execute_command(
        record["id"],
        f"{record['app']}.{record['name']}",
        record["args"],
        record.get("context"),
    )
    return rows(
        await mu.sys_query("SELECT * FROM $id", {"id": RecordID.parse(command_id)})
    )[0]


async def test_submission_records_the_owner(seeded: MultiUserEnv):
    from open_notebook.babel.context import (
        BabelContextError,
        system_scope,
        user_scope,
    )

    args = {"source_id": "source:a_src", "insight_type": "t", "content": "c"}
    with user_scope(USER_A):
        job_a = submit("create_insight", args)
        # A caller can't put somebody else's id in the context
        job_forged = submit("create_insight", args, context={"babel_owner": USER_B})
    with system_scope():
        job_sys = submit("create_insight", args)
    with pytest.raises(BabelContextError):
        submit("create_insight", args)

    for job, expected in [
        (job_a, {"babel_owner": USER_A}),
        (job_forged, {"babel_owner": USER_A}),
        (job_sys, {}),
    ]:
        ctx = rows(
            await seeded.sys_query(
                "SELECT VALUE context FROM $id", {"id": RecordID.parse(job)}
            )
        )
        assert ctx == [expected], job
    await seeded.sys_query(
        "DELETE command WHERE id IN $ids",
        {"ids": [RecordID.parse(j) for j in (job_a, job_forged, job_sys)]},
    )


async def test_job_as_b_cannot_write_into_a_source(seeded: MultiUserEnv):
    from open_notebook.babel.context import user_scope

    with user_scope(USER_B):
        job = submit(
            "create_insight",
            {
                "source_id": "source:a_src",
                "insight_type": "evil",
                "content": "B wrote this",
            },
        )
    result = await run_like_the_worker(seeded, job)
    assert result["status"] in ("completed", "failed")
    assert not (result.get("result") or {}).get("success", False)
    insights = rows(
        await seeded.sys_query(
            "SELECT * FROM source_insight WHERE source = source:a_src AND content = 'B wrote this'"
        )
    )
    assert insights == []


async def test_job_as_a_writes_as_a_and_chains_the_owner(seeded: MultiUserEnv):
    from open_notebook.babel.context import user_scope

    with user_scope(USER_A):
        job = submit(
            "create_insight",
            {
                "source_id": "source:a_src",
                "insight_type": "summary",
                "content": "A insight",
            },
        )
    result = await run_like_the_worker(seeded, job)
    assert result["status"] == "completed", result
    assert result["result"]["success"] is True
    insight_id = result["result"]["insight_id"]
    owner = rows(
        await seeded.sys_query(
            "SELECT VALUE owner FROM $id", {"id": RecordID.parse(insight_id)}
        )
    )
    assert owner == [USER_A]
    # The embed_insight job it queued carries A as well
    chained = rows(
        await seeded.sys_query(
            "SELECT VALUE context FROM command WHERE name = 'embed_insight' AND args.insight_id = $i",
            {"i": insight_id},
        )
    )
    assert chained == [{"babel_owner": USER_A}]


async def test_embed_job_as_b_cannot_touch_a_note(
    seeded: MultiUserEnv, monkeypatch: pytest.MonkeyPatch
):
    import commands.embedding_commands as embedding_commands
    from open_notebook.babel.context import user_scope

    async def fake_embedding(*args, **kwargs):
        return [9.0, 9.0, 9.0]

    monkeypatch.setattr(embedding_commands, "generate_embedding", fake_embedding)
    with user_scope(USER_B):
        job = submit("embed_note", {"note_id": "note:a_note"})
    result = await run_like_the_worker(seeded, job)
    assert not (result.get("result") or {}).get("success", False)
    emb = rows(await seeded.sys_query("SELECT VALUE embedding FROM note:a_note"))
    assert emb in ([None], [])

    with user_scope(USER_A):
        job = submit("embed_note", {"note_id": "note:a_note"})
    result = await run_like_the_worker(seeded, job)
    assert result["status"] == "completed", result
    emb = rows(await seeded.sys_query("SELECT VALUE embedding FROM note:a_note"))
    assert emb == [[9.0, 9.0, 9.0]]


async def test_process_source_as_b_cannot_overwrite_a_source(seeded: MultiUserEnv):
    from open_notebook.babel.context import user_scope

    with user_scope(USER_B):
        job = submit(
            "process_source",
            {
                "source_id": "source:a_src",
                "content_state": {"content": "B replaced it"},
                "notebook_ids": [],
                "transformations": [],
                "embed": False,
            },
        )
    result = await run_like_the_worker(seeded, job)
    assert result["status"] == "failed", result
    source = rows(await seeded.sys_query("SELECT * FROM source:a_src"))[0]
    assert source["full_text"] == "A text"
    assert source["title"] == "A source"
    assert source["owner"] == USER_A


async def test_process_source_reads_only_the_owner_uploads(seeded: MultiUserEnv):
    from open_notebook.babel.context import user_scope

    a_file = seeded.data_dir / "users" / USER_A / "uploads" / "a-secret.txt"
    a_file.parent.mkdir(parents=True, exist_ok=True)
    a_file.write_text("A secret file")
    b_conn = await seeded.user_conn(USER_B)
    try:
        src = rows(await b_conn.query("CREATE source SET title = 'B src', topics = []"))
    finally:
        await b_conn.close()
    with user_scope(USER_B):
        job = submit(
            "process_source",
            {
                "source_id": str(src[0]["id"]),
                "content_state": {"file_path": str(a_file), "delete_source": True},
                "notebook_ids": [],
                "transformations": [],
                "embed": False,
            },
        )
    result = await run_like_the_worker(seeded, job)
    assert result["status"] == "failed", result
    assert "uploads directory" in (result.get("error_message") or "")
    assert a_file.read_text() == "A secret file"
    text = rows(
        await seeded.sys_query("SELECT VALUE full_text FROM $id", {"id": src[0]["id"]})
    )
    assert text in ([None], [])


async def test_job_with_an_invalid_owner_is_refused(seeded: MultiUserEnv):
    job = rows(
        await seeded.sys_query(
            "CREATE command SET app = 'open_notebook', name = 'create_insight', "
            "args = { source_id: 'source:a_src', insight_type: 'x', content: 'invalid owner' }, "
            "status = 'new', context = { babel_owner: 'not-a-uuid' }"
        )
    )
    result = await run_like_the_worker(seeded, str(job[0]["id"]))
    assert result["status"] == "failed"
    insights = rows(
        await seeded.sys_query(
            "SELECT * FROM source_insight WHERE content = 'invalid owner'"
        )
    )
    assert insights == []


async def test_minted_worker_tokens_are_valid_short_user_tokens(seeded: MultiUserEnv):
    import time

    from open_notebook.babel.context import current_db_token, user_scope
    from open_notebook.babel.jwt import verify

    with user_scope(USER_A):
        token = current_db_token()
    assert token
    claims = verify(
        token, seeded.key, namespace=seeded.namespace, database=seeded.database
    )
    assert claims["sub"] == USER_A and claims["ac"] == "babel_user"
    assert 0 < claims["exp"] - time.time() <= 300


async def test_worker_ai_calls_are_attributed_to_the_job_owner(
    seeded: MultiUserEnv, monkeypatch: pytest.MonkeyPatch
):
    """Babel provisions an OpenAI-compatible relay with the system token; a
    job then calls it with X-Babel-Notebook-User set to the job's owner."""
    import httpx

    from open_notebook.babel.ai_attribution import HEADER
    from open_notebook.babel.context import system_scope, user_scope

    relay = "http://127.0.0.1:18999/v1"
    system = {"Authorization": f"Bearer {seeded.system_token()}"}
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=seeded.app), base_url="http://t"
    ) as c:
        r = await c.post(
            "/api/credentials",
            headers=system,
            json={
                "name": "Babel relay",
                "provider": "openai_compatible",
                "modalities": ["embedding"],
                "api_key": "relay-key",
                "base_url": relay,
            },
        )
        assert r.status_code == 201, r.text
        r = await c.post(
            "/api/models",
            headers=system,
            json={
                "name": "relay-embed",
                "provider": "openai_compatible",
                "type": "embedding",
                "credential": r.json()["id"],
            },
        )
        assert r.status_code == 200, r.text
        r = await c.put(
            "/api/models/defaults",
            headers=system,
            json={"default_embedding_model": r.json()["id"]},
        )
        assert r.status_code == 200, r.text

    sent: list = []

    async def fake_send(self, request, *args, **kwargs):
        sent.append(request)
        body = {
            "object": "list",
            "model": "relay-embed",
            "data": [{"object": "embedding", "index": 0, "embedding": [0.5, 0.5]}],
            "usage": {"prompt_tokens": 1, "total_tokens": 1},
        }
        return httpx.Response(200, json=body, request=request)

    monkeypatch.setattr(httpx.AsyncClient, "_send_single_request", fake_send)

    with user_scope(USER_A):
        job = submit("embed_note", {"note_id": "note:a_note"})
    result = await run_like_the_worker(seeded, job)
    assert result["status"] == "completed", result
    relay_calls = [r for r in sent if str(r.url).startswith(relay)]
    assert relay_calls and all(r.headers.get(HEADER) == USER_A for r in relay_calls)
    assert rows(await seeded.sys_query("SELECT VALUE embedding FROM note:a_note")) == [
        [0.5, 0.5]
    ]

    sent.clear()
    with system_scope():
        job = submit("embed_note", {"note_id": "note:a_note"})
    result = await run_like_the_worker(seeded, job)
    assert result["status"] == "completed", result
    relay_calls = [r for r in sent if str(r.url).startswith(relay)]
    assert relay_calls and all(HEADER not in r.headers for r in relay_calls)
