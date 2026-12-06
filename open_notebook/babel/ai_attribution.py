"""Tell Babel's AI relay which person an AI call is for.

In multi-user mode every AI request made through Esperanto (chat, including
the LangChain clients Esperanto builds; embeddings; text-to-speech;
speech-to-text; from the API and from the worker, podcast-creator and
content-core included) carries `X-Babel-Notebook-User: <owner>` when it runs
in a user scope. Babel's relay uses it to attribute usage, apply per-person
limits and refuse deactivated people, so a deactivated person's queued jobs
stop calling the AI. System work sends no header.

The header is added by an httpx request hook on the clients Esperanto
creates (HttpConnectionMixin), read from the scope at the moment each
request is sent, so a client shared across calls always sends the current
person. With BABEL_AI_RELAY_URL set (comma-separated base URLs), only
requests to those URLs get it; unset, every Esperanto request does.
"""

import os
from typing import List, Optional, Tuple

import httpx

from open_notebook.babel.config import is_multiuser_enabled
from open_notebook.babel.context import current_owner

HEADER = "X-Babel-Notebook-User"
_PATCH_MARKER = "_babel_ai_attribution_patched"
_DEFAULT_PORTS = {"http": 80, "https": 443}


def _relay_prefixes() -> List[Tuple[str, str, int, str]]:
    raw = os.environ.get("BABEL_AI_RELAY_URL", "")
    prefixes = []
    for item in raw.split(","):
        item = item.strip()
        if not item:
            continue
        url = httpx.URL(item)
        port = url.port or _DEFAULT_PORTS.get(url.scheme, 0)
        prefixes.append((url.scheme, url.host.lower(), port, url.path.rstrip("/")))
    return prefixes


def _is_relay(url: httpx.URL) -> bool:
    prefixes = _relay_prefixes()
    if not prefixes:
        return True
    port = url.port or _DEFAULT_PORTS.get(url.scheme, 0)
    for scheme, host, prefix_port, path in prefixes:
        if (
            url.scheme == scheme
            and url.host.lower() == host
            and port == prefix_port
            and (url.path == path or url.path.startswith(path + "/") or not path)
        ):
            return True
    return False


def attribution_for(url: httpx.URL) -> Optional[str]:
    """The owner to announce for a request to `url`, or None."""
    if not is_multiuser_enabled():
        return None
    owner = current_owner()
    if owner is None or not _is_relay(url):
        return None
    return owner


def _apply(request: httpx.Request) -> None:
    if not is_multiuser_enabled():
        return
    owner = attribution_for(request.url)
    if owner:
        request.headers[HEADER] = owner
    else:
        # System work (or a non-relay URL) never carries a stale value.
        request.headers.pop(HEADER, None)


def _sync_hook(request: httpx.Request) -> None:
    _apply(request)


async def _async_hook(request: httpx.Request) -> None:
    _apply(request)


def attach(client: httpx.Client | httpx.AsyncClient) -> None:
    """Add the attribution hook to an httpx client (idempotent)."""
    hook = _async_hook if isinstance(client, httpx.AsyncClient) else _sync_hook
    hooks = dict(client.event_hooks)
    request_hooks = list(hooks.get("request", []))
    if hook not in request_hooks:
        request_hooks.append(hook)
    hooks["request"] = request_hooks
    client.event_hooks = hooks  # type: ignore[assignment]


def install_ai_attribution() -> None:
    """Hook every httpx client Esperanto creates (idempotent)."""
    from esperanto.utils.connect import HttpConnectionMixin

    if getattr(HttpConnectionMixin, _PATCH_MARKER, False):
        return
    original_create = HttpConnectionMixin._create_http_clients
    original_langchain = HttpConnectionMixin._create_langchain_http_clients

    def _create_http_clients(self) -> None:
        original_create(self)
        for name in ("client", "async_client"):
            client = getattr(self, name, None)
            if isinstance(client, (httpx.Client, httpx.AsyncClient)):
                attach(client)

    def _create_langchain_http_clients(self):
        clients = original_langchain(self)
        for client in clients:
            if isinstance(client, (httpx.Client, httpx.AsyncClient)):
                attach(client)
        return clients

    HttpConnectionMixin._create_http_clients = _create_http_clients  # type: ignore[method-assign]
    HttpConnectionMixin._create_langchain_http_clients = _create_langchain_http_clients  # type: ignore[method-assign]
    setattr(HttpConnectionMixin, _PATCH_MARKER, True)
