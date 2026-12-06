"""Unit tests for Babel's multi-user mode that need no database.

The isolation tests against a real SurrealDB live in tests/babel_multiuser/.
"""

import asyncio
import base64
import contextvars
import json
import secrets
import threading
import time

import pytest

from open_notebook.babel import config as babel_config
from open_notebook.babel import jwt as babel_jwt

NS, DB = "open_notebook", "open_notebook"
OWNER = "3f2b8c1e-7d4a-4e5b-9c6d-0a1b2c3d4e5f"
KEY = "ab" * 64


def make(claims=None, key=KEY, **overrides):
    now = int(time.time())
    base = {
        "ns": NS,
        "db": DB,
        "ac": "babel_user",
        "sub": OWNER,
        "iat": now,
        "exp": now + 300,
    }
    base.update(claims or {})
    base.update(overrides)
    return babel_jwt.encode({k: v for k, v in base.items() if v is not None}, key)


def verify(token, key=KEY):
    return babel_jwt.verify(token, key, namespace=NS, database=DB)


def b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


@pytest.fixture
def multiuser(monkeypatch):
    monkeypatch.setenv("BABEL_MULTIUSER", "1")
    monkeypatch.setenv("BABEL_USER_JWT_KEY", KEY)
    monkeypatch.setenv("SURREAL_NAMESPACE", NS)
    monkeypatch.setenv("SURREAL_DATABASE", DB)
    monkeypatch.setenv("OPEN_NOTEBOOK_PASSWORD", "")


# ------------------------------------------------------------------ config


@pytest.mark.parametrize(
    "value,enabled",
    [
        ("1", True),
        ("true", True),
        ("ON", True),
        ("", False),
        ("0", False),
        ("no", False),
    ],
)
def test_multiuser_flag(monkeypatch, value, enabled):
    monkeypatch.setenv("BABEL_MULTIUSER", value)
    assert babel_config.is_multiuser_enabled() is enabled


@pytest.mark.parametrize(
    "key",
    [
        "",
        "abc",
        "zz" * 40,
        "ab" * 31,
        "ab" * 600,
        "ab" * 40 + "'; REMOVE DATABASE x; '",
    ],
)
def test_bad_keys_are_rejected(monkeypatch, key):
    monkeypatch.setenv("BABEL_USER_JWT_KEY", key)
    monkeypatch.delenv("BABEL_USER_JWT_KEY_FILE", raising=False)
    with pytest.raises(babel_config.BabelConfigError):
        babel_config.get_jwt_key()


def test_key_from_file(monkeypatch, tmp_path):
    path = tmp_path / "key"
    path.write_text("cd" * 40 + "\n")
    monkeypatch.delenv("BABEL_USER_JWT_KEY", raising=False)
    monkeypatch.setenv("BABEL_USER_JWT_KEY_FILE", str(path))
    assert babel_config.get_jwt_key() == "cd" * 40


def test_password_and_multiuser_are_exclusive(monkeypatch, multiuser):
    babel_config.validate_settings()
    monkeypatch.setenv("OPEN_NOTEBOOK_PASSWORD", "secret")
    with pytest.raises(babel_config.BabelConfigError):
        babel_config.validate_settings()


def test_validation_is_a_noop_when_off(monkeypatch):
    monkeypatch.delenv("BABEL_MULTIUSER", raising=False)
    monkeypatch.delenv("BABEL_USER_JWT_KEY", raising=False)
    babel_config.validate_settings()


@pytest.mark.parametrize(
    "owner,valid",
    [
        (OWNER, True),
        (OWNER.upper(), False),
        ("system", False),
        ("../etc", False),
        ("", False),
        (None, False),
        (OWNER + "x", False),
    ],
)
def test_owner_format(owner, valid):
    assert babel_config.is_valid_owner(owner) is valid


# ------------------------------------------------------------------ jwt


def test_valid_token_round_trip():
    claims = verify(make())
    assert claims["sub"] == OWNER


def test_system_token():
    claims = verify(make(sub="system", babel_role="system"))
    assert claims["babel_role"] == "system"


