"""Frozen decision-level semantic memory with explicit provenance.

Exact squared-L2 search replaces Chroma's index, not its text embedding query.
No metric normalization, hand-weighted risk distance, or similarity cutoff.
"""

from copy import deepcopy
import hashlib
import json
import math
from pathlib import Path

from .baselines import canonical_recording_id
from .dilu_protocol import UPSTREAM_COMMIT


def _vector(values, dimension):
    if not isinstance(values, list) or len(values) != dimension:
        raise ValueError("DiLu embedding dimension mismatch")
    if any(type(v) not in (int, float) or not math.isfinite(v) for v in values):
        raise ValueError("DiLu embedding must contain finite numbers")
    if not any(values):
        raise ValueError("DiLu embedding cannot be zero")
    return list(values)


class DiLuMemory:
    def __init__(self, payload: dict, embedder=None, *, artifact_sha256=""):
        if payload.get("schema_version") != "dilu_memory_v1":
            raise ValueError("Expected decision-level dilu_memory_v1 artifact")
        if payload.get("upstream_commit") != UPSTREAM_COMMIT:
            raise ValueError("DiLu upstream revision mismatch")
        self.embedding_spec = dict(payload.get("embedding") or {})
        spec = self.embedding_spec
        if spec.get("metric") != "squared_l2" or spec.get("provider") not in {"openai", "ollama"}:
            raise ValueError("DiLu memory requires an explicit embedding provider and squared_l2 metric")
        if not isinstance(spec.get("model"), str) or not spec["model"].strip():
            raise ValueError("Missing DiLu embedding model")
        dimension = spec.get("dimension")
        if type(dimension) is not int or dimension <= 0:
            raise ValueError("Invalid DiLu embedding dimension")
        entries = payload.get("entries")
        if not isinstance(entries, list) or not entries:
            raise ValueError("DiLu seed memory is empty")
        ids = set()
        for entry in entries:
            for key in ("id", "scenario_description", "human_question", "llm_response"):
                if not isinstance(entry.get(key), str) or not entry[key].strip():
                    raise ValueError(f"Missing decision-level memory field: {key}")
            if entry["id"] in ids:
                raise ValueError("Duplicate DiLu memory ID")
            ids.add(entry["id"])
            if type(entry.get("action")) is not int or entry["action"] not in range(5):
                raise ValueError("Invalid memory action ID")
            _vector(entry.get("embedding"), dimension)
            origin = entry.get("provenance") or {}
            if origin.get("split") not in {"train", "memory"} or not origin.get("dataset"):
                raise ValueError("Memory requires training/memory provenance, never evaluation labels")
            canonical_recording_id(origin.get("recording_id"))
        self._entries = deepcopy(entries)
        self._payload = deepcopy(payload)
        self.embedder = embedder
        self.artifact_sha256 = artifact_sha256 or hashlib.sha256(
            json.dumps(payload, sort_keys=True, allow_nan=False).encode()
        ).hexdigest()

    @property
    def entries(self):
        return deepcopy(self._entries)

    @property
    def payload(self):
        return deepcopy(self._payload)

    def validate_embedding_identity(self):
        if self.embedding_spec.get("identity_status") == "unverified_legacy":
            raise ValueError("Original embedding model is unverified; re-embed all memory texts before use")

    def provenance_records(self):
        origins = []
        for entry in self._entries:
            origins.extend([entry["provenance"], *entry.get("provenance_history", [])])
            if entry.get("previous_provenance"):
                origins.append(entry["previous_provenance"])
        return deepcopy(origins)

    @classmethod
    def load(cls, path, embedder=None):
        if not path:
            raise ValueError("--dilu_memory_path is required; no implicit cold-start baseline")
        content = Path(path).read_bytes()
        return cls(json.loads(content), embedder, artifact_sha256=hashlib.sha256(content).hexdigest())

    def validate_evaluation_recordings(self, recording_ids, *, dataset):
        heldout = {canonical_recording_id(value) for value in recording_ids}
        for origin in self.provenance_records():
            if str(origin["dataset"]).lower() == str(dataset).lower() and canonical_recording_id(
                origin["recording_id"]
            ) in heldout:
                raise ValueError("DiLu seed memory overlaps an evaluation recording")

    def retrieve(self, description, top_k=3):
        if type(top_k) is not int or top_k < 0 or top_k > len(self._entries):
            raise ValueError("Invalid DiLu few-shot count for seed memory")
        if top_k == 0:
            return []
        self.validate_embedding_identity()
        if self.embedder is None:
            raise ValueError("DiLu semantic embedder is not configured")
        query = _vector(self.embedder.embed(description), self.embedding_spec["dimension"])
        scores = [(sum((a - b) ** 2 for a, b in zip(query, entry["embedding"])), index)
                  for index, entry in enumerate(self._entries)]
        selected = []
        for distance, index in sorted(scores)[:top_k]:
            entry = deepcopy(self._entries[index])
            entry.pop("embedding")
            entry["distance"] = distance
            selected.append(entry)
        return selected
