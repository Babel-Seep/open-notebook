"""The per-person import never copies a file from outside the legacy data folder.

Regression tests for sec36/C1: the legacy database is the person's own and
untrusted. A crafted stored path (traversal, absolute path, symbolic link)
must fail the run with nothing written or copied, whichever kind of file
the import copies (uploads, podcast audio, chat history).
"""

import os
import sqlite3
import uuid
from pathlib import Path
from typing import Any, AsyncIterator, Dict, List

import pytest
import pytest_asyncio
from surrealdb import AsyncSurreal

from babel_multiuser.support import (
    NAMESPACE,
    SURREAL_PASS,
    SURREAL_URL,
    SURREAL_USER,
    MultiUserEnv,
    requires_surreal,
)

pytestmark = [requires_surreal, pytest.mark.asyncio(loop_scope="module")]

USER_C = "cccccccc-3333-4333-8333-cccccccccccc"
SECRET = "A-PRIVATE-CHAT-HISTORY\n"


def rows(value: Any):
    if isinstance(value, str):
        raise AssertionError(value)
    return value or []


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def legacy_db(mu: MultiUserEnv) -> AsyncIterator[str]:
    """A migrated, empty single-user database (records added per test)."""
    from open_notebook.database.async_migrate import AsyncMigrationManager

    database = f"legacy_{uuid.uuid4().hex[:10]}"
    db = AsyncSurreal(SURREAL_URL)
    await db.signin({"username": SURREAL_USER, "password": SURREAL_PASS})
    await db.use(NAMESPACE, database)
    try:
        for version, migration in enumerate(AsyncMigrationManager().up_migrations, 1):
            await db.query(migration.sql)
            await db.query(
                "CREATE type::thing('_sbl_migrations', $v) SET version = $v",
                {"v": version},
            )
    finally:
        await db.close()
    yield database
    await mu.sys_query(f"REMOVE DATABASE IF EXISTS {database}")


async def _set_records(database: str, statements: List[str], params: Dict[str, Any]):
    db = AsyncSurreal(SURREAL_URL)
    await db.signin({"username": SURREAL_USER, "password": SURREAL_PASS})
    await db.use(NAMESPACE, database)
    try:
        await db.query("DELETE source; DELETE episode; DELETE chat_session;")
        for statement in statements:
            rows(await db.query(statement, params))
    finally:
        await db.close()


@pytest.fixture
def victim(tmp_path: Path) -> Path:
    """A file outside the legacy data folder that the instance can read."""
    path = tmp_path / "instance" / "data" / "sqlite-db" / "checkpoints.sqlite"
    path.parent.mkdir(parents=True)
    path.write_text(SECRET)
    return path


@pytest.fixture
def legacy_dir(tmp_path: Path) -> Path:
    root = tmp_path / "staging" / "data"
    (root / "uploads").mkdir(parents=True)
    (root / "uploads" / "real.pdf").write_bytes(b"%PDF")
    (root / "podcasts" / "episodes" / "e1" / "audio").mkdir(parents=True)
    return root


def _options(mu: MultiUserEnv, database: str, legacy_dir: Path, **extra):
    from open_notebook.babel.migrate_user import Options

    return Options(
        owner=USER_C,
        source_url=SURREAL_URL,
        source_namespace=NAMESPACE,
        source_database=database,
        source_user=SURREAL_USER,
        source_password=SURREAL_PASS,
        source_data_dir=str(legacy_dir),
        target_data_dir=str(mu.data_dir),
        **extra,
    )


async def _nothing_happened(mu: MultiUserEnv) -> None:
    user_dir = mu.data_dir / "users" / USER_C
    copied = (
        [p for p in user_dir.rglob("*") if p.is_file()] if user_dir.exists() else []
    )
    assert copied == [], copied
    for table in ["source", "episode", "chat_session"]:
        owned = rows(
            await mu.sys_query(f"SELECT * FROM {table} WHERE owner = $c", {"c": USER_C})
        )
        assert owned == [], table


def _poc_path(victim: Path) -> str:
    """The reviewer's PoC: the text after the last /uploads/ climbs out."""
    k = 30
    return (
        "data/uploads/"
        + "/".join(f"q{i}" for i in range(k))
        + "/uploads/"
        + "../" * k
        + str(victim).lstrip("/")
    )


@pytest.mark.parametrize(
    "kind",
    ["poc", "absolute", "relative_climb", "nested", "dot"],
)
async def test_crafted_upload_paths_fail_the_run(
    mu: MultiUserEnv, legacy_db: str, legacy_dir: Path, victim: Path, kind: str
):
    from open_notebook.babel.migrate_user import MigrationError, migrate

    stored = {
        "poc": _poc_path(victim),
        "absolute": str(victim),
        "relative_climb": "/app/data/uploads/../../" + str(victim).lstrip("/"),
        "nested": "/app/data/uploads/sub/real.pdf",
        "dot": "/app/data/uploads/./real.pdf",
    }[kind]
    await _set_records(
        legacy_db,
        [
            "CREATE source:evil SET title = 'evil', topics = [], asset = { file_path: $p }"
        ],
        {"p": stored},
    )
    with pytest.raises(MigrationError, match="source:evil"):
        await migrate(_options(mu, legacy_db, legacy_dir))
    await _nothing_happened(mu)
    assert victim.read_text() == SECRET


async def test_symlinked_upload_fails_the_run(
    mu: MultiUserEnv, legacy_db: str, legacy_dir: Path, victim: Path
):
    from open_notebook.babel.migrate_user import MigrationError, migrate

    (legacy_dir / "uploads" / "link.pdf").symlink_to(victim)
    await _set_records(
        legacy_db,
        [
            "CREATE source:evil SET title = 'evil', topics = [], asset = { file_path: $p }"
        ],
        {"p": "/app/data/uploads/link.pdf"},
    )
    with pytest.raises(MigrationError, match="symbolic link"):
        await migrate(_options(mu, legacy_db, legacy_dir))
    await _nothing_happened(mu)