@pytest.mark.parametrize(
    "token_factory,message",
    [
        (lambda: make(key="cd" * 64), "signature"),
        (lambda: make(exp=int(time.time()) - 1, iat=int(time.time()) - 60), "expired"),
        (lambda: make(iat=int(time.time()), exp=int(time.time()) + 601), "lifetime"),
        (
            lambda: make(iat=int(time.time()) + 120, exp=int(time.time()) + 300),
            "not valid yet",
        ),
        (lambda: make(nbf=int(time.time()) + 120), "not valid yet"),
        (lambda: make(exp=None), "exp"),
        (lambda: make(iat=None), "iat"),
        (lambda: make(iat="now"), "iat"),
        (lambda: make(ns="other"), "another database"),
        (lambda: make(db="other"), "another database"),
        (lambda: make(ac="root"), "access method"),
        (lambda: make(sub="not-a-uuid"), "subject"),
        (lambda: make(sub=OWNER.upper()), "subject"),
        (lambda: make(sub=None), "subject"),
        (lambda: make(sub=OWNER, babel_role="system"), "system"),
        (lambda: make(babel_role="admin"), "role"),
        (lambda: make(id="babel_user:x"), "unsupported claims"),
        (lambda: make(rl=["Owner"]), "unsupported claims"),
        (lambda: make(NS=NS), "unsupported claims"),
    ],
)
def test_invalid_tokens(token_factory, message):
    with pytest.raises(babel_jwt.BabelTokenError, match=message):
        verify(token_factory())


def _forge(header: dict, payload: dict, signature: bytes = b"") -> str:
    return ".".join(
        [
            b64(json.dumps(header).encode()),
            b64(json.dumps(payload).encode()),
            b64(signature),
        ]
    )


def test_algorithm_confusion_is_refused():
    payload = json.loads(base64.urlsafe_b64decode(make().split(".")[1] + "=="))
    for alg in ["none", "HS256", "RS512", None]:
        with pytest.raises(babel_jwt.BabelTokenError):
            verify(_forge({"alg": alg, "typ": "JWT"}, payload, b"x"))
    # alg=none with an empty signature
    with pytest.raises(babel_jwt.BabelTokenError):
        verify(_forge({"alg": "none"}, payload))


def test_tampered_payload_is_refused():
    header, _, signature = make().split(".")
    now = int(time.time())
    other = {
        "ns": NS,
        "db": DB,
        "ac": "babel_user",
        "sub": "11111111-1111-4111-8111-111111111111",
        "iat": now,
        "exp": now + 300,
    }
    with pytest.raises(babel_jwt.BabelTokenError, match="signature"):
        verify(f"{header}.{b64(json.dumps(other).encode())}.{signature}")


@pytest.mark.parametrize(
    "token", ["", "a.b", "a.b.c.d", "é.é.é", "x" * 5000, "a=.b.c", "a+b.c.d"]
)
def test_malformed_tokens(token):
    with pytest.raises(babel_jwt.BabelTokenError):
        verify(token)


def test_signature_with_junk_characters_is_refused():
    header, payload, signature = make().split(".")
    with pytest.raises(babel_jwt.BabelTokenError):
        verify(f"{header}.{payload}.{signature[:10]}!{signature[10:]}")


def test_minted_token_verifies():
    token = babel_jwt.mint_user_token(
        OWNER, KEY, namespace=NS, database=DB, lifetime=300
    )
    assert verify(token)["sub"] == OWNER
    with pytest.raises(ValueError):
        babel_jwt.mint_user_token("bad", KEY, namespace=NS, database=DB, lifetime=300)
    with pytest.raises(ValueError):
        babel_jwt.mint_user_token(OWNER, KEY, namespace=NS, database=DB, lifetime=3600)


# ------------------------------------------------------------------ context


def test_no_scope_fails_closed_in_multiuser(multiuser):
    from open_notebook.babel.context import BabelContextError, current_db_token

    with pytest.raises(BabelContextError):
        current_db_token()


def test_off_means_upstream_system_signin(monkeypatch):
    from open_notebook.babel.context import current_db_token

    monkeypatch.delenv("BABEL_MULTIUSER", raising=False)
    assert current_db_token() is None


