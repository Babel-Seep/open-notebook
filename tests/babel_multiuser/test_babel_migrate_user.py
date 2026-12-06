"""The per-person import of a single-user database into the shared one.

A legacy single-user database is built on the same SurrealDB with upstream's
migrations, a data folder is laid out like the old instance's, and
open_notebook.babel.migrate_user imports it for user A. The result is then
checked in the database, on disk and through the multi-user API.
"""

import datetime
import json
import sqlite3
import uuid
from pathlib import Path
from typing import Any, AsyncIterator, Dict

import httpx
import pytest
import pytest_asyncio
from surrealdb import AsyncSurreal, RecordID

from babel_multiuser.support import (
    NAMESPACE,
    SURREAL_PASS,
    SURREAL_URL,
    SURREAL_USER,
    USER_A,
    USER_B,
    MultiUserEnv,
    requires_surreal,
)

pytestmark = [requires_surreal, pytest.mark.asyncio(loop_scope="module")]

OLD = datetime.datetime(2025, 1, 2, 3, 4, 5, tzinfo=datetime.timezone.utc)

LEGACY_DATA = """
CREATE model:legacy_llm SET name = 'gpt-legacy', provider = 'openai', type = 'language';
CREATE notebook:legacy_nb SET name = 'Legacy notebook', description = 'old';
CREATE source:legacy_src SET title = 'Legacy pulsar paper', full_text = 'pulsar legacy text', topics = [], asset = { file_path: '/app/data/uploads/legacy.pdf' }, command = command:gone;
CREATE source:legacy_txt SET title = 'Legacy text', full_text = 'plain', topics = [];
CREATE source_embedding:legacy_emb SET source = source:legacy_src, order = 0, content = 'pulsar chunk', embedding = [1.0, 0.0, 0.0];
CREATE source_insight:legacy_ins SET source = source:legacy_src, insight_type = 'summary', content = 'pulsar insight';
CREATE note:legacy_note SET title = 'Legacy note', content = 'pulsar note body', note_type = 'human';
CREATE chat_session:legacy_chat SET title = 'Legacy chat', model_override = 'model:legacy_llm';
CREATE episode:legacy_ep SET name = 'Legacy episode', briefing = 'b', content = 'c', episode_profile = { name: 'tech_discussion', outline_llm: 'model:legacy_llm' }, speaker_profile = { name: 'tech_experts' }, audio_file = 'episodes/e9/audio/x.mp3', command = command:gone;
RELATE source:legacy_src->reference->notebook:legacy_nb;
RELATE note:legacy_note->artifact->notebook:legacy_nb;
RELATE chat_session:legacy_chat->refers_to->notebook:legacy_nb;
CREATE transformation:legacy_tr SET name = 'My summary', title = 'Mine', description = 'd', prompt = 'p', apply_default = false, model_id = model:legacy_llm;
UPDATE episode_profile SET default_briefing = 'changed by the person' WHERE name = 'tech_discussion';
"""


def rows(value: Any):
    if isinstance(value, str):
        raise AssertionError(value)
    return value or []


async def _legacy_db(database: str) -> None:
    from open_notebook.database.async_migrate import AsyncMigrationManager

    db = AsyncSurreal(SURREAL_URL)
    await db.signin({"username": SURREAL_USER, "password": SURREAL_PASS})
    await db.use(NAMESPACE, database)
    try:
        for version, migration in enumerate(AsyncMigrationManager().up_migrations, 1):
            await db.query(migration.sql)
            await db.query(
                "CREATE type::thing('_sbl_migrations', $v) SET version = $v, applied_at = time::now()",
                {"v": version},
            )
        for statement in LEGACY_DATA.strip().splitlines():
            rows(await db.query(statement))
        # Old timestamps, as the export of an old instance would carry
        old_timestamps: Any = {"old": OLD}
        rows(
            await db.query(
                "OPTION IMPORT; UPDATE notebook:legacy_nb SET created = $old, updated = $old",
                old_timestamps,
            )
        )
    finally:
        await db.close()


def _legacy_folder(root: Path) -> Path:
    (root / "uploads").mkdir(parents=True)
    (root / "uploads" / "legacy.pdf").write_bytes(b"%PDF legacy")
    audio = root / "podcasts" / "episodes" / "e9" / "audio"
    audio.mkdir(parents=True)
    (audio / "x.mp3").write_bytes(b"ID3 legacy")
    (root / "sqlite-db").mkdir()
    with sqlite3.connect(root / "sqlite-db" / "checkpoints.sqlite") as conn:
        from langgraph.checkpoint.sqlite import SqliteSaver

        SqliteSaver(conn).setup()
        conn.execute(
            "INSERT INTO checkpoints (thread_id, checkpoint_ns, checkpoint_id, type, checkpoint, metadata) VALUES (?, '', 'c1', 'json', ?, ?)",
            ("chat_session:legacy_chat", b"{}", b"{}"),
        )
        conn.execute(
            "INSERT INTO checkpoints (thread_id, checkpoint_ns, checkpoint_id, type, checkpoint, metadata) VALUES (?, '', 'c1', 'json', ?, ?)",
            ("chat_session:someone_else", b"{}", b"{}"),
        )
    return root


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def legacy(mu: MultiUserEnv, tmp_path_factory) -> AsyncIterator[Dict[str, Any]]:
    database = f"legacy_{uuid.uuid4().hex[:10]}"
    await _legacy_db(database)
    folder = _legacy_folder(tmp_path_factory.mktemp("legacy-data"))
    await mu.sys_query(
        "CREATE model:shared_llm SET name = 'gpt-legacy', provider = 'openai', type = 'language'"
    )
    yield {"database": database, "folder": folder}
    await mu.sys_query(f"REMOVE DATABASE IF EXISTS {database}")


