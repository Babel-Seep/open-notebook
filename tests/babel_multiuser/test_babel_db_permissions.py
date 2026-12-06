"""SurrealDB-level isolation: what a Babel user token can and cannot do.

Runs the real upstream migrations and the Babel schema (through the API
lifespan) on a fresh database, then talks to SurrealDB directly with user
tokens, exactly as db_connection() does in multi-user mode.
"""

import time
from typing import Any, Dict, List

import pytest
import pytest_asyncio
from surrealdb import AsyncSurreal, RecordID

from babel_multiuser.support import (
    SURREAL_URL,
    USER_A,
    USER_B,
    MultiUserEnv,
    requires_surreal,
)

pytestmark = [requires_surreal, pytest.mark.asyncio(loop_scope="module")]

USER_TABLES = [
    "notebook",
    "source",
    "source_embedding",
    "source_insight",
    "note",
    "chat_session",
    "episode",
    "reference",
    "artifact",
    "refers_to",
]

A_SEED = """
CREATE notebook:a_nb SET name = 'A notebook', description = 'quasar plans';
CREATE source:a_src SET title = 'quasar report', full_text = 'quasar secret text', asset = { file_path: NONE, url: NONE };
CREATE source_embedding:a_emb SET source = source:a_src, order = 0, content = 'quasar chunk', embedding = [1.0, 0.0, 0.0];
CREATE source_insight:a_ins SET source = source:a_src, insight_type = 'summary', content = 'quasar insight', embedding = [1.0, 0.0, 0.0];
CREATE note:a_note SET title = 'quasar note', content = 'quasar note body', note_type = 'human', embedding = [1.0, 0.0, 0.0];
CREATE chat_session:a_chat SET title = 'A chat';
CREATE episode:a_ep SET name = 'A episode', briefing = 'b', content = 'quasar', episode_profile = {}, speaker_profile = {}, audio_file = 'episodes/x/audio/a.mp3';
RELATE source:a_src->reference->notebook:a_nb;
RELATE note:a_note->artifact->notebook:a_nb;
RELATE chat_session:a_chat->refers_to->notebook:a_nb;
CREATE transformation:a_tr SET name = 'A private', title = 'A private', description = 'd', prompt = 'p', apply_default = false;
"""

B_SEED = """
CREATE notebook:b_nb SET name = 'B notebook', description = 'b';
CREATE note:b_note SET title = 'b note', content = 'nebula body', note_type = 'human', embedding = [0.0, 1.0, 0.0];
"""


def rows(value: Any) -> List[Dict[str, Any]]:
    if isinstance(value, str):
        raise AssertionError(f"query error: {value}")
    if value is None:
        return []
    return value if isinstance(value, list) else [value]


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def seeded(mu: MultiUserEnv):
    a = await mu.user_conn(USER_A)
    b = await mu.user_conn(USER_B)
    try:
        for statement in A_SEED.strip().splitlines():
            rows(await a.query(statement))
        for statement in B_SEED.strip().splitlines():
            rows(await b.query(statement))
    finally:
        await a.close()
        await b.close()
    # Jobs as surreal-commands writes them (system connection)
    await mu.sys_query(
        f"""
        CREATE command:a_job SET app = 'open_notebook', name = 'embed_note', args = {{}}, status = 'new', context = {{ babel_owner: '{USER_A}' }};
        CREATE command:b_job SET app = 'open_notebook', name = 'embed_note', args = {{}}, status = 'new', context = {{ babel_owner: '{USER_B}' }};
        CREATE command:sys_job SET app = 'open_notebook', name = 'rebuild_embeddings', args = {{}}, status = 'new', context = {{}};
        CREATE model:global_llm SET name = 'gpt', provider = 'openai', type = 'language';
        CREATE credential:global_cred SET name = 'prod', provider = 'openai', modalities = ['language'], api_key = 'enc';
        """
    )
    return mu


@pytest_asyncio.fixture(loop_scope="module")
async def conn_b(seeded: MultiUserEnv):
    db = await seeded.user_conn(USER_B)
    yield db
    await db.close()


@pytest_asyncio.fixture(loop_scope="module")
async def conn_a(seeded: MultiUserEnv):
    db = await seeded.user_conn(USER_A)
    yield db
    await db.close()