def test_scopes_pick_the_connection(multiuser):
    from open_notebook.babel.context import current_db_token, system_scope, user_scope

    with system_scope():
        assert current_db_token() is None
    raw = make()
    with user_scope(OWNER, token=raw, token_exp=int(time.time()) + 300):
        assert current_db_token() == raw
    # About to expire: a fresh token for the same user is minted
    expiring = make(exp=int(time.time()) + 5)
    with user_scope(OWNER, token=expiring, token_exp=int(time.time()) + 5):
        fresh = current_db_token()
        assert fresh != expiring and verify(fresh)["sub"] == OWNER
    with user_scope(OWNER):
        assert verify(current_db_token())["sub"] == OWNER


def test_invalid_owner_scope_is_refused(multiuser):
    from open_notebook.babel.context import BabelContextError, user_scope

    with pytest.raises(BabelContextError):
        with user_scope("../../etc"):
            pass


def test_scope_does_not_leak_between_tasks(multiuser):
    from open_notebook.babel.context import current_owner, user_scope

    other = "11111111-1111-4111-8111-111111111111"
    seen = {}

    async def job(owner):
        with user_scope(owner):
            await asyncio.sleep(0.01)
            seen[owner] = current_owner()

    async def main():
        await asyncio.gather(job(OWNER), job(other))
        assert current_owner() is None

    asyncio.run(main())
    assert seen == {OWNER: OWNER, other: other}


def test_threads_need_copy_context(multiuser):
    from open_notebook.babel.context import current_owner, user_scope

    results: dict = {}
    with user_scope(OWNER):
        t1 = threading.Thread(
            target=lambda: results.__setitem__("plain", current_owner())
        )
        ctx = contextvars.copy_context()
        t2 = threading.Thread(
            target=lambda: results.__setitem__("copied", ctx.run(current_owner))
        )
        for thread in (t1, t2):
            thread.start()
        for thread in (t1, t2):
            thread.join()
    assert results == {"plain": None, "copied": OWNER}


# ------------------------------------------------------------------ paths


def test_upload_folders(multiuser, monkeypatch, tmp_path):
    from open_notebook import config
    from open_notebook.babel.context import system_scope, user_scope
    from open_notebook.babel.paths import (
        may_remove_upload,
        podcasts_folder,
        uploads_folder,
    )

    monkeypatch.setattr(config, "DATA_FOLDER", str(tmp_path))
    with system_scope():
        assert uploads_folder("/default/uploads") == "/default/uploads"
        assert may_remove_upload("/anywhere/file")
    with user_scope(OWNER):
        mine = uploads_folder("/default/uploads")
        assert mine == str(tmp_path / "users" / OWNER / "uploads")
        assert podcasts_folder("/d") == str(tmp_path / "users" / OWNER / "podcasts")
        assert may_remove_upload(tmp_path / "users" / OWNER / "uploads" / "f.pdf")
        assert not may_remove_upload(tmp_path / "users" / "other" / "uploads" / "f.pdf")
        assert not may_remove_upload(tmp_path / "users" / OWNER / "uploads")
        assert not may_remove_upload(
            tmp_path / "users" / OWNER / "uploads" / ".." / ".." / "x"
        )


def test_upload_folders_off(monkeypatch):
    from open_notebook.babel.paths import uploads_folder

    monkeypatch.delenv("BABEL_MULTIUSER", raising=False)
    assert uploads_folder("./data/uploads") == "./data/uploads"


# ------------------------------------------------------------------ jobs


def test_job_context_stamping(multiuser):
    from open_notebook.babel.commands import job_owner, stamp_job_context
    from open_notebook.babel.context import BabelContextError, system_scope, user_scope

    with user_scope(OWNER):
        assert stamp_job_context({"babel_owner": "intruder", "x": 1}) == {
            "babel_owner": OWNER,
            "x": 1,
        }
    with system_scope():
        assert stamp_job_context({"babel_owner": OWNER}) == {}
    with pytest.raises(BabelContextError):
        stamp_job_context(None)
    assert job_owner({"babel_owner": OWNER}) == OWNER
    assert job_owner({}) is None and job_owner(None) is None
    with pytest.raises(ValueError):
        job_owner({"babel_owner": "system"})


