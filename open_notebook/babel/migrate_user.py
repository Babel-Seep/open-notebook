"""Import one person's single-user Open Notebook into the shared database.

Babel runs this once per existing person when moving to the shared,
multi-user instance:

    python -m open_notebook.babel.migrate_user --owner <babel-user-uuid> \\
        --source-url ws://surrealdb:8000/rpc \\
        --source-namespace open_notebook --source-database <their-db> \\
        --source-data-dir /old/data [--dry-run]

or, from an export (`surreal export ...`), loaded into an in-memory
SurrealDB first:

    python -m open_notebook.babel.migrate_user --owner <uuid> \\
        --source-file person.surql --source-data-dir /old/data

The target is the shared database the API uses (SURREAL_* variables), on the
system connection. Run it inside the API container (so DATA_FOLDER resolves
like the API's), after the API has started once in multi-user mode (the
Babel schema must be in place). Source passwords come from the environment
(BABEL_MIGRATE_SOURCE_PASSWORD, else SURREAL_PASSWORD), never the command
line.

What it does:

- copies every record of the person's own tables (notebooks, sources,
  chunks, insights, notes, chat sessions, podcast episodes and the
  reference / artifact / refers_to edges), keeping record ids and
  timestamps, with `owner` set to the Babel user id;
- transformations and podcast profiles identical to the shared defaults are
  mapped to them; the others are imported as the person's own (renamed
  "<name> (imported)" if the name is taken by a default);
- links to models are re-pointed to the shared models with the same
  provider, name and type (cleared when there is none); links to jobs are
  cleared (the job queue is not migrated);
- uploaded files are copied (or moved, --move-files) to
  `<DATA_FOLDER>/users/<owner>/uploads` and the sources re-pointed at them;
  podcast audio to `<DATA_FOLDER>/users/<owner>/podcasts`; chat histories
  are copied into the shared checkpoint database.

Global configuration (models, credentials, default models, settings) is NOT
imported: the shared instance's is provisioned by Babel.

Re-running is safe: records already imported for the same person are
skipped. A record id that exists for somebody else (or as a global record)
aborts the run before anything is written.
"""

import argparse
import asyncio
import hashlib
import json
import os
import shutil
import sqlite3
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple

from surrealdb import AsyncSurreal, RecordID

from open_notebook.babel.config import is_valid_owner

# Import order: parents before children, nodes before edges.
USER_NODE_TABLES = [
    "notebook",
    "source",
    "note",
    "chat_session",
    "source_embedding",
    "source_insight",
    "episode",
]
USER_EDGE_TABLES = ["reference", "artifact", "refers_to"]
BATCH_SIZE = 50


class MigrationError(RuntimeError):
    pass


@dataclass
class Options:
    owner: str
    source_url: Optional[str] = None
    source_namespace: Optional[str] = None
    source_database: Optional[str] = None
    source_user: Optional[str] = None
    source_password: Optional[str] = None
    source_signin: str = "root"
    source_file: Optional[str] = None
    source_data_dir: Optional[str] = None
    target_data_dir: Optional[str] = None
    stored_data_dir: Optional[str] = None
    move_files: bool = False
    dry_run: bool = False
    skip_version_check: bool = False


@dataclass
class Report:
    imported: Dict[str, int] = field(default_factory=dict)
    skipped: Dict[str, int] = field(default_factory=dict)
    mapped_to_defaults: Dict[str, int] = field(default_factory=dict)
    files_copied: int = 0
    audio_dirs_copied: int = 0
    chat_threads_copied: int = 0
    warnings: List[str] = field(default_factory=list)

    def bump(self, bucket: Dict[str, int], table: str, n: int = 1) -> None:
        bucket[table] = bucket.get(table, 0) + n

    def as_dict(self) -> Dict[str, Any]:
        return {
            "imported": self.imported,
            "skipped_already_imported": self.skipped,
            "mapped_to_defaults": self.mapped_to_defaults,
            "files_copied": self.files_copied,
            "audio_dirs_copied": self.audio_dirs_copied,
            "chat_threads_copied": self.chat_threads_copied,
            "warnings": self.warnings,
        }


def _rows(result: Any) -> List[Any]:
    if isinstance(result, str):
        raise MigrationError(result)
    if result is None:
        return []
    return result if isinstance(result, list) else [result]


def _sid(value: Any) -> Optional[str]:
    return str(value) if value is not None else None