async def test_symlinked_uploads_folder_fails_the_run(
    mu: MultiUserEnv, legacy_db: str, tmp_path: Path, victim: Path
):
    """A link anywhere below the data folder is refused, not only the file."""
    from open_notebook.babel.migrate_user import MigrationError, migrate

    root = tmp_path / "staging2" / "data"
    root.mkdir(parents=True)
    (root / "uploads").symlink_to(victim.parent, target_is_directory=True)
    await _set_records(
        legacy_db,
        [
            "CREATE source:evil SET title = 'evil', topics = [], asset = { file_path: $p }"
        ],
        {"p": "/app/data/uploads/checkpoints.sqlite"},
    )
    with pytest.raises(MigrationError):
        await migrate(_options(mu, legacy_db, root))
    await _nothing_happened(mu)


@pytest.mark.parametrize(
    "kind", ["climb", "inner_climb", "absolute_climb", "symlink", "short"]
)
async def test_crafted_audio_paths_fail_the_run(
    mu: MultiUserEnv, legacy_db: str, legacy_dir: Path, victim: Path, kind: str
):
    from open_notebook.babel.migrate_user import MigrationError, migrate

    up = "../" * 12
    if kind == "symlink":
        (legacy_dir / "podcasts" / "episodes" / "e1" / "audio" / "a.mp3").symlink_to(
            victim
        )
    audio = {
        "climb": "episodes/" + up + str(victim).lstrip("/"),
        "inner_climb": "episodes/e1/audio/" + up + str(victim).lstrip("/"),
        "absolute_climb": "/app/data/podcasts/episodes/e1/"
        + up
        + str(victim).lstrip("/"),
        "symlink": "episodes/e1/audio/a.mp3",
        "short": "episodes/a.mp3",
    }[kind]
    await _set_records(
        legacy_db,
        [
            "CREATE episode:evil SET name = 'evil', briefing = 'b', content = 'c', "
            "episode_profile = {}, speaker_profile = {}, audio_file = $a"
        ],
        {"a": audio},
    )
    with pytest.raises(MigrationError, match="episode:evil"):
        await migrate(_options(mu, legacy_db, legacy_dir))
    await _nothing_happened(mu)


async def test_symlinked_chat_history_fails_the_run(
    mu: MultiUserEnv, legacy_db: str, legacy_dir: Path, tmp_path: Path
):
    from open_notebook.babel.migrate_user import MigrationError, migrate

    other = tmp_path / "instance-history.sqlite"
    with sqlite3.connect(other) as conn:
        conn.execute("CREATE TABLE checkpoints (thread_id TEXT)")
        conn.execute("INSERT INTO checkpoints VALUES ('chat_session:victim')")
    (legacy_dir / "sqlite-db").mkdir()
    (legacy_dir / "sqlite-db" / "checkpoints.sqlite").symlink_to(other)
    await _set_records(legacy_db, ["CREATE chat_session:mine SET title = 'mine'"], {})
    with pytest.raises(MigrationError, match="chat history"):
        await migrate(_options(mu, legacy_db, legacy_dir))
    await _nothing_happened(mu)


async def test_a_new_session_cannot_adopt_existing_history(
    mu: MultiUserEnv, legacy_db: str, legacy_dir: Path
):
    """The shared history keeps deleted sessions' threads: never reattach one."""
    from langgraph.checkpoint.sqlite import SqliteSaver

    from open_notebook.babel.migrate_user import MigrationError, migrate

    target = mu.data_dir / "sqlite-db" / "checkpoints.sqlite"
    target.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(target) as conn:
        SqliteSaver(conn).setup()
        conn.execute(
            "INSERT INTO checkpoints (thread_id, checkpoint_ns, checkpoint_id, type, checkpoint, metadata) "
            "VALUES ('chat_session:deleted_by_a', '', 'c1', 'json', x'7b7d', x'7b7d')"
        )
    await _set_records(
        legacy_db, ["CREATE chat_session:deleted_by_a SET title = 'stolen'"], {}
    )
    with pytest.raises(MigrationError, match="chat_session:deleted_by_a"):
        await migrate(_options(mu, legacy_db, legacy_dir))
    await _nothing_happened(mu)


async def test_drop_unsafe_files_imports_the_record_without_the_file(
    mu: MultiUserEnv, legacy_db: str, legacy_dir: Path, victim: Path
):
    from open_notebook.babel.migrate_user import migrate

    await _set_records(
        legacy_db,
        [
            "CREATE source:evil SET title = 'evil', topics = [], asset = { file_path: $p }",
            "CREATE source:fine SET title = 'fine', topics = [], asset = { file_path: '/app/data/uploads/real.pdf' }",
        ],
        {"p": _poc_path(victim)},
    )
    report = await migrate(_options(mu, legacy_db, legacy_dir, drop_unsafe_files=True))
    assert any("source:evil" in w for w in report.warnings)
    evil = rows(await mu.sys_query("SELECT * FROM source:evil"))[0]
    assert evil["owner"] == USER_C and not (evil.get("asset") or {}).get("file_path")
    fine = rows(await mu.sys_query("SELECT * FROM source:fine"))[0]
    copied = Path(fine["asset"]["file_path"])
    assert copied.read_bytes() == b"%PDF"
    files = sorted(
        os.path.relpath(p, mu.data_dir / "users" / USER_C)
        for p in (mu.data_dir / "users" / USER_C).rglob("*")
        if p.is_file()
    )
    assert files == ["uploads/real.pdf"]