async def test_owner_is_stamped_from_the_token(seeded: MultiUserEnv):
    for table in USER_TABLES + ["transformation"]:
        result = rows(
            await seeded.sys_query(
                f"SELECT VALUE owner FROM {table} WHERE owner = $a", {"a": USER_A}
            )
        )
        assert result, f"no row of A in {table}"
        assert set(result) == {USER_A}
    notes_b = rows(await seeded.sys_query("SELECT VALUE owner FROM note:b_note"))
    assert notes_b == [USER_B]


@pytest.mark.parametrize("table", USER_TABLES)
async def test_b_lists_nothing_of_a(conn_b: Any, table: str):
    result = rows(await conn_b.query(f"SELECT id, owner FROM {table}"))
    assert all(row.get("owner") == USER_B for row in result), result


@pytest.mark.parametrize(
    "record",
    [
        "notebook:a_nb",
        "source:a_src",
        "source_embedding:a_emb",
        "source_insight:a_ins",
        "note:a_note",
        "chat_session:a_chat",
        "episode:a_ep",
        "transformation:a_tr",
    ],
)
async def test_b_cannot_read_update_or_delete_a_records(
    seeded: MultiUserEnv, conn_b: Any, record: str
):
    rid = RecordID.parse(record)
    assert rows(await conn_b.query("SELECT * FROM $id", {"id": rid})) == []
    assert (
        rows(await conn_b.query("UPDATE $id SET marker = 'pwned'", {"id": rid})) == []
    )
    assert (
        rows(await conn_b.query("UPSERT $id MERGE { marker: 'pwned' }", {"id": rid}))
        == []
    )
    rows(await conn_b.query("DELETE $id", {"id": rid}))
    still = rows(await seeded.sys_query("SELECT * FROM $id", {"id": rid}))
    assert len(still) == 1, f"{record} was deleted by B"
    assert still[0].get("marker") is None, f"{record} was modified by B"


async def test_b_counts_only_its_own_rows(conn_b: Any):
    result = rows(await conn_b.query("SELECT count() AS n FROM note GROUP ALL"))
    assert result == [{"n": 1}]


async def test_graph_traversals_do_not_cross_owners(conn_b: Any):
    nb = RecordID("notebook", "a_nb")
    assert (
        rows(
            await conn_b.query(
                "SELECT VALUE in FROM reference WHERE out = $nb", {"nb": nb}
            )
        )
        == []
    )
    traversal = rows(
        await conn_b.query("SELECT ->reference->notebook AS nbs FROM source")
    )
    assert all(not row.get("nbs") for row in traversal)
    fetched = rows(
        await conn_b.query(
            "SELECT in FROM artifact WHERE out = $nb FETCH in", {"nb": nb}
        )
    )
    assert fetched == []


async def test_text_search_is_isolated(conn_a: Any, conn_b: Any):
    a_hits = rows(
        await conn_a.query(
            "SELECT * FROM fn::text_search('quasar', 20, true, true, NONE)"
        )
    )
    assert {str(r["id"]) for r in a_hits} >= {"source:a_src", "note:a_note"}
    b_hits = rows(
        await conn_b.query(
            "SELECT * FROM fn::text_search('quasar', 20, true, true, NONE)"
        )
    )
    assert b_hits == []
    # Scoped to A's notebook: still nothing for B
    b_scoped = rows(
        await conn_b.query(
            "SELECT * FROM fn::text_search('quasar', 20, true, true, $nbs)",
            {"nbs": [RecordID("notebook", "a_nb")]},
        )
    )
    assert b_scoped == []


async def test_vector_search_is_isolated(conn_a: Any, conn_b: Any):
    query = (
        "SELECT * FROM fn::vector_search([1.0, 0.0, 0.0], 20, true, true, 0.0, NONE)"
    )
    a_hits = {str(r["id"]) for r in rows(await conn_a.query(query))}
    assert "note:a_note" in a_hits and "source:a_src" in a_hits
    b_hits = {str(r["id"]) for r in rows(await conn_b.query(query))}
    assert b_hits <= {"note:b_note"}, b_hits


async def test_b_cannot_create_rows_owned_by_a(seeded: MultiUserEnv, conn_b: Any):
    rows(await conn_b.query(f"CREATE note:forged SET title = 'x', owner = '{USER_A}'"))
    rows(
        await conn_b.query(
            "INSERT INTO notebook $data", {"data": {"name": "f", "owner": USER_A}}
        )
    )
    assert rows(await seeded.sys_query("SELECT * FROM note:forged")) == []
    forged = rows(
        await seeded.sys_query(
            "SELECT * FROM notebook WHERE name = 'f' AND owner = $a", {"a": USER_A}
        )
    )
    assert forged == []


