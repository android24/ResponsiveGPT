import hashlib
import json
import os
from copy import deepcopy
from pathlib import Path
from typing import Any


class JsonDiskCache:
    """Small JSON-on-disk cache for deterministic experiment artifacts."""

    def __init__(self, cache_dir: str | None, *, enabled: bool = True, budget=None):
        self.budget=budget
        self.cache_dir = Path(cache_dir).expanduser() if cache_dir else None
        if budget and self.cache_dir and not self.cache_dir.resolve().is_relative_to(budget.root):raise ValueError('Cache directory must be run-owned')
        self.enabled = bool(enabled and self.cache_dir)
        self.hits = 0
        self.misses = 0
        self.writes = 0
        self.errors = 0
        self.last_metadata={}
        if self.enabled:
            self.cache_dir.mkdir(parents=True, exist_ok=True)

    @staticmethod
    def stable_hash(payload: Any) -> str:
        text = json.dumps(
            payload,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
            default=str,
        )
        return hashlib.sha256(text.encode("utf-8")).hexdigest()

    def path_for_key(self, key: str) -> Path:
        if not self.cache_dir:
            raise RuntimeError("cache_dir is not configured")
        return self.cache_dir / f"{key}.json"

    def get(self, key: str) -> Any | None:
        self.last_metadata={}
        if not self.enabled:
            return None
        path = self.path_for_key(key)
        if not path.exists():
            self.misses += 1
            return None
        try:
            with path.open("r", encoding="utf-8") as stream:
                obj = json.load(stream)
            self.hits += 1
            self.last_metadata=obj.get('metadata') or {}
            if self.budget:self.budget.touch_file(path)
            return deepcopy(obj.get("value"))
        except Exception:
            self.errors += 1
            self.misses += 1
            return None

    def set(self, key: str, value: Any, *, metadata: dict | None = None) -> None:
        if not self.enabled:
            return
        path = self.path_for_key(key)
        payload = {
            "key": key,
            "metadata": metadata or {},
            "value": value,
        }
        try:
            from .atomic_io import atomic_json
            atomic_json(path,payload)
            if self.budget:self.budget.touch_file(path)
            self.writes += 1
        except Exception:
            self.errors += 1

    def stats(self) -> dict:
        return {
            "enabled": self.enabled,
            "cache_dir": str(self.cache_dir) if self.cache_dir else "",
            "hits": self.hits,
            "misses": self.misses,
            "writes": self.writes,
            "errors": self.errors,
        }
