"""One selection parser and a separately checked, versioned selection artifact."""

from dataclasses import asdict, dataclass
import hashlib
import json
import random
import re
from pathlib import Path

SELECTION_VERSION = "source_row_selection_v1"


def census_candidates(summary_csv, dataset):
    summary = Path(summary_csv)
    candidates = [summary.parent / f"{dataset}_cumulative_census.csv"]
    if "_seed" in summary.stem:
        suffix = summary.stem.rsplit("_seed", 1)[1]
        candidates.append(
            summary.parent / f"{dataset}_core_sample_census_seed{suffix}.csv"
        )
    return candidates


def strict_integer(value, *, default, name):
    if value is None:
        return default
    if isinstance(value, str) and re.fullmatch(r"-?\d+", value):
        value = int(value)
    if type(value) is not int:
        raise ValueError(f"{name} must be an integer")
    return value


@dataclass(frozen=True)
class SelectionConfig:
    start_index: int = 0
    end_index: int | None = None
    shard_id: int | None = None
    num_shards: int | None = None
    episode_order_seed: int = 0
    limit: int = 0

    def __post_init__(self):
        for key, value in asdict(self).items():
            if value is not None and (type(value) is not int or value < 0):
                raise ValueError(f"Invalid normalized selection field: {key}")
        if self.end_index is not None and self.end_index < self.start_index:
            raise ValueError("Invalid normalized selection range")
        if (self.shard_id is None) != (self.num_shards is None) or (
            self.shard_id is not None and not self.shard_id < self.num_shards
        ):
            raise ValueError("Invalid normalized shard pair")

    @classmethod
    def from_mapping(cls, values):
        cached = values.get("selection_config")
        if isinstance(cached, cls):
            # A parsed object is authoritative; disallow mutation of its inputs.
            raw = {k: values.get(k) for k in cls.__dataclass_fields__ if k in values}
            if cls.from_mapping(raw) != cached:
                raise ValueError("Selection inputs changed after parsing")
            return cached
        parsed = {
            name: strict_integer(values.get(name), default=default, name=name)
            for name, default in [
                ("start_index", 0),
                ("end_index", None),
                ("shard_id", None),
                ("num_shards", None),
                ("episode_order_seed", 0),
                ("limit", 0),
            ]
        }
        if parsed["end_index"] == -1:
            parsed["end_index"] = None
        if parsed["shard_id"] == -1:
            parsed["shard_id"] = None
        if parsed["num_shards"] == 0:
            parsed["num_shards"] = None
        if any(parsed[k] < 0 for k in ("start_index", "episode_order_seed", "limit")):
            raise ValueError("Selection start, seed and limit must be nonnegative")
        end, start, sid, count = (
            parsed[k] for k in ("end_index", "start_index", "shard_id", "num_shards")
        )
        if end is not None and (end < 0 or end < start):
            raise ValueError("Invalid selection range")
        if (sid is None) != (count is None) or (
            sid is not None and not 0 <= sid < count
        ):
            raise ValueError("Invalid shard_id/num_shards pair")
        return cls(**parsed)

    def indices(self, count, *, apply_limit=True):
        if type(count) is not int or count < 0:
            raise ValueError("Source count must be nonnegative integer")
        end = count if self.end_index is None else min(count, self.end_index)
        ids = [
            i
            for i in range(self.start_index, end)
            if self.shard_id is None or i % self.num_shards == self.shard_id
        ]
        if self.episode_order_seed:
            random.Random(self.episode_order_seed).shuffle(ids)
        return ids[: self.limit] if apply_limit and self.limit else ids


def selection_config(args):
    cfg = SelectionConfig.from_mapping(vars(args))
    args.selection_config = cfg
    return cfg


def manifest_hash(manifest):
    return hashlib.sha256(
        json.dumps(
            {k: v for k, v in manifest.items() if k != "sha256"},
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        ).encode()
    ).hexdigest()


def build_selection_manifest(count, config, *, source_sha256):
    result = {
        "selection_version": SELECTION_VERSION,
        "source_sha256": source_sha256,
        "source_count": count,
        "config": asdict(config),
        "selected_ids": config.indices(count, apply_limit=False),
    }
    result["sha256"] = manifest_hash(result)
    return result


def validate_selection_manifest(manifest, *, source_sha256):
    """Check membership/completeness directly; do not call Config.indices."""
    if (
        manifest.get("selection_version") != SELECTION_VERSION
        or manifest.get("source_sha256") != source_sha256
    ):
        raise ValueError("Selection source/version mismatch")
    c = manifest["config"]
    cfg = SelectionConfig.from_mapping(c)
    if asdict(cfg) != c:
        raise ValueError("Selection config is not normalized")
    n = manifest["source_count"]
    if type(n) is not int or n < 0:
        raise ValueError("Invalid source count")
    ids = manifest["selected_ids"]
    if any(type(i) is not int for i in ids) or len(ids) != len(set(ids)):
        raise ValueError("Duplicate/invalid sample IDs")
    # Independent enumeration of the universe and explicit predicates.
    expected = {
        i
        for i in range(n)
        if i >= c["start_index"]
        and (c["end_index"] is None or i < c["end_index"])
        and (c["shard_id"] is None or i % c["num_shards"] == c["shard_id"])
    }
    if set(ids) != expected:
        raise ValueError("Selection has overlap, missing or out-of-scope samples")
    ordered = sorted(expected)
    if c["episode_order_seed"]:
        random.Random(c["episode_order_seed"]).shuffle(ordered)
    if ids != ordered:
        raise ValueError("Selection order mismatch")
    planned = manifest.get("planned_execution_ids", ids)
    executed = manifest.get("executed_ids", [])
    if any(type(i) is not int for i in [*planned, *executed]):
        raise ValueError("Execution IDs must be integers")
    if len(set(planned)) != len(planned) or not set(planned) <= expected:
        raise ValueError("Invalid execution selection")
    if "planned_execution_ids" in manifest:
        context = manifest.get("adaptation_context", {})
        pool = manifest.get("adaptation_pool_ids", [])
        adaptation = manifest.get("adaptation_ids", [])
        if any(type(i) is not int for i in [*pool, *adaptation]):
            raise ValueError("Adaptation IDs must be integers")
        if len(set(pool)) != len(pool) or not set(pool) <= expected:
            raise ValueError("Invalid adaptation pool")
        if context.get("enabled"):
            requested = context["episodes"]
            requested_pool = context["pool"] or requested
            if (
                type(requested) is not int
                or type(requested_pool) is not int
                or min(requested, requested_pool) < 0
            ):
                raise ValueError("Invalid adaptation counts")
            if (
                len(pool) > max(requested, requested_pool)
                or adaptation != pool[:requested]
            ):
                raise ValueError("Adaptation selection contradicts requested counts")
        elif pool or adaptation:
            raise ValueError("Disabled adaptation cannot remove selected samples")
        execution_order = [i for i in ordered if i in set(adaptation)] + [
            i for i in ordered if i not in set(pool)
        ]
        expected_execution = (
            execution_order[: c["limit"]] if c["limit"] else execution_order
        )
        if planned != expected_execution:
            raise ValueError("Execution selection contradicts adaptation/order/limit")
    if len(set(executed)) != len(executed) or not set(executed) <= set(planned):
        raise ValueError("Invalid committed selection")
    if manifest.get("sha256") != manifest_hash(manifest):
        raise ValueError("Selection hash mismatch")