# ---------------------------------------------------------------- connections


async def open_source(opts: Options) -> Any:
    if opts.source_file:
        db = AsyncSurreal("mem://")
        await db.use("babel_migrate", "source")
        text = Path(opts.source_file).read_text(encoding="utf-8")
        result = await db.query(text)
        if isinstance(result, str):
            raise MigrationError(f"Could not load {opts.source_file}: {result}")
        return db
    if not (opts.source_url and opts.source_namespace and opts.source_database):
        raise MigrationError(
            "Give --source-file, or --source-url with --source-namespace and "
            "--source-database"
        )
    db = AsyncSurreal(opts.source_url)
    credentials: Dict[str, Any] = {
        "username": opts.source_user,
        "password": opts.source_password,
    }
    if opts.source_signin == "database":
        credentials.update(
            namespace=opts.source_namespace, database=opts.source_database
        )
    await db.signin(credentials)
    await db.use(opts.source_namespace, opts.source_database)
    return db


async def _latest_version(query) -> int:
    rows = _rows(await query("SELECT VALUE version FROM _sbl_migrations"))
    return max((int(v) for v in rows if v is not None), default=0)


# ---------------------------------------------------------------- remapping


def _model_key(row: Dict[str, Any]) -> Tuple[str, str, str]:
    return (str(row.get("provider")), str(row.get("name")), str(row.get("type")))


class ModelMap:
    """Source model id -> shared model id with the same provider/name/type."""

    def __init__(self, source_models: Iterable[Dict], target_models: Iterable[Dict]):
        by_key = {_model_key(m): RecordID.parse(str(m["id"])) for m in target_models}
        self._map: Dict[str, Any] = {}
        for m in source_models:
            target = by_key.get(_model_key(m))
            if target is not None:
                self._map[str(m["id"])] = target

    def record(self, value: Any) -> Any:
        """Re-point a record<model> link (None when unmatched)."""
        if value is None:
            return None
        return self._map.get(str(value))

    def string(self, value: Any) -> Optional[str]:
        """Re-point a model id stored as a string."""
        mapped = self.record(value)
        return str(mapped) if mapped is not None else None


def _strip(row: Dict[str, Any]) -> Dict[str, Any]:
    clean = dict(row)
    clean.pop("owner", None)
    return clean


def _set_or_drop(row: Dict[str, Any], key: str, value: Any) -> None:
    """Set a field, or remove it when there is no value (NONE, not NULL)."""
    if value is None:
        row.pop(key, None)
    else:
        row[key] = value


def _same(a: Dict[str, Any], b: Dict[str, Any], keys: Iterable[str]) -> bool:
    return all(a.get(k) == b.get(k) for k in keys)


def _speakers_signature(row: Dict[str, Any]) -> List[Tuple]:
    return [
        (s.get("name"), s.get("voice_id"), s.get("backstory"), s.get("personality"))
        for s in row.get("speakers") or []
    ]


def _free_name(name: str, taken: set) -> str:
    candidate = f"{name} (imported)"
    n = 2
    while candidate in taken:
        candidate = f"{name} (imported {n})"
        n += 1
    return candidate


# ---------------------------------------------------------------- files


