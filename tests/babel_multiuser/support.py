"""Shared helpers and the `mu` fixture for the Babel multi-user tests.

These tests run against a REAL SurrealDB (v2.7, the version Babel runs), not
mocks: permissions are the security boundary under test. They are skipped
unless BABEL_TEST_SURREAL_URL points at a throwaway instance, e.g.

    docker run -d --name on-multiuser-surrealdb-test -p 127.0.0.1:18000:8000 \\
        surrealdb/surrealdb:v2.7.0 start --user root --pass root memory
    BABEL_TEST_SURREAL_URL=ws://127.0.0.1:18000/rpc uv run pytest tests/babel_multiuser

Each test module gets its own fresh database. The API app is rebuilt from
api/main.py with BABEL_MULTIUSER=1 for the module and rebuilt again with the
caller's environment afterwards, so the rest of the suite keeps the upstream
app.
"""

import importlib
import os
import secrets
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any, AsyncIterator, Dict, Optional

import pytest
import pytest_asyncio
from surrealdb import AsyncSurreal

SURREAL_URL = os.environ.get("BABEL_TEST_SURREAL_URL", "").strip()
SURREAL_USER = os.environ.get("BABEL_TEST_SURREAL_USER", "root")
SURREAL_PASS = os.environ.get("BABEL_TEST_SURREAL_PASS", "root")

requires_surreal = pytest.mark.skipif(
    not SURREAL_URL,
    reason="set BABEL_TEST_SURREAL_URL to a throwaway SurrealDB v2.7 instance",
)

USER_A = "aaaaaaaa-1111-4111-8111-aaaaaaaaaaaa"
USER_B = "bbbbbbbb-2222-4222-8222-bbbbbbbbbbbb"
NAMESPACE = "babel_test"


@dataclass
class MultiUserEnv:
    app: Any
    key: str
    namespace: str
    database: str
    data_dir: Path

    def token(
        self, sub: str = USER_A, key: Optional[str] = None, **overrides: Any
    ) -> str:
        """Sign a token like Babel's router; `None` overrides drop a claim."""
        from open_notebook.babel.jwt import encode

        now = int(time.time())
        claims: Dict[str, Any] = {
            "ns": self.namespace,
            "db": self.database,
            "ac": "babel_user",
            "sub": sub,
            "iat": now,
            "exp": now + 300,
        }
        claims.update(overrides)
        claims = {k: v for k, v in claims.items() if v is not None}
        return encode(claims, key or self.key)

    def system_token(self) -> str:
        return self.token(sub="system", babel_role="system")

    def headers(self, sub: str = USER_A) -> Dict[str, str]:
        return {"Authorization": f"Bearer {self.token(sub)}"}

    async def system_conn(self) -> Any:
        db = AsyncSurreal(SURREAL_URL)
        await db.signin({"username": SURREAL_USER, "password": SURREAL_PASS})
        await db.use(self.namespace, self.database)
        return db

    async def user_conn(self, sub: str) -> Any:
        db = AsyncSurreal(SURREAL_URL)
        await db.authenticate(self.token(sub))
        await db.use(self.namespace, self.database)
        return db

    async def sys_query(self, sql: str, params: Optional[dict] = None) -> Any:
        db = await self.system_conn()
        try:
            return await db.query(sql, params)
        finally:
            await db.close()


def _reload_api() -> Any:
    """Rebuild api.main (and the modules binding job helpers) for the env."""
    import surreal_commands.core.service as sc_service

    # surreal-commands caches its service (with the DB URL/ns/db) on first use
    sc_service._command_service = None
    import open_notebook.babel as babel

    babel._installed = False
    import api.main

    main = importlib.reload(api.main)
    import api.command_service
    import api.podcast_service
    import api.routers.embedding_rebuild

    importlib.reload(api.command_service)
    importlib.reload(api.podcast_service)
    importlib.reload(api.routers.embedding_rebuild)
    return main


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def mu(tmp_path_factory: pytest.TempPathFactory) -> AsyncIterator[MultiUserEnv]:
    """A fresh database with upstream migrations + the Babel schema applied
    through the real API lifespan, and the multi-user API app."""
    from open_notebook import config

    key = secrets.token_hex(64)
    database = f"mu_{uuid.uuid4().hex[:12]}"
    data_dir = tmp_path_factory.mktemp("babel-data")
    mp = pytest.MonkeyPatch()
    mp.setenv("SURREAL_URL", SURREAL_URL)
    mp.setenv("SURREAL_USER", SURREAL_USER)
    mp.setenv("SURREAL_PASSWORD", SURREAL_PASS)
    mp.setenv("SURREAL_NAMESPACE", NAMESPACE)
    mp.setenv("SURREAL_DATABASE", database)
    mp.setenv("BABEL_MULTIUSER", "1")
    mp.setenv("BABEL_USER_JWT_KEY", key)
    mp.setenv("OPEN_NOTEBOOK_PASSWORD", "")
    mp.setenv("OPEN_NOTEBOOK_ENCRYPTION_KEY", secrets.token_hex(16))
    mp.setattr(config, "DATA_FOLDER", str(data_dir))
    try:
        main = _reload_api()
        async with main.app.router.lifespan_context(main.app):
            pass
        yield MultiUserEnv(
            app=main.app,
            key=key,
            namespace=NAMESPACE,
            database=database,
            data_dir=data_dir,
        )
    finally:
        try:
            db = AsyncSurreal(SURREAL_URL)
            await db.signin({"username": SURREAL_USER, "password": SURREAL_PASS})
            await db.use(NAMESPACE, database)
            await db.query(f"REMOVE DATABASE IF EXISTS {database};")
            await db.close()
        except Exception:
            pass
        mp.undo()
        _reload_api()
