"""Background jobs in multi-user mode.

surreal-commands keeps its queue in the `command` table, on its own system
connection; that table stays system-level (users may only read their own
jobs, see schema.py). Three hooks on the library carry the user across the
queue:

- **submission**: every job submitted in a user scope gets the owner in its
  `context` (`babel_owner`). The context is written by the system connection
  and is never taken from user input.
- **execution** (worker): a job whose context names an owner runs in that
  user's scope, so every query it makes authenticates with a short token
  minted for that user and is bound by the same permissions as the API.
  A job without one runs in the system scope.
- **status reads**: `get_command_status()` reads through the system
  connection; in a user scope it first checks, through the user's own
  connection, that the job is theirs.

The hooks patch the library classes and functions once (`install()`), so
every call path is covered however upstream code imported them.
"""

from typing import Any, Dict, Optional, Union

from loguru import logger

from open_notebook.babel.config import (
    JOB_OWNER_KEY,
    is_multiuser_enabled,
    is_valid_owner,
)
from open_notebook.babel.context import (
    BabelContextError,
    require_scope,
    system_scope,
    user_scope,
)

_PATCH_MARKER = "_babel_multiuser_patched"

# surreal-commands' own implementations, kept by install_command_hooks()
_originals: Dict[str, Any] = {}


def stamp_job_context(context: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """Return a job context carrying the current scope's owner.

    Any caller-provided `babel_owner` is replaced: only the scope decides.
    Submitting with no scope fails, like any other database work.
    """
    scope = require_scope()
    stamped = dict(context or {})
    stamped.pop(JOB_OWNER_KEY, None)
    if scope.is_user:
        stamped[JOB_OWNER_KEY] = scope.owner
    return stamped


def job_owner(context: Optional[Dict[str, Any]]) -> Optional[str]:
    """The owner recorded in a job context, or None for a system job.

    Raises ValueError when the context names an owner that is not a Babel
    user id (never run such a job as the system).
    """
    if not context or JOB_OWNER_KEY not in context:
        return None
    owner = context.get(JOB_OWNER_KEY)
    if not is_valid_owner(owner):
        raise ValueError("Job context carries an invalid Babel owner")
    return owner


async def assert_job_visible(command_id: Union[str, Any]) -> None:
    """In a user scope, raise NotFoundError unless the job is the caller's."""
    from open_notebook.database.repository import ensure_record_id, repo_query
    from open_notebook.exceptions import NotFoundError

    scope = require_scope()
    if not scope.is_user:
        return
    try:
        record_id = ensure_record_id(command_id)
    except Exception as e:
        raise NotFoundError("Command not found") from e
    if record_id.table_name != "command":
        raise NotFoundError("Command not found")
    rows = await repo_query("SELECT VALUE id FROM $id", {"id": record_id})
    if not rows:
        raise NotFoundError("Command not found")


def install_command_hooks() -> None:
    """Patch surreal-commands (idempotent)."""
    import surreal_commands
    from surreal_commands.core import client as sc_client
    from surreal_commands.core import service as sc_service

    service_cls = sc_service.CommandService
    if getattr(service_cls, _PATCH_MARKER, False):
        return

    # The hooks look the originals up at call time (tests replace them).
    _originals.update(
        submit_command_sync=service_cls.submit_command_sync,
        submit_command=service_cls.submit_command,
        execute_command=service_cls.execute_command,
        get_command_status=sc_client.get_command_status,
    )

    # Each hook re-checks the mode at call time, so a process that installed
    # them keeps upstream behavior if the mode is switched off (tests).
    def submit_command_sync(self, request):
        if is_multiuser_enabled():
            request = request.model_copy(
                update={"context": stamp_job_context(request.context)}
            )
        return _originals["submit_command_sync"](self, request)

    async def submit_command(self, request):
        if is_multiuser_enabled():
            request = request.model_copy(
                update={"context": stamp_job_context(request.context)}
            )
        return await _originals["submit_command"](self, request)

    async def execute_command(
        self, command_id, command_name, input_data, user_context=None
    ):
        if not is_multiuser_enabled():
            return await _originals["execute_command"](
                self, command_id, command_name, input_data, user_context
            )
        try:
            owner = job_owner(user_context)
        except ValueError as e:
            logger.error(f"Refusing job {command_id}: {e}")
            await self.update_command_result(command_id, "failed", {}, str(e))
            return None
        scope = user_scope(owner) if owner else system_scope()
        with scope:
            return await _originals["execute_command"](
                self, command_id, command_name, input_data, user_context
            )

    async def get_command_status(command_id):
        if is_multiuser_enabled():
            await assert_job_visible(command_id)
        return await _originals["get_command_status"](command_id)

    service_cls.submit_command_sync = submit_command_sync  # type: ignore[method-assign]
    service_cls.submit_command = submit_command  # type: ignore[method-assign]
    service_cls.execute_command = execute_command  # type: ignore[method-assign]
    sc_client.get_command_status = get_command_status  # type: ignore[assignment]
    surreal_commands.get_command_status = get_command_status  # type: ignore[attr-defined]
    setattr(service_cls, _PATCH_MARKER, True)


def patched_get_command_status():
    """The installed status reader (for the startup self-check)."""
    import surreal_commands

    return surreal_commands.get_command_status


__all__ = [
    "BabelContextError",
    "assert_job_visible",
    "install_command_hooks",
    "job_owner",
    "patched_get_command_status",
    "stamp_job_context",
]
