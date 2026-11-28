"""Private result identity propagated through every cache layer."""

from contextlib import nullcontext
from inspect import getattr_static
from .call_identity import semantic_hash


def scoped_model_cache(model, scope):
    method = (
        getattr(model, "cache_context", None)
        if getattr_static(model, "cache_context", None) is not None
        else None
    )
    return method(scope or {}) if callable(method) else nullcontext()


def private_cache_scope(*, user_id, protocol, profile, knowledge_hash, temporal=None):
    if not isinstance(user_id, str) or not user_id:
        raise ValueError("Private cache needs an owner")
    if isinstance(profile, dict) and profile.get("user_id") not in (None, user_id):
        raise ValueError("Profile owner differs from current cache owner")
    return {
        "scope_version": "private_results_v1",
        "user_id": user_id,
        "protocol": protocol,
        "profile_hash": semantic_hash(profile),
        "knowledge_hash": knowledge_hash,
        "temporal_hash": semantic_hash(temporal or {}),
    }
