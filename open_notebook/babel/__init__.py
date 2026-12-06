"""Babel's multi-user mode for Open Notebook.

One shared instance serves every Babel user, with each person's data
isolated by SurrealDB table permissions. Off unless BABEL_MULTIUSER is set;
see docs/7-DEVELOPMENT/babel-multi-user.md and ADR-BABEL-001.
"""

from open_notebook.babel.config import (
    BabelConfigError,
    is_multiuser_enabled,
    validate_settings,
)

_installed = False


def install() -> None:
    """Validate the configuration and install the library hooks.

    Called at import time by the API (api/main.py) and the worker
    (commands/__init__.py), before anything submits or reads jobs. A no-op
    when multi-user mode is off.
    """
    global _installed
    if _installed or not is_multiuser_enabled():
        return
    validate_settings()
    from open_notebook.babel.ai_attribution import install_ai_attribution
    from open_notebook.babel.commands import install_command_hooks

    install_command_hooks()
    install_ai_attribution()
    _installed = True


__all__ = ["BabelConfigError", "install", "is_multiuser_enabled"]
