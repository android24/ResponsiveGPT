"""Semantic identities, excluding credentials and unrelated run IDs."""

import hashlib
import json
from urllib.parse import parse_qsl, urlsplit

CALL_IDENTITY_VERSION = "call_identity_v1"


def semantic_hash(value):
    return hashlib.sha256(
        json.dumps(
            value,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
            allow_nan=False,
        ).encode()
    ).hexdigest()


def endpoint_identity(url):
    parsed = urlsplit(str(url))
    secret_names = {
        "api_key",
        "apikey",
        "key",
        "token",
        "access_token",
        "secret",
        "password",
        "authorization",
        "signature",
    }
    return {
        "scheme": parsed.scheme.lower(),
        "host": (parsed.hostname or "").lower(),
        "port": parsed.port,
        "path": parsed.path.rstrip("/") or "/",
        "route_query": [
            (k, v)
            for k, v in parse_qsl(parsed.query, keep_blank_values=True)
            if k.lower() not in secret_names
        ],
    }


def model_call_identity(model, **settings):
    method = getattr(model, "call_identity", None)
    if not callable(method):
        return None  # Unknown custom clients are not interchangeable.
    identity = method(**settings)
    if not isinstance(identity, dict) or not identity:
        return None
    semantic_hash(
        identity
    )  # Reject opaque/non-finite identities instead of str(object).
    return identity
