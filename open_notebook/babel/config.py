"""Configuration of Babel's multi-user mode.

Everything in ``open_notebook/babel`` is inert unless ``BABEL_MULTIUSER`` is
set to a true value; with it unset Open Notebook behaves exactly like
upstream. This module must not import other Open Notebook modules: the
repository layer imports it.
"""

import os
import re
from pathlib import Path
from typing import Optional

# Name of the SurrealDB access method user tokens are issued for (the JWT `ac`
# claim). Babel's router mints tokens with this value.
ACCESS_NAME = "babel_user"

# A user token may live at most this long (exp - iat), in seconds.
MAX_TOKEN_LIFETIME_SECONDS = 600

# Tolerated clock difference between Babel's router and this process.
CLOCK_SKEW_SECONDS = 30

# Lifetime of the tokens this process mints itself (worker jobs, and API
# requests whose own token is about to expire).
MINTED_TOKEN_LIFETIME_SECONDS = 300

# A token closer than this to its expiry is not reused for a new connection.
TOKEN_REFRESH_MARGIN_SECONDS = 30

# `babel_role` claim value that selects the system connection.
SYSTEM_ROLE = "system"
SYSTEM_SUBJECT = "system"

# Key used in a surreal-commands job's `context` to carry the owner.
JOB_OWNER_KEY = "babel_owner"

_TRUE_VALUES = {"1", "true", "yes", "on"}

# The key is interpolated into a DEFINE ACCESS statement (SurrealQL accepts no
# parameter there), so only hex digits are accepted.
_KEY_RE = re.compile(r"^[0-9a-fA-F]{64,1024}$")

# Babel user ids are UUIDs in canonical lowercase form. The id becomes a
# record value and a directory name, so nothing else is accepted.
_OWNER_RE = re.compile(
    r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$"
)


class BabelConfigError(RuntimeError):
    """Multi-user mode is enabled but misconfigured."""


def is_multiuser_enabled() -> bool:
    """Whether Babel's multi-user mode is on (BABEL_MULTIUSER)."""
    return os.environ.get("BABEL_MULTIUSER", "").strip().lower() in _TRUE_VALUES


def _read_secret(var_name: str) -> Optional[str]:
    """Read VAR_FILE (Docker secret) first, then VAR."""
    file_path = os.environ.get(f"{var_name}_FILE")
    if file_path:
        path = Path(file_path)
        if path.is_file():
            value = path.read_text().strip()
            if value:
                return value
    direct = os.environ.get(var_name)
    return direct.strip() if direct else direct


def get_jwt_key() -> str:
    """Return BABEL_USER_JWT_KEY after validating it.

    The key is used as-is (its ASCII bytes, not hex-decoded) as the HS512
    secret, which is how SurrealDB uses the KEY of an access method.
    """
    key = _read_secret("BABEL_USER_JWT_KEY")
    if not key:
        raise BabelConfigError(
            "BABEL_MULTIUSER is on but BABEL_USER_JWT_KEY is not set"
        )
    if not _KEY_RE.match(key):
        raise BabelConfigError(
            "BABEL_USER_JWT_KEY must be 64 to 1024 hexadecimal characters"
        )
    return key


def is_valid_owner(owner: object) -> bool:
    """Whether `owner` is a Babel user id (lowercase canonical UUID)."""
    return isinstance(owner, str) and bool(_OWNER_RE.match(owner))


def validate_settings() -> None:
    """Fail fast on a misconfigured multi-user deployment.

    Called once at startup by the API and the worker. A no-op when the mode
    is off.
    """
    if not is_multiuser_enabled():
        return
    get_jwt_key()
    if _read_secret("OPEN_NOTEBOOK_PASSWORD"):
        raise BabelConfigError(
            "OPEN_NOTEBOOK_PASSWORD must be unset when BABEL_MULTIUSER is on: "
            "requests are authenticated with Babel user tokens instead"
        )