def _options(mu: MultiUserEnv, legacy: Dict[str, Any], owner: str, **extra):
    from open_notebook.babel.migrate_user import Options

    return Options(
        owner=owner,
        source_url=SURREAL_URL,
        source_namespace=NAMESPACE,
        source_database=legacy["database"],
        source_user=SURREAL_USER,
        source_password=SURREAL_PASS,
        source_data_dir=str(legacy["folder"]),
        target_data_dir=str(mu.data_dir),
        **extra,
    )


async def test_dry_run_writes_nothing(mu: MultiUserEnv, legacy: Dict[str, Any]):
    from open_notebook.babel.migrate_user import migrate

    report = await migrate(_options(mu, legacy, USER_A, dry_run=True))
    assert report.imported["notebook"] == 1 and report.imported["source"] == 2
    assert rows(await mu.sys_query("SELECT * FROM notebook:legacy_nb")) == []
    assert not (mu.data_dir / "users" / USER_A / "uploads" / "legacy.pdf").exists()


async def test_import_for_a(mu: MultiUserEnv, legacy: Dict[str, Any]):
    from open_notebook.babel.migrate_user import migrate

    report = await migrate(_options(mu, legacy, USER_A))
    assert report.imported == {
        "speaker_profile": 0,
        "episode_profile": 1,
        "transformation": 1,
        "notebook": 1,
        "source": 2,
        "note": 1,
        "chat_session": 1,
        "source_embedding": 1,
        "source_insight": 1,
        "episode": 1,
        "reference": 1,
        "artifact": 1,
        "refers_to": 1,
    }, report.as_dict()
    assert report.mapped_to_defaults["transformation"] == 6
    assert report.mapped_to_defaults["speaker_profile"] == 3
    assert report.mapped_to_defaults["episode_profile"] == 2
    assert report.files_copied == 1 and report.audio_dirs_copied == 1
    assert report.chat_threads_copied == 1

    # Every imported record belongs to A, keeps its id and timestamps
    for record in [
        "notebook:legacy_nb",
        "source:legacy_src",
        "source_embedding:legacy_emb",
        "source_insight:legacy_ins",
        "note:legacy_note",
        "chat_session:legacy_chat",
        "episode:legacy_ep",
        "transformation:legacy_tr",
    ]:
        owner = rows(
            await mu.sys_query(
                "SELECT VALUE owner FROM $id", {"id": RecordID.parse(record)}
            )
        )
        assert owner == [USER_A], record
    edges = rows(
        await mu.sys_query(
            "SELECT VALUE owner FROM reference, artifact, refers_to WHERE in IN [source:legacy_src, note:legacy_note, chat_session:legacy_chat]"
        )
    )
    assert edges == [USER_A] * 3
    created = rows(await mu.sys_query("SELECT VALUE created FROM notebook:legacy_nb"))
    assert created == [OLD]

    # Links re-pointed, jobs cleared
    src = rows(await mu.sys_query("SELECT * FROM source:legacy_src"))[0]
    assert src.get("command") is None
    stored = Path(src["asset"]["file_path"])
    assert stored == (
        mu.data_dir.resolve() / "users" / USER_A / "uploads" / "legacy.pdf"
    )
    assert stored.read_bytes() == b"%PDF legacy"
    assert (legacy["folder"] / "uploads" / "legacy.pdf").exists()  # copied, not moved
    chat = rows(
        await mu.sys_query("SELECT VALUE model_override FROM chat_session:legacy_chat")
    )
    assert chat == ["model:shared_llm"]
    tr = rows(await mu.sys_query("SELECT VALUE model_id FROM transformation:legacy_tr"))
    assert [str(v) for v in tr] == ["model:shared_llm"]
    ep = rows(await mu.sys_query("SELECT * FROM episode:legacy_ep"))[0]
    assert ep.get("command") is None
    assert ep["episode_profile"]["outline_llm"] == "model:shared_llm"
    assert ep["audio_file"] == "episodes/e9/audio/x.mp3"
    assert (
        mu.data_dir
        / "users"
        / USER_A
        / "podcasts"
        / "episodes"
        / "e9"
        / "audio"
        / "x.mp3"
    ).read_bytes() == b"ID3 legacy"
    profile = rows(
        await mu.sys_query(
            "SELECT name, owner FROM episode_profile WHERE owner = $a", {"a": USER_A}
        )
    )
    assert profile == [{"name": "tech_discussion (imported)", "owner": USER_A}]
    assert (
        rows(
            await mu.sys_query(
                "SELECT * FROM model WHERE name = 'gpt-legacy' AND id = model:legacy_llm"
            )
        )
        == []
    )

    with sqlite3.connect(mu.data_dir / "sqlite-db" / "checkpoints.sqlite") as conn:
        threads = {r[0] for r in conn.execute("SELECT thread_id FROM checkpoints")}
    assert "chat_session:legacy_chat" in threads
    assert "chat_session:someone_else" not in threads


