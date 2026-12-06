"""HS512 JSON Web Tokens for Babel user sessions.

Only what the Babel contract needs, on the standard library: a strict
HS512-only verifier (the `alg` header is never trusted to pick an algorithm)
and a signer for the tokens the worker mints. SurrealDB verifies every token
again when a connection authenticates with it.
"""

import base64
import binascii
import hashlib
import hmac
import json
import re
import time
from typing import Any, Dict, Optional

from open_notebook.babel.config import (
    ACCESS_NAME,
    CLOCK_SKEW_SECONDS,
    MAX_TOKEN_LIFETIME_SECONDS,
    SYSTEM_ROLE,
    SYSTEM_SUBJECT,
    is_valid_owner,
)

MAX_TOKEN_LENGTH = 4096

_SEGMENT_RE = re.compile(r"^[A-Za-z0-9_-]+$")

# Claims a Babel token may carry. Anything else is refused, in particular the
# claims SurrealDB reads to pick a user identity or roles (id, rl, ...).
_ALLOWED_CLAIMS = {
    "ns",
    "db",
    "ac",
    "sub",
    "iat",
    "exp",
    "nbf",
    "iss",
    "aud",
    "jti",
    "babel_role",
}


class BabelTokenError(Exception):
    """A token was refused. The message is safe to return to the client."""


def _b64url_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64url_decode(segment: str) -> bytes:
    if not _SEGMENT_RE.match(segment):
        raise BabelTokenError("Malformed token")
    try:
        return base64.urlsafe_b64decode(segment + "=" * (-len(segment) % 4))
    except (binascii.Error, ValueError) as e:
        raise BabelTokenError("Malformed token") from e


def _sign(signing_input: bytes, key: str) -> bytes:
    return hmac.new(key.encode("ascii"), signing_input, hashlib.sha512).digest()


def encode(claims: Dict[str, Any], key: str) -> str:
    """Sign `claims` as an HS512 JWT."""
    header = _b64url_encode(
        json.dumps({"alg": "HS512", "typ": "JWT"}, separators=(",", ":")).encode()
    )
    payload = _b64url_encode(json.dumps(claims, separators=(",", ":")).encode())
    signing_input = f"{header}.{payload}".encode("ascii")
    return f"{header}.{payload}.{_b64url_encode(_sign(signing_input, key))}"


def _int_claim(claims: Dict[str, Any], name: str) -> int:
    value = claims.get(name)
    if isinstance(value, bool) or not isinstance(value, int):
        raise BabelTokenError(f"Token claim '{name}' is missing or invalid")
    return value


def verify(
    token: str,
    key: str,
    *,
    namespace: str,
    database: str,
    now: Optional[float] = None,
) -> Dict[str, Any]:
    """Verify a Babel token and return its claims.

    Raises BabelTokenError for a malformed token, a bad signature, an
    algorithm other than HS512, an expired or too long-lived token, a token
    for another namespace, database or access method, or a subject that is
    not a Babel user id (or "system" with `babel_role` = "system").
    """
    if not isinstance(token, str) or not token or len(token) > MAX_TOKEN_LENGTH:
        raise BabelTokenError("Malformed token")
    try:
        token.encode("ascii")
    except UnicodeEncodeError as e:
        raise BabelTokenError("Malformed token") from e
    parts = token.split(".")
    if len(parts) != 3:
        raise BabelTokenError("Malformed token")
    header_b64, payload_b64, signature_b64 = parts

    try:
        header = json.loads(_b64url_decode(header_b64))
    except (ValueError, UnicodeDecodeError) as e:
        raise BabelTokenError("Malformed token") from e
    if not isinstance(header, dict) or header.get("alg") != "HS512":
        raise BabelTokenError("Token algorithm must be HS512")
    if header.get("typ") not in (None, "JWT") or "crit" in header:
        raise BabelTokenError("Unsupported token header")

    expected = _sign(f"{header_b64}.{payload_b64}".encode("ascii"), key)
    if not hmac.compare_digest(expected, _b64url_decode(signature_b64)):
        raise BabelTokenError("Invalid token signature")

    try:
        claims = json.loads(_b64url_decode(payload_b64))
    except (ValueError, UnicodeDecodeError) as e:
        raise BabelTokenError("Malformed token") from e
    if not isinstance(claims, dict):
        raise BabelTokenError("Malformed token")
    unexpected = set(claims) - _ALLOWED_CLAIMS
    if unexpected:
        raise BabelTokenError("Token carries unsupported claims")

    current = time.time() if now is None else now
    iat = _int_claim(claims, "iat")
    exp = _int_claim(claims, "exp")
    if exp <= current:
        raise BabelTokenError("Token has expired")
    if iat > current + CLOCK_SKEW_SECONDS:
        raise BabelTokenError("Token is not valid yet")
    if exp <= iat or exp - iat > MAX_TOKEN_LIFETIME_SECONDS:
        raise BabelTokenError("Token lifetime is invalid")
    if "nbf" in claims and _int_claim(claims, "nbf") > current + CLOCK_SKEW_SECONDS:
        raise BabelTokenError("Token is not valid yet")

    if claims.get("ns") != namespace or claims.get("db") != database:
        raise BabelTokenError("Token is for another database")
    if claims.get("ac") != ACCESS_NAME:
        raise BabelTokenError("Token is for another access method")

    role = claims.get("babel_role")
    subject = claims.get("sub")
    if role is None:
        if not is_valid_owner(subject):
            raise BabelTokenError("Token subject is not a Babel user id")
    elif role == SYSTEM_ROLE:
        if subject != SYSTEM_SUBJECT:
            raise BabelTokenError("System token subject must be 'system'")
    else:
        raise BabelTokenError("Unknown token role")
    return claims


def mint_user_token(
    owner: str,
    key: str,
    *,
    namespace: str,
    database: str,
    lifetime: int,
    now: Optional[float] = None,
) -> str:
    """Mint a short user token for `owner` (worker jobs, token refresh)."""
    if not is_valid_owner(owner):
        raise ValueError("owner must be a Babel user id")
    if not 0 < lifetime <= MAX_TOKEN_LIFETIME_SECONDS:
        raise ValueError("invalid token lifetime")
    issued = int(time.time() if now is None else now)
    return encode(
        {
            "ns": namespace,
            "db": database,
            "ac": ACCESS_NAME,
            "sub": owner,
            "iat": issued,
            "exp": issued + lifetime,
        },
        key,
    )