def test_command_hooks_are_inert_when_off(monkeypatch):
    """Installed hooks must not change upstream behavior with the mode off."""
    from surreal_commands.core.service import CommandRequest, CommandService

    from open_notebook.babel import commands as babel_commands

    monkeypatch.setenv("BABEL_MULTIUSER", "1")
    babel_commands.install_command_hooks()
    seen = {}

    def fake_submit(self, request):
        seen["context"] = request.context
        return "command:x"

    monkeypatch.setitem(babel_commands._originals, "submit_command_sync", fake_submit)
    service = CommandService.__new__(CommandService)
    request = CommandRequest(app="a", command="c", args={}, context=None)

    monkeypatch.delenv("BABEL_MULTIUSER")
    assert CommandService.submit_command_sync(service, request) == "command:x"
    assert seen["context"] is None

    from open_notebook.babel.context import user_scope

    monkeypatch.setenv("BABEL_MULTIUSER", "1")
    monkeypatch.setenv("BABEL_USER_JWT_KEY", KEY)
    with user_scope(OWNER):
        CommandService.submit_command_sync(service, request)
    assert seen["context"] == {"babel_owner": OWNER}


# ------------------------------------------------------------------ schema


def test_overwrite_statement_keeps_the_table_shape():
    from open_notebook.babel.schema import overwrite_table_statement

    stmt = overwrite_table_statement(
        "refers_to",
        "DEFINE TABLE refers_to TYPE RELATION IN chat_session OUT notebook | source SCHEMALESS PERMISSIONS NONE",
        "PERMISSIONS FULL",
    )
    assert stmt == (
        "DEFINE TABLE OVERWRITE refers_to TYPE RELATION IN chat_session OUT notebook | source SCHEMALESS PERMISSIONS FULL;"
    )
    with pytest.raises(RuntimeError):
        overwrite_table_statement(
            "x",
            "DEFINE TABLE y TYPE ANY SCHEMALESS PERMISSIONS NONE",
            "PERMISSIONS FULL",
        )
    with pytest.raises(RuntimeError):
        overwrite_table_statement(
            "x",
            "DEFINE TABLE x TYPE ANY SCHEMALESS COMMENT 'c' PERMISSIONS NONE",
            "PERMISSIONS FULL",
        )


def test_schema_requires_upstream_tables():
    from open_notebook.babel.schema import REQUIRED_TABLES, build_schema_statements

    with pytest.raises(RuntimeError, match="missing tables"):
        build_schema_statements({})
    tables = {
        t: f"DEFINE TABLE {t} TYPE NORMAL SCHEMAFULL PERMISSIONS NONE"
        for t in REQUIRED_TABLES
    }
    statements = build_schema_statements(tables)
    joined = "\n".join(statements)
    for table in REQUIRED_TABLES:
        assert f"DEFINE TABLE OVERWRITE {table} " in joined
    assert (
        "DEFINE TABLE command TYPE ANY SCHEMALESS PERMISSIONS FOR select WHERE context.babel_owner = $token.sub"
        in joined
    )
    assert "ALTER TABLE" not in joined


def test_access_statement_is_a_record_access_method():
    from open_notebook.babel.schema import build_access_statement

    key = secrets.token_hex(64)
    stmt = build_access_statement(key)
    assert "TYPE RECORD WITH JWT ALGORITHM HS512" in stmt
    assert "TYPE JWT" not in stmt
    assert f"KEY '{key}'" in stmt
    assert (
        "$token.babel_role != NONE" in stmt and "string::is::uuid($token.sub)" in stmt
    )


# ------------------------------------------------------------------ AI relay attribution

RELAY = "http://relay.test:8080/v1"