async def test_b_cannot_attach_its_rows_to_a_parents(seeded: MultiUserEnv, conn_b: Any):
    rows(await conn_b.query("RELATE note:b_note->artifact->notebook:a_nb"))
    rows(
        await conn_b.query(
            "CREATE source_embedding SET source = source:a_src, order = 9, content = 'x', embedding = [0.0, 0.0, 1.0]"
        )
    )
    rows(
        await conn_b.query(
            "CREATE source_insight SET source = source:a_src, insight_type = 'x', content = 'x'"
        )
    )
    edges = rows(
        await seeded.sys_query(
            "SELECT * FROM artifact WHERE out = notebook:a_nb AND owner = $b",
            {"b": USER_B},
        )
    )
    assert edges == []
    children = rows(
        await seeded.sys_query(
            "SELECT * FROM source_embedding, source_insight WHERE source = source:a_src AND owner = $b",
            {"b": USER_B},
        )
    )
    assert children == []


async def test_owner_cannot_be_changed(conn_b: Any):
    with pytest.raises(Exception, match="readonly"):
        result = await conn_b.query(f"UPDATE note:b_note SET owner = '{USER_A}'")
        if isinstance(result, str):
            raise RuntimeError(result)


async def test_global_config_is_read_only(seeded: MultiUserEnv, conn_b: Any):
    assert rows(await conn_b.query("SELECT * FROM model:global_llm"))
    assert rows(await conn_b.query("SELECT * FROM credential:global_cred"))
    assert rows(await conn_b.query("SELECT * FROM open_notebook:default_models"))
    globals_tr = rows(
        await conn_b.query("SELECT * FROM transformation WHERE owner = NONE")
    )
    assert globals_tr, "seeded default transformations must be readable"
    assert rows(await conn_b.query("SELECT * FROM episode_profile WHERE owner = NONE"))
    assert rows(await conn_b.query("SELECT * FROM speaker_profile WHERE owner = NONE"))

    attempts = [
        "UPDATE model:global_llm SET name = 'pwned'",
        "DELETE model:global_llm",
        "CREATE model SET name = 'pwned', provider = 'x', type = 'language'",
        "UPDATE credential:global_cred SET api_key = 'pwned'",
        "DELETE credential:global_cred",
        "UPSERT open_notebook:default_models MERGE { default_chat_model: 'pwned' }",
        "UPDATE open_notebook:default_models SET default_chat_model = 'pwned'",
        "UPSERT open_notebook:content_settings MERGE { default_content_processing_engine_url: 'pwned' }",
        "UPDATE transformation SET prompt = 'pwned' WHERE owner = NONE",
        "DELETE transformation WHERE owner = NONE",
        "UPDATE episode_profile SET default_briefing = 'pwned' WHERE owner = NONE",
        "DELETE speaker_profile WHERE owner = NONE",
        "CREATE transformation SET name = 'g', title = 'g', description = 'd', prompt = 'p', owner = NONE",
    ]
    for statement in attempts:
        await conn_b.query(statement)

    assert rows(await seeded.sys_query("SELECT VALUE name FROM model:global_llm")) == [
        "gpt"
    ]
    assert rows(
        await seeded.sys_query("SELECT VALUE api_key FROM credential:global_cred")
    ) == ["enc"]
    assert (
        rows(await seeded.sys_query("SELECT * FROM model WHERE name = 'pwned'")) == []
    )
    defaults = rows(
        await seeded.sys_query("SELECT * FROM open_notebook:default_models")
    )
    assert defaults and defaults[0].get("default_chat_model") != "pwned"
    assert (
        rows(await seeded.sys_query("SELECT * FROM open_notebook:content_settings"))
        == []
    )
    assert (
        rows(
            await seeded.sys_query(
                "SELECT * FROM transformation WHERE prompt = 'pwned'"
            )
        )
        == []
    )
    # Asking for owner = NONE still yields a row owned by the caller, never a
    # global one.
    named_g = rows(
        await seeded.sys_query(
            "SELECT VALUE owner FROM transformation WHERE name = 'g'"
        )
    )
    assert named_g in ([], [USER_B])
    assert len(
        rows(await seeded.sys_query("SELECT * FROM transformation WHERE owner = NONE"))
    ) == len(globals_tr)
    assert (
        rows(
            await seeded.sys_query(
                "SELECT * FROM episode_profile WHERE default_briefing = 'pwned'"
            )
        )
        == []
    )
    assert rows(
        await seeded.sys_query("SELECT * FROM speaker_profile WHERE owner = NONE")
    )


