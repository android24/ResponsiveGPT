"""One versioned named record for normal, dry-run and inspection frames."""

import csv
from dataclasses import dataclass
import math
import os
from pathlib import Path
import json
import time
from .metric_observation import METRIC_VERSION, finite, validate_observation

FRAME_SCHEMA_VERSION = "frame_record_v3_clock_missingness"
DEFAULTS = {
    "event_index": None,
    "recordingId": None,
    "event_id": None,
    "eventType": None,
    "pair_type": None,
    "location_id": None,
    "ego_id": None,
    "other_id": None,
    "frame_index": None,
    "ttc_s": None,
    "thw_s": None,
    "drac_mps2": None,
    "dcpa_m": None,
    "ttca_s": None,
    "predicted_ttc_s": None,
    "min_future_distance_m": None,
    "physical_risk_index": None,
    "physical_risk_level": "unknown",
    "is_violation": None,
    "ego_speed_mps": None,
    "rel_speed_mps": None,
    "headway_m": None,
    "vrus_present": None,
    "num_triggers": 0,
    "num_rules": 0,
    "num_law_evidence": 0,
    "num_case_evidence": 0,
    "num_scenario_evidence": 0,
    "llm_called": False,
    "decision_source": "unknown",
    "planning_active": False,
    "planning_age_frames": None,
    "planning_risk_level": "unknown",
    "planning_strategy": "unknown",
    "planning_hint_admitted": False,
    "planning_freshness_state": "not_applicable",
    "planning_refresh_blocked_reason": "",
    "rag_mode": "none",
    "num_rag_evidence": 0,
    "used_evidence_count": 0,
    "is_grounded": False,
    "evidence_support_level": "none",
    "hallucinated_evidence_count": 0,
    "frame_schema_version": FRAME_SCHEMA_VERSION,
    "execution_mode": "normal",
    "response_status": "not_applicable",
    "native_success": False,
    "metric_version": METRIC_VERSION,
    "metric_status": "unknown",
    "metric_observations": {},
    "source_time_s": None,
    "frame_rate_hz": None,
    "decision_step": None,
    "processing_wall_time_s": None,
    "unsafe_ttc": None,
    "unsafe_thw": None,
    "unsafe_drac": None,
    "unsafe_dcpa": None,
    "unsafe_future_distance": None,
}
FRAME_FIELDS = tuple(DEFAULTS)
BOOL_FIELDS = {
    "unsafe_ttc",
    "unsafe_thw",
    "unsafe_drac",
    "unsafe_dcpa",
    "unsafe_future_distance",
    "is_violation",
    "vrus_present",
    "llm_called",
    "planning_active",
    "planning_hint_admitted",
    "is_grounded",
    "native_success",
}
INT_FIELDS = {
    "decision_step",
    "event_index",
    "frame_index",
    "num_triggers",
    "num_rules",
    "num_law_evidence",
    "num_case_evidence",
    "num_scenario_evidence",
    "planning_age_frames",
    "num_rag_evidence",
    "used_evidence_count",
    "hallucinated_evidence_count",
}
FLOAT_FIELDS = {
    "source_time_s",
    "frame_rate_hz",
    "processing_wall_time_s",
    "ttc_s",
    "thw_s",
    "drac_mps2",
    "dcpa_m",
    "ttca_s",
    "predicted_ttc_s",
    "min_future_distance_m",
    "physical_risk_index",
    "ego_speed_mps",
    "rel_speed_mps",
    "headway_m",
}