def _fake_response(request):
    import httpx

    body: dict
    path = request.url.path
    if path.endswith("/embeddings"):
        body = {
            "object": "list",
            "model": "m",
            "data": [{"object": "embedding", "index": 0, "embedding": [0.1, 0.2]}],
            "usage": {"prompt_tokens": 1, "total_tokens": 1},
        }
        return httpx.Response(200, json=body, request=request)
    if path.endswith("/chat/completions"):
        body = {
            "id": "c",
            "object": "chat.completion",
            "created": 0,
            "model": "m",
            "choices": [
                {
                    "index": 0,
                    "message": {"role": "assistant", "content": "ok"},
                    "finish_reason": "stop",
                }
            ],
            "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
        }
        return httpx.Response(200, json=body, request=request)
    if path.endswith("/audio/speech"):
        return httpx.Response(
            200, content=b"ID3", headers={"content-type": "audio/mpeg"}, request=request
        )
    return httpx.Response(404, request=request)


@pytest.fixture
def relay_capture(monkeypatch):
    """Capture every request Esperanto (and its LangChain clients) sends."""
    import httpx

    from open_notebook.babel.ai_attribution import install_ai_attribution

    install_ai_attribution()
    sent = []

    def sync_send(self, request, *args, **kwargs):
        sent.append(request)
        return _fake_response(request)

    async def async_send(self, request, *args, **kwargs):
        sent.append(request)
        return _fake_response(request)

    monkeypatch.setattr(httpx.Client, "_send_single_request", sync_send)
    monkeypatch.setattr(httpx.AsyncClient, "_send_single_request", async_send)
    return sent


def _calls(owner_scope):
    """Embedding, LangChain chat (async and sync) and TTS through Esperanto."""
    from esperanto import AIFactory

    config = {"base_url": RELAY, "api_key": "k"}

    async def run():
        with owner_scope():
            embedder = AIFactory.create_embedding("openai-compatible", "e", config)
            await embedder.aembed(["hello"])
            chat = AIFactory.create_language(
                "openai-compatible", "m", config
            ).to_langchain()
            await chat.ainvoke("hi")
            await asyncio.to_thread(chat.invoke, "hi")
            tts = AIFactory.create_text_to_speech("openai-compatible", "t", config)
            await tts.agenerate_speech("hi", voice="alloy")

    asyncio.run(run())


def test_relay_requests_carry_the_user(multiuser, relay_capture):
    from open_notebook.babel.ai_attribution import HEADER
    from open_notebook.babel.context import user_scope

    _calls(lambda: user_scope(OWNER))
    paths = {r.url.path for r in relay_capture}
    assert {"/v1/embeddings", "/v1/chat/completions", "/v1/audio/speech"} <= paths
    assert all(r.headers.get(HEADER) == OWNER for r in relay_capture), [
        (r.url.path, r.headers.get(HEADER)) for r in relay_capture
    ]


def test_system_work_sends_no_user(multiuser, relay_capture):
    from open_notebook.babel.ai_attribution import HEADER
    from open_notebook.babel.context import system_scope

    _calls(system_scope)
    assert relay_capture and all(HEADER not in r.headers for r in relay_capture)


def test_only_the_configured_relay_gets_the_user(multiuser, relay_capture, monkeypatch):
    from open_notebook.babel.ai_attribution import HEADER
    from open_notebook.babel.context import user_scope

    monkeypatch.setenv("BABEL_AI_RELAY_URL", "https://other.example/v1")
    _calls(lambda: user_scope(OWNER))
    assert relay_capture and all(HEADER not in r.headers for r in relay_capture)
    relay_capture.clear()
    monkeypatch.setenv(
        "BABEL_AI_RELAY_URL", "https://other.example/v1, http://relay.test:8080/v1"
    )
    _calls(lambda: user_scope(OWNER))
    assert all(r.headers.get(HEADER) == OWNER for r in relay_capture)


def test_attribution_is_inert_when_off(monkeypatch, relay_capture):
    import contextlib

    from open_notebook.babel.ai_attribution import HEADER

    monkeypatch.delenv("BABEL_MULTIUSER", raising=False)
    _calls(contextlib.nullcontext)
    assert relay_capture and all(HEADER not in r.headers for r in relay_capture)


# ------------------------------------------------------------------ owner in listings