async def test_imported_data_is_visible_to_a_only(
    mu: MultiUserEnv, legacy: Dict[str, Any]
):
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=mu.app), base_url="http://t"
    ) as c:
        a, b = mu.headers(USER_A), mu.headers(USER_B)
        r = await c.get("/api/notebooks", headers=a)
        assert "notebook:legacy_nb" in r.text
        r = await c.get("/api/notebooks", headers=b)
        assert "notebook:legacy_nb" not in r.text
        r = await c.get("/api/sources/source:legacy_src/download", headers=a)
        assert r.status_code == 200 and r.content == b"%PDF legacy"
        assert (
            await c.get("/api/sources/source:legacy_src/download", headers=b)
        ).status_code == 404
        r = await c.get("/api/podcasts/episodes/episode:legacy_ep/audio", headers=a)
        assert r.status_code == 200 and r.content == b"ID3 legacy"
        assert (
            await c.get("/api/podcasts/episodes/episode:legacy_ep/audio", headers=b)
        ).status_code == 404
        # The full-text indexes picked the imported rows up
        r = await c.post(
            "/api/search", headers=a, json={"query": "pulsar", "type": "text"}
        )
        assert r.json()["total_count"] >= 2, r.text
        r = await c.post(
            "/api/search", headers=b, json={"query": "pulsar", "type": "text"}
        )
        assert r.json()["total_count"] == 0
        r = await c.get("/api/sources", headers=a)
        legacy_row = next(s for s in r.json() if s["id"] == "source:legacy_src")
        assert (
            legacy_row["status"] is None
        )  # no job: shown as a completed legacy source


async def test_rerun_is_idempotent(mu: MultiUserEnv, legacy: Dict[str, Any]):
    from open_notebook.babel.migrate_user import migrate

    report = await migrate(_options(mu, legacy, USER_A))
    assert sum(report.imported.values()) == 0, report.as_dict()
    assert report.skipped["notebook"] == 1 and report.skipped["source_embedding"] == 1
    assert report.files_copied == 0
    copies = list((mu.data_dir / "users" / USER_A / "uploads").glob("legacy*"))
    assert len(copies) == 1


async def test_another_owner_cannot_take_the_records(
    mu: MultiUserEnv, legacy: Dict[str, Any]
):
    from open_notebook.babel.migrate_user import MigrationError, migrate

    with pytest.raises(MigrationError, match="another owner"):
        await migrate(_options(mu, legacy, USER_B))
    assert (
        rows(
            await mu.sys_query(
                "SELECT * FROM notebook WHERE owner = $b AND id = notebook:legacy_nb",
                {"b": USER_B},
            )
        )
        == []
    )
    assert not (mu.data_dir / "users" / USER_B / "uploads" / "legacy.pdf").exists()


async def test_invalid_owner_is_refused(mu: MultiUserEnv, legacy: Dict[str, Any]):
    from open_notebook.babel.migrate_user import MigrationError, migrate

    with pytest.raises(MigrationError):
        await migrate(_options(mu, legacy, "../../etc"))


async def test_import_from_an_export_file(mu: MultiUserEnv, tmp_path: Path):
    """--source-file loads the export into an in-memory SurrealDB first."""
    from open_notebook.babel.migrate_user import Options, migrate
    from open_notebook.database.async_migrate import AsyncMigrationManager

    parts = []
    for version, migration in enumerate(AsyncMigrationManager().up_migrations, 1):
        parts.append(migration.sql)
        parts.append(f"CREATE _sbl_migrations:{version} SET version = {version};")
    parts.append(
        "CREATE notebook:exported_nb SET name = 'From an export', description = '';"
    )
    export = tmp_path / "person.surql"
    export.write_text("\n".join(parts))

    report = await migrate(
        Options(owner=USER_B, source_file=str(export), target_data_dir=str(mu.data_dir))
    )
    assert report.imported["notebook"] == 1, json.dumps(report.as_dict())
    owner = rows(await mu.sys_query("SELECT VALUE owner FROM notebook:exported_nb"))
    assert owner == [USER_B]
