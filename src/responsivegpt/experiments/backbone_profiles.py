"""Public, explicit matched-backbone profiles; private account files stay untouched."""

from contextlib import contextmanager
from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path
import re
from urllib.parse import urlsplit

from ..application.dilu_memory import DiLuMemory
from .experiment_fingerprint import METHOD_VERSION


def load_backbone_profile(path):
    content = Path(path).read_bytes()
    profile = json.loads(content)
    if profile.get("schema_version") != "action_backbone_profile_v1":
        raise ValueError("Expected a frozen action-backbone profile")
    family, model = profile.get("family"), profile.get("model", "")
    if family == "gpt":
        valid = model.startswith("gpt-") and profile.get("transport") == "openai_chat"
    elif family == "claude":
        valid = bool(re.fullmatch(r"claude-[a-z]+-[0-9-]+-[0-9]{8}", model)) and (
            profile.get("transport") == "anthropic_messages" and profile.get("thinking_mode") == "disabled")
    else:
        valid = False
    base = urlsplit(profile.get("base_url", ""))
    if (not valid or base.scheme != "https" or base.hostname != profile.get("api_host")
            or base.username or base.password or base.query or base.fragment):
        raise ValueError("Declare an explicit supported model family and provider endpoint")
    if family == "claude":
        native = urlsplit(profile.get("anthropic_base_url", ""))
        if native.scheme != "https" or native.hostname != base.hostname or native.path.rstrip("/") != "/anthropic":
            raise ValueError("Claude profile requires a same-provider native Anthropic endpoint")
    memory = DiLuMemory.load(profile.get("memory_path"))
    memory.validate_embedding_identity()
    if (memory.artifact_sha256 != profile.get("memory_sha256")
            or memory.embedding_spec.get("provider") != "ollama"
            or memory.embedding_spec.get("model_digest") != profile.get("embedding_model_digest")):
        raise ValueError("Backbone profile must retain the frozen local seed and embedding digest")
    return {**profile, "profile_sha256": hashlib.sha256(content).hexdigest()}


def profile_environment(profile):
    return {"PRIMARY_MODEL": profile["model"], "CHEAP_MODEL": profile["model"], "FALLBACK_MODEL": "",
            "JIEKOU_BASE_URL": profile["base_url"], "LLM_TRANSPORT": profile["transport"],
            "ANTHROPIC_BASE_URL": profile.get("anthropic_base_url", ""),
            "LLM_MAX_RETRIES": "0", "LLM_MAX_COMPLETION_TOKENS": "2048",
            "OLLAMA_EMBED_MODEL": "nomic-embed-text"}


@contextmanager
def applied_profile(profile):
    changes = profile_environment(profile)
    before = {key: os.environ.get(key) for key in changes}
    try:
        os.environ.update(changes)
        yield
    finally:
        for key, value in before.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


def acceptance_config(base, profile):
    config = deepcopy(base)
    config["name"] = "action_backbone_acceptance_" + profile["family"] + "_" + METHOD_VERSION
    config["acceptance"] = {"chat_model": profile["model"], "api_host": profile["api_host"],
                            "transport": profile["transport"], "method_version": METHOD_VERSION,
                            "backbone_profile_sha256": profile["profile_sha256"]}
    config["comparison_scope"] = "Bounded matched-backbone technical acceptance, not a formal cross-family result."
    for arm in config["matrix"]["baselines"]:
        if arm.get("baseline_variant") == "dilu_style_memory":
            arm.setdefault("extra_args", {})["dilu_memory_path"] = profile["memory_path"]
    return config