@dataclass(frozen=True)
class FrameRecord:
    values: dict

    @classmethod
    def from_values(cls, **values):
        if set(values) - set(FRAME_FIELDS):
            raise ValueError(
                "Unknown frame columns: " + str(set(values) - set(FRAME_FIELDS))
            )
        out = {**DEFAULTS, **values}
        if not isinstance(out["metric_observations"], dict):
            raise ValueError("Metric observations must be an object")
        json.dumps(out["metric_observations"], allow_nan=False)
        for observation in out["metric_observations"].values():
            validate_observation(observation)
        for key in BOOL_FIELDS:
            v = out[key]
            if v in (None, ""):
                out[key] = None
            elif type(v) is bool or type(v) is int and v in (0, 1):
                out[key] = bool(v)
            else:
                raise ValueError("Invalid boolean frame field: " + key)
        for key in INT_FIELDS:
            v = out[key]
            if v in (None, ""):
                out[key] = None
            elif type(v) is not int or v < 0:
                raise ValueError("Invalid integer frame field: " + key)
        for key in FLOAT_FIELDS:
            v = out[key]
            if v in (None, ""):
                out[key] = None
            elif type(v) not in (int, float):
                raise ValueError("Invalid numeric frame field: " + key)
            elif not math.isfinite(v):
                out[key] = None
        if out["frame_schema_version"] != FRAME_SCHEMA_VERSION:
            raise ValueError("Wrong frame schema version")
        if out["frame_rate_hz"] is not None and out["frame_rate_hz"] <= 0:
            raise ValueError("Invalid declared frame rate")
        if out["source_time_s"] is not None and out["source_time_s"] < 0:
            raise ValueError("Invalid source time")
        return cls(out)


def ensure_frame_file(path):
    path = Path(path)
    if path.exists():
        with path.open(newline="", encoding="utf-8") as stream:
            if next(csv.reader(stream), None) != list(FRAME_FIELDS):
                raise ValueError("Frame header/schema mismatch")
    else:
        with path.open("x", newline="", encoding="utf-8") as stream:
            csv.DictWriter(stream, fieldnames=FRAME_FIELDS).writeheader()
            stream.flush()
            os.fsync(stream.fileno())


def write_frame_record(path, record):
    if not isinstance(record, FrameRecord):
        raise TypeError("FrameRecord required")
    record = FrameRecord.from_values(**record.values)
    ensure_frame_file(path)
    with open(path, "a", newline="", encoding="utf-8") as stream:
        csv.DictWriter(stream, fieldnames=FRAME_FIELDS).writerow(
            {
                k: (
                    int(v)
                    if type(v) is bool
                    else json.dumps(v, sort_keys=True) if isinstance(v, dict) else v
                )
                for k, v in record.values.items()
            }
        )
        stream.flush()
        os.fsync(stream.fileno())


def read_frame_records(path):
    with open(path, newline="", encoding="utf-8") as stream:
        reader = csv.DictReader(stream)
        if reader.fieldnames != list(FRAME_FIELDS):
            raise ValueError("Frame header/schema mismatch")
        out = []
        for row in reader:
            if None in row or any(v is None for v in row.values()):
                raise ValueError("Frame row has wrong column count")
            for key in BOOL_FIELDS | INT_FIELDS | FLOAT_FIELDS:
                value = row[key]
                if value == "":
                    row[key] = None
                elif key in FLOAT_FIELDS:
                    row[key] = float(value)
                else:
                    row[key] = int(value)
            row["metric_observations"] = json.loads(row["metric_observations"])
            out.append(FrameRecord.from_values(**row).values)
        return out


def metric_frame_values(scene, metrics=None, *, decision_step=None):
    value = getattr(metrics, "physical_risk_index", None)
    return {
        "metric_version": METRIC_VERSION,
        "metric_status": (
            "not_applicable"
            if metrics is None
            else "observed" if finite(value) else "unknown"
        ),
        "metric_observations": getattr(metrics, "metric_observations", {}),
        "source_time_s": getattr(scene, "source_time_s", None),
        "frame_rate_hz": getattr(scene, "frame_rate_hz", None),
        "decision_step": decision_step,
        "processing_wall_time_s": time.time(),
        **{
            name: getattr(metrics, name, None)
            for name in (
                "unsafe_ttc",
                "unsafe_thw",
                "unsafe_drac",
                "unsafe_dcpa",
                "unsafe_future_distance",
            )
        },
    }