async def test_private_transformations_are_private(conn_b: Any):
    assert rows(await conn_b.query("SELECT * FROM transformation:a_tr")) == []
    created = rows(
        await conn_b.query(
            "CREATE transformation SET name = 'B private', title = 'B', description = 'd', prompt = 'p'"
        )
    )
    assert created and created[0]["owner"] == USER_B


async def test_jobs_are_visible_to_their_owner_only(
    seeded: MultiUserEnv, conn_a: Any, conn_b: Any
):
    a_jobs = {str(r["id"]) for r in rows(await conn_a.query("SELECT id FROM command"))}
    b_jobs = {str(r["id"]) for r in rows(await conn_b.query("SELECT id FROM command"))}
    assert a_jobs == {"command:a_job"}
    assert b_jobs == {"command:b_job"}
    await conn_b.query("UPDATE command:b_job SET status = 'completed'")
    await conn_b.query(
        f"CREATE command SET app = 'x', name = 'y', status = 'new', context = {{ babel_owner: '{USER_B}' }}"
    )
    status = rows(await seeded.sys_query("SELECT VALUE status FROM command:b_job"))
    assert status == ["new"]
    assert rows(await seeded.sys_query("SELECT * FROM command WHERE app = 'x'")) == []


async def test_system_tables_and_schema_are_off_limits(conn_b: Any):
    assert rows(await conn_b.query("SELECT * FROM _sbl_migrations")) == []
    for statement in [
        "INFO FOR DB",
        "DEFINE TABLE hacked",
        "REMOVE FIELD owner ON TABLE note",
        "DEFINE ACCESS OVERWRITE babel_user ON DATABASE TYPE JWT ALGORITHM HS512 KEY 'x'",
        "CREATE some_new_table:1 SET x = 1",
    ]:
        with pytest.raises(Exception):
            result = await conn_b.query(statement)
            if isinstance(result, str):
                raise RuntimeError(result)


async def _authenticate(token: str, mu: MultiUserEnv) -> None:
    db = AsyncSurreal(SURREAL_URL)
    try:
        await db.authenticate(token)
        await db.use(mu.namespace, mu.database)
        await db.query("SELECT * FROM note")
    finally:
        await db.close()


@pytest.mark.parametrize(
    "case",
    [
        "wrong_key",
        "expired",
        "too_long",
        "wrong_access",
        "system_role",
        "not_uuid",
        "uppercase_uuid",
        "no_exp",
    ],
)
async def test_database_refuses_bad_tokens(seeded: MultiUserEnv, case: str):
    import secrets

    now = int(time.time())
    tokens = {
        "wrong_key": seeded.token(USER_A, key=secrets.token_hex(64)),
        "expired": seeded.token(USER_A, iat=now - 900, exp=now - 300),
        "too_long": seeded.token(USER_A, iat=now, exp=now + 3600),
        "wrong_access": seeded.token(USER_A, ac="other"),
        "system_role": seeded.system_token(),
        "not_uuid": seeded.token("someone"),
        "uppercase_uuid": seeded.token(USER_A.upper()),
        "no_exp": seeded.token(USER_A, exp=None),
    }
    with pytest.raises(Exception):
        await _authenticate(tokens[case], seeded)


async def test_valid_token_is_a_record_user_not_a_system_user(
    seeded: MultiUserEnv, conn_a: Any
):
    session = rows(await conn_a.query("RETURN [$auth, $token.sub, $session.ac]"))
    assert str(session[0]) == f"babel_user:⟨{USER_A}⟩" or USER_A in str(session[0])
    assert session[1] == USER_A
    assert session[2] == "babel_user"


async def test_startup_refuses_tables_nobody_classified(seeded: MultiUserEnv):
    """A table outside Babel's rules (say a future upstream table defined
    PERMISSIONS FULL) stops the API from starting until it is classified."""
    from open_notebook.babel.context import system_scope
    from open_notebook.babel.schema import verify_schema

    await seeded.sys_query(
        "DEFINE TABLE surprise SCHEMALESS PERMISSIONS FULL; CREATE surprise:1 SET secret = 'x'"
    )
    try:
        with pytest.raises(RuntimeError, match="surprise"):
            async with seeded.app.router.lifespan_context(seeded.app):
                pass
        with system_scope():
            with pytest.raises(RuntimeError, match="surprise"):
                await verify_schema()
    finally:
        await seeded.sys_query("REMOVE TABLE surprise")
    async with seeded.app.router.lifespan_context(seeded.app):
        pass
