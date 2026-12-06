"""Per-user file locations in multi-user mode.

Uploads and podcast audio of a Babel user live under
``<DATA_FOLDER>/users/<owner>/uploads`` and ``.../podcasts``. Each helper
takes upstream's folder as its default and returns it unchanged unless the
current work runs in a user scope, so single-user installs (and the system
scope) keep upstream's layout.
"""

import os
from pathlib import Path
from typing import Union

from open_notebook.babel.config import is_multiuser_enabled, is_valid_owner
from open_notebook.babel.context import current_owner


def user_data_dir(owner: str) -> Path:
    """``<DATA_FOLDER>/users/<owner>`` (not created)."""
    from open_notebook import config

    if not is_valid_owner(owner):
        raise ValueError("Invalid Babel user id")
    return Path(config.DATA_FOLDER) / "users" / owner


def _scoped(default: str, subfolder: str) -> str:
    if not is_multiuser_enabled():
        return default
    owner = current_owner()
    if owner is None:
        return default
    folder = user_data_dir(owner) / subfolder
    folder.mkdir(parents=True, exist_ok=True)
    return str(folder)


def uploads_folder(default: str) -> str:
    """Where the current user's uploads go (upstream's folder otherwise)."""
    return _scoped(default, "uploads")


def podcasts_folder(default: str) -> str:
    """Where the current user's podcast audio goes (upstream's otherwise)."""
    return _scoped(default, "podcasts")


def is_within(path: Union[str, Path], root: Union[str, Path]) -> bool:
    """Whether `path` resolves (symlinks included) strictly inside `root`."""
    real_root = os.path.realpath(root)
    real_path = os.path.realpath(path)
    return real_path.startswith(real_root + os.sep)


def may_remove_upload(path: Union[str, Path]) -> bool:
    """Whether the current work may delete this uploaded file.

    In a user scope only files inside that user's uploads folder; otherwise
    (single-user, system scope) upstream's behavior.
    """
    if not is_multiuser_enabled():
        return True
    owner = current_owner()
    if owner is None:
        return True
    return is_within(path, user_data_dir(owner) / "uploads")