def _file_digest(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _relative_after(path: str, marker: str) -> Optional[str]:
    """The part of `path` after the last `/<marker>/` segment."""
    normalized = path.replace("\\", "/")
    token = f"/{marker}/"
    if normalized.startswith(f"{marker}/"):
        return normalized[len(marker) + 1 :]
    if token in normalized:
        return normalized.rsplit(token, 1)[1]
    return None


class FilePlanner:
    def __init__(self, opts: Options, report: Report):
        from open_notebook import config

        self.opts = opts
        self.report = report
        self.source_dir = Path(opts.source_data_dir) if opts.source_data_dir else None
        target = Path(opts.target_data_dir or config.DATA_FOLDER)
        self.target_user_dir = target / "users" / opts.owner
        stored = (
            Path(opts.stored_data_dir) if opts.stored_data_dir else target.resolve()
        )
        self.stored_user_dir = stored / "users" / opts.owner
        self.target_data_dir = target
        self._planned_names: set = set()
        # File operations run only after the records passed the conflict
        # check (apply()), never in a dry run.
        self._pending: List[Callable[[], None]] = []

    def apply(self) -> None:
        if self.opts.dry_run:
            return
        for operation in self._pending:
            operation()
        self._pending.clear()

    def upload(self, stored_path: str) -> str:
        """Copy one uploaded file; return the path to store on the source."""
        name = os.path.basename(stored_path.replace("\\", "/").rstrip("/")) or "file"
        candidates: List[Path] = []
        rel = _relative_after(stored_path, "uploads")
        if self.source_dir is not None and rel:
            candidates.append(self.source_dir / "uploads" / rel)
        candidates.append(Path(stored_path))
        found = next((c for c in candidates if c.is_file()), None)

        uploads = self.target_user_dir / "uploads"
        final = self._unique(uploads, name, found)
        if found is None:
            self.report.warnings.append(f"uploaded file not found: {stored_path}")
        else:
            found_path: Path = found
            destination = uploads / final

            def copy_upload(src: Path = found_path, dst: Path = destination) -> None:
                if dst.exists():
                    return
                dst.parent.mkdir(parents=True, exist_ok=True)
                if self.opts.move_files:
                    shutil.move(str(src), dst)
                else:
                    shutil.copy2(src, dst)
                self.report.files_copied += 1

            self._pending.append(copy_upload)
        return str(self.stored_user_dir / "uploads" / final)

    def _unique(self, folder: Path, name: str, source: Optional[Path]) -> str:
        stem, suffix = os.path.splitext(name)
        n = 0
        while True:
            candidate = name if n == 0 else f"{stem} ({n}){suffix}"
            path = folder / candidate
            if candidate not in self._planned_names and not path.exists():
                self._planned_names.add(candidate)
                return candidate
            # A re-run finds its own copy: reuse it when the content matches.
            if (
                source is not None
                and path.is_file()
                and path.stat().st_size == source.stat().st_size
                and _file_digest(path) == _file_digest(source)
            ):
                self._planned_names.add(candidate)
                return candidate
            n += 1

    def audio(self, audio_file: Optional[str]) -> Optional[str]:
        """Copy an episode's audio folder; return the relative audio_file."""
        if not audio_file:
            return audio_file
        rel = audio_file
        if os.path.isabs(audio_file) or "://" in audio_file:
            rel = _relative_after(audio_file, "podcasts") or ""
        rel = rel.replace("\\", "/").lstrip("/")
        parts = rel.split("/")
        if len(parts) < 2 or parts[0] != "episodes" or ".." in parts:
            self.report.warnings.append(
                f"podcast audio path not migrated: {audio_file}"
            )
            return audio_file
        if self.source_dir is None:
            self.report.warnings.append(
                f"podcast audio not copied (no --source-data-dir): {audio_file}"
            )
            return rel
        src_dir = self.source_dir / "podcasts" / "episodes" / parts[1]
        dst_dir = self.target_user_dir / "podcasts" / "episodes" / parts[1]
        if not src_dir.is_dir():
            self.report.warnings.append(f"podcast audio folder not found: {src_dir}")
        else:

            def copy_audio(src: Path = src_dir, dst: Path = dst_dir) -> None:
                if dst.exists():
                    return
                dst.parent.mkdir(parents=True, exist_ok=True)
                if self.opts.move_files:
                    shutil.move(str(src), dst)
                else:
                    shutil.copytree(src, dst)
                self.report.audio_dirs_copied += 1

            self._pending.append(copy_audio)
        return rel

    def chat_history(self, thread_ids: List[str]) -> None:
        """Copy LangGraph checkpoints of the imported chat sessions."""
        if not thread_ids or self.source_dir is None:
            return
        source_db = self.source_dir / "sqlite-db" / "checkpoints.sqlite"
        if not source_db.is_file():
            self.report.warnings.append(f"no chat history database at {source_db}")
            return
        target_db = self.target_data_dir / "sqlite-db" / "checkpoints.sqlite"
        if self.opts.dry_run:
            return
        target_db.parent.mkdir(parents=True, exist_ok=True)
        # Create LangGraph's tables if the API never used chat yet.
        from langgraph.checkpoint.sqlite import SqliteSaver

        with sqlite3.connect(target_db) as setup_conn:
            SqliteSaver(setup_conn).setup()
        conn = sqlite3.connect(target_db)
        try:
            conn.execute("ATTACH DATABASE ? AS src", (str(source_db),))
            placeholders = ",".join("?" for _ in thread_ids)
            copied = conn.execute(
                f"SELECT COUNT(DISTINCT thread_id) FROM src.checkpoints WHERE thread_id IN ({placeholders})",
                thread_ids,
            ).fetchone()[0]
            for table in ("checkpoints", "writes"):
                src_cols = {
                    r[1] for r in conn.execute(f"PRAGMA src.table_info({table})")
                }
                dst_cols = [
                    r[1] for r in conn.execute(f"PRAGMA main.table_info({table})")
                ]
                cols = [c for c in dst_cols if c in src_cols]
                if not cols:
                    continue
                col_list = ", ".join(cols)
                conn.execute(
                    f"INSERT OR IGNORE INTO main.{table} ({col_list}) "
                    f"SELECT {col_list} FROM src.{table} WHERE thread_id IN ({placeholders})",
                    thread_ids,
                )
            conn.commit()
            conn.execute("DETACH DATABASE src")
            self.report.chat_threads_copied += int(copied or 0)
        finally:
            conn.close()


# ---------------------------------------------------------------- migration


async def migrate(opts: Options) -> Report:
    from open_notebook.babel.context import system_scope
    from open_notebook.database.repository import repo_query

    if not is_valid_owner(opts.owner):
        raise MigrationError("--owner must be a Babel user id (lowercase UUID)")
    report = Report()
    source = await open_source(opts)
    try:
        with system_scope():
            return await _migrate(opts, source, repo_query, report)
    finally:
        await source.close()


async def _migrate(opts: Options, source: Any, target_query, report: Report) -> Report:
    async def src(sql: str, params: Optional[dict] = None) -> List[Dict[str, Any]]:
        return _rows(await source.query(sql, params))

    async def tgt(sql: str, params: Optional[dict] = None) -> List[Dict[str, Any]]:
        return _rows(await target_query(sql, params))

    # The target must be the shared database with the Babel schema in place.
    fields = (await target_query("INFO FOR TABLE notebook")) or {}
    if "owner" not in (fields.get("fields") or {}):
        raise MigrationError(
            "The target database has no Babel schema: start the API once with "
            "BABEL_MULTIUSER=1 first"
        )
    if not opts.skip_version_check:
        source_version = await _latest_version(src)
        target_version = await _latest_version(tgt)
        if source_version != target_version:
            raise MigrationError(
                f"Source database is at migration {source_version}, target at "
                f"{target_version}: start the old instance on the same Open "
                "Notebook version first so it migrates"
            )
    owned = await tgt(
        "SELECT VALUE id FROM notebook WHERE owner = $o LIMIT 1", {"o": opts.owner}
    )
    if owned:
        report.warnings.append(
            "the target already has data for this person; already imported "
            "records are skipped"
        )

    models = ModelMap(
        await src("SELECT id, provider, name, type FROM model"),
        await tgt("SELECT id, provider, name, type FROM model"),
    )
    files = FilePlanner(opts, report)
    plan: Dict[str, List[Dict[str, Any]]] = {}

    # ---- mixed tables: map to shared defaults or import as the person's own
    speaker_map: Dict[str, Any] = {}
    global_speakers = await tgt("SELECT * FROM speaker_profile WHERE owner = NONE")
    own_names = set(
        await tgt(
            "SELECT VALUE name FROM speaker_profile WHERE owner = $o", {"o": opts.owner}
        )
    )
    taken = {g.get("name") for g in global_speakers} | own_names
    plan["speaker_profile"] = []
    for row in await src("SELECT * FROM speaker_profile"):
        match = next(
            (
                g
                for g in global_speakers
                if g.get("name") == row.get("name")
                and g.get("description") == row.get("description")
                and _speakers_signature(g) == _speakers_signature(row)
            ),
            None,
        )
        if match is not None:
            speaker_map[str(row["id"])] = RecordID.parse(str(match["id"]))
            report.bump(report.mapped_to_defaults, "speaker_profile")
            continue
        new = _strip(row)
        if new.get("name") in {g.get("name") for g in global_speakers}:
            new["name"] = _free_name(new["name"], taken)
        taken.add(new.get("name"))
        _set_or_drop(new, "voice_model", models.record(new.get("voice_model")))
        for speaker in new.get("speakers") or []:
            if "voice_model" in speaker:
                _set_or_drop(
                    speaker, "voice_model", models.record(speaker.get("voice_model"))
                )
        speaker_map[str(row["id"])] = row["id"]
        plan["speaker_profile"].append(new)

    global_episodes = await tgt("SELECT * FROM episode_profile WHERE owner = NONE")
    taken = {g.get("name") for g in global_episodes} | set(
        await tgt(
            "SELECT VALUE name FROM episode_profile WHERE owner = $o", {"o": opts.owner}
        )
    )
    plan["episode_profile"] = []
    episode_keys = [
        "name",
        "description",
        "default_briefing",
        "num_segments",
        "language",
        "max_tokens",
    ]
    for row in await src("SELECT * FROM episode_profile"):
        speaker = speaker_map.get(_sid(row.get("speaker_config")) or "")
        match = next(
            (
                g
                for g in global_episodes
                if _same(g, row, episode_keys)
                and _sid(g.get("speaker_config")) == _sid(speaker)
            ),
            None,
        )
        if match is not None:
            report.bump(report.mapped_to_defaults, "episode_profile")
            continue
        new = _strip(row)
        if new.get("name") in {g.get("name") for g in global_episodes}:
            new["name"] = _free_name(new["name"], taken)
        taken.add(new.get("name"))
        _set_or_drop(new, "speaker_config", speaker)
        _set_or_drop(new, "outline_llm", models.record(new.get("outline_llm")))
        _set_or_drop(new, "transcript_llm", models.record(new.get("transcript_llm")))
        plan["episode_profile"].append(new)

    global_transformations = await tgt(
        "SELECT * FROM transformation WHERE owner = NONE"
    )
    plan["transformation"] = []
    tr_keys = ["name", "title", "description", "prompt", "apply_default"]
    for row in await src("SELECT * FROM transformation"):
        if any(_same(g, row, tr_keys) for g in global_transformations):
            report.bump(report.mapped_to_defaults, "transformation")
            continue
        new = _strip(row)
        _set_or_drop(new, "model_id", models.record(new.get("model_id")))
        plan["transformation"].append(new)

    # ---- the person's own tables
    source_ids = {str(r) for r in await src("SELECT VALUE id FROM source")}
    for table in USER_NODE_TABLES:
        plan[table] = []
        for row in await src(f"SELECT * FROM {table}"):
            new = _strip(row)
            if table == "source":
                new.pop("command", None)
                asset = new.get("asset") or {}
                if isinstance(asset, dict) and asset.get("file_path"):
                    asset = dict(asset)
                    asset["file_path"] = files.upload(str(asset["file_path"]))
                    new["asset"] = asset
            elif table in ("source_embedding", "source_insight"):
                if _sid(new.get("source")) not in source_ids:
                    report.warnings.append(f"skipped orphan {new['id']}")
                    continue
            elif table == "chat_session":
                if new.get("model_override"):
                    _set_or_drop(
                        new, "model_override", models.string(new["model_override"])
                    )
            elif table == "episode":
                new.pop("command", None)
                _set_or_drop(new, "audio_file", files.audio(new.get("audio_file")))
                for snapshot, keys in (
                    ("episode_profile", ("outline_llm", "transcript_llm")),
                    ("speaker_profile", ("voice_model",)),
                ):
                    data = new.get(snapshot)
                    if isinstance(data, dict):
                        data = dict(data)
                        for key in keys:
                            if data.get(key):
                                _set_or_drop(data, key, models.string(data[key]))
                        for speaker in data.get("speakers") or []:
                            if isinstance(speaker, dict) and speaker.get("voice_model"):
                                _set_or_drop(
                                    speaker,
                                    "voice_model",
                                    models.string(speaker["voice_model"]),
                                )
                        new[snapshot] = data
            plan[table].append(new)

    node_ids = {str(r["id"]) for t in plan.values() for r in t}
    for table in USER_EDGE_TABLES:
        plan[table] = []
        for row in await src(f"SELECT * FROM {table}"):
            if (
                _sid(row.get("in")) not in node_ids
                or _sid(row.get("out")) not in node_ids
            ):
                report.warnings.append(f"skipped dangling edge {row['id']}")
                continue
            plan[table].append(_strip(row))

    # ---- conflicts: never overwrite or adopt somebody else's record
    conflicts: List[str] = []
    to_insert: Dict[str, List[Dict[str, Any]]] = {}
    for table, rows in plan.items():
        if not rows:
            continue
        existing = {
            str(r["id"]): r.get("owner")
            for r in await tgt(
                "SELECT id, owner FROM $ids", {"ids": [r["id"] for r in rows]}
            )
        }
        fresh = []
        for row in rows:
            owner = existing.get(str(row["id"]), "<absent>")
            if owner == "<absent>":
                fresh.append(row)
            elif owner == opts.owner:
                report.bump(report.skipped, table)
            else:
                conflicts.append(str(row["id"]))
        to_insert[table] = fresh
    if conflicts:
        raise MigrationError(
            "Record ids already used by another owner or by global data: "
            + ", ".join(conflicts[:20])
            + (" ..." if len(conflicts) > 20 else "")
        )

    # ---- write: files first, so no record ever points at a missing copy
    files.apply()
    order = (
        ["speaker_profile", "episode_profile", "transformation"]
        + USER_NODE_TABLES
        + USER_EDGE_TABLES
    )
    for table in order:
        rows = to_insert.get(table) or []
        for row in rows:
            row["owner"] = opts.owner
        report.bump(report.imported, table, len(rows))
        if opts.dry_run or not rows:
            continue
        statement = (
            "INSERT RELATION INTO" if table in USER_EDGE_TABLES else "INSERT INTO"
        )
        for i in range(0, len(rows), BATCH_SIZE):
            batch = rows[i : i + BATCH_SIZE]
            # OPTION IMPORT keeps the stored timestamps: created/updated have
            # VALUE clauses that would otherwise reset them to now.
            await tgt(f"OPTION IMPORT; {statement} {table} $rows;", {"rows": batch})

    files.chat_history([str(r["id"]) for r in plan.get("chat_session", [])])
    return report


# ---------------------------------------------------------------- CLI


def _parse_args(argv: Optional[List[str]]) -> Options:
    parser = argparse.ArgumentParser(
        prog="python -m open_notebook.babel.migrate_user",
        description="Import a single-user Open Notebook into the shared Babel database.",
    )
    parser.add_argument("--owner", required=True, help="Babel user id (lowercase UUID)")
    source = parser.add_argument_group("source database")
    source.add_argument("--source-file", help="export file (surreal export) to import")
    source.add_argument("--source-url", help="e.g. ws://surrealdb:8000/rpc")
    source.add_argument("--source-namespace")
    source.add_argument("--source-database")
    source.add_argument("--source-user", default=None, help="default: SURREAL_USER")
    source.add_argument(
        "--source-password-env",
        default="BABEL_MIGRATE_SOURCE_PASSWORD",
        help="environment variable holding the source password (default "
        "BABEL_MIGRATE_SOURCE_PASSWORD, falling back to SURREAL_PASSWORD)",
    )
    source.add_argument(
        "--source-signin",
        choices=["root", "database"],
        default="root",
        help="sign in as a root user (default) or a database-level user",
    )
    data = parser.add_argument_group("files")
    data.add_argument("--source-data-dir", help="the person's old data folder")
    data.add_argument(
        "--target-data-dir", help="shared data folder (default: DATA_FOLDER)"
    )
    data.add_argument(
        "--stored-data-dir",
        help="the shared data folder as the API sees it, if different "
        "(e.g. /app/data when running outside the container)",
    )
    parser.add_argument(
        "--move-files", action="store_true", help="move instead of copy"
    )
    parser.add_argument("--dry-run", action="store_true", help="plan and report only")
    parser.add_argument(
        "--skip-version-check",
        action="store_true",
        help="import even if the source is at another migration version",
    )
    args = parser.parse_args(argv)
    password = os.environ.get(args.source_password_env) or os.environ.get(
        "SURREAL_PASSWORD"
    )
    return Options(
        owner=args.owner,
        source_url=args.source_url,
        source_namespace=args.source_namespace,
        source_database=args.source_database,
        source_user=args.source_user or os.environ.get("SURREAL_USER"),
        source_password=password,
        source_signin=args.source_signin,
        source_file=args.source_file,
        source_data_dir=args.source_data_dir,
        target_data_dir=args.target_data_dir,
        stored_data_dir=args.stored_data_dir,
        move_files=args.move_files,
        dry_run=args.dry_run,
        skip_version_check=args.skip_version_check,
    )


def main(argv: Optional[List[str]] = None) -> int:
    from dotenv import load_dotenv

    load_dotenv()
    opts = _parse_args(argv)
    try:
        report = asyncio.run(migrate(opts))
    except MigrationError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    summary = report.as_dict()
    summary["dry_run"] = opts.dry_run
    print(json.dumps(summary, indent=2, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