def test_owner_is_only_serialized_when_a_list_route_sets_it():
    from api.models import TransformationResponse

    base = dict(
        id="transformation:x",
        name="n",
        title="t",
        description="d",
        prompt="p",
        apply_default=False,
        created="c",
        updated="u",
    )
    upstream = TransformationResponse(**base)
    assert (
        "owner" not in upstream.model_dump()
        and "owner" not in upstream.model_dump_json()
    )
    shared = TransformationResponse(**base)
    shared.owner = None
    assert shared.model_dump()["owner"] is None
    own = TransformationResponse(**base)
    own.owner = OWNER
    assert json.loads(own.model_dump_json())["owner"] == OWNER


def test_with_owners_is_a_noop_when_off(monkeypatch):
    from api.babel_owner import with_owners
    from api.models import TransformationResponse

    monkeypatch.delenv("BABEL_MULTIUSER", raising=False)
    item = TransformationResponse(
        id="transformation:x",
        name="n",
        title="t",
        description="d",
        prompt="p",
        apply_default=False,
        created="c",
        updated="u",
    )
    result = asyncio.run(with_owners("transformation", [item]))
    assert "owner" not in result[0].model_dump()


# ------------------------------------------------------------------ import: file paths


@pytest.mark.parametrize(
    "rel",
    [
        None,
        "",
        "a\x00b",
        "/etc/passwd",
        "C:/x",
        "..",
        "a/../b",
        "./a",
        "a//b",
        "a/",
        "..\\..\\x",
    ],
)
def test_unsafe_relative_paths_are_refused(rel):
    from open_notebook.babel.migrate_user import UnsafePathError, _safe_parts

    with pytest.raises(UnsafePathError):
        _safe_parts(rel)


def test_safe_relative_paths():
    from open_notebook.babel.migrate_user import _safe_parts

    assert _safe_parts("episodes/e1/audio/a.mp3") == [
        "episodes",
        "e1",
        "audio",
        "a.mp3",
    ]
    assert _safe_parts("report (1).pdf") == ["report (1).pdf"]


def test_files_are_only_taken_from_inside_the_data_folder(tmp_path):
    from open_notebook.babel.migrate_user import UnsafePathError, _contained_file

    root = tmp_path / "data"
    (root / "uploads").mkdir(parents=True)
    (root / "uploads" / "ok.pdf").write_bytes(b"ok")
    outside = tmp_path / "secret"
    outside.write_text("secret")
    (root / "uploads" / "link.pdf").symlink_to(outside)
    (root / "linkdir").symlink_to(tmp_path, target_is_directory=True)
    (root / "uploads" / "folder").mkdir()

    assert (
        _contained_file(root, ["uploads", "ok.pdf"])
        == root.resolve() / "uploads" / "ok.pdf"
    )
    assert _contained_file(root, ["uploads", "missing.pdf"]) is None
    for parts in (
        ["uploads", "link.pdf"],
        ["linkdir", "secret"],
        ["uploads", "folder"],
    ):
        with pytest.raises(UnsafePathError):
            _contained_file(root, parts)


def test_copies_never_follow_links_nor_overwrite(tmp_path):
    from open_notebook.babel.migrate_user import _copy_nofollow

    src = tmp_path / "src.pdf"
    src.write_bytes(b"data")
    link = tmp_path / "link.pdf"
    link.symlink_to(src)
    with pytest.raises(OSError):
        _copy_nofollow(link, tmp_path / "out1.pdf", move=False)
    _copy_nofollow(src, tmp_path / "out2.pdf", move=False)
    assert (tmp_path / "out2.pdf").read_bytes() == b"data"
    with pytest.raises(FileExistsError):
        _copy_nofollow(src, tmp_path / "out2.pdf", move=False)
    (tmp_path / "dangling").symlink_to(tmp_path / "elsewhere")
    with pytest.raises(OSError):
        _copy_nofollow(src, tmp_path / "dangling", move=False)
    assert not (tmp_path / "elsewhere").exists()


def test_unclassified_tables_are_reported():
    from open_notebook.babel.schema import ALL_COVERED_TABLES, uncovered_tables

    assert uncovered_tables(ALL_COVERED_TABLES) == []
    assert uncovered_tables([*ALL_COVERED_TABLES, "future_table"]) == ["future_table"]
