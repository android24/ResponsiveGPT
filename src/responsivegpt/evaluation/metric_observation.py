"""Versioned observations: a missing value is not a zero-valued measurement."""

from dataclasses import asdict, dataclass
import math

METRIC_VERSION = "responsivegpt_metrics_v2_clock_missingness"
LEGACY_METRIC_VERSION = "legacy_metrics_unversioned"


def finite(value):
    return type(value) in (int, float) and math.isfinite(value)


def get(value, key, default=None):
    return (
        value.get(key, default)
        if isinstance(value, dict)
        else getattr(value, key, default)
    )


@dataclass(frozen=True)
class MetricObservation:
    value: float | None
    status: str
    valid_count: int
    total_count: int
    unit: str = "ratio"
    clock: str = "observed_samples"
    metric_version: str = METRIC_VERSION

    def __post_init__(self):
        if (
            type(self.valid_count) is not int
            or type(self.total_count) is not int
            or not 0 <= self.valid_count <= self.total_count
        ):
            raise ValueError("Invalid metric observation counts")
        if self.status not in {
            "observed",
            "unknown",
            "invalid",
            "censored",
            "not_applicable",
        }:
            raise ValueError("Invalid metric status")
        if self.status == "observed" and (
            not finite(self.value) or self.valid_count == 0
        ):
            raise ValueError(
                "Observed metric needs a finite value and actual observations"
            )
        if self.status != "observed" and (self.value is not None or self.valid_count):
            raise ValueError(
                "Unobserved metric cannot carry a numeric score or valid count"
            )

    def as_dict(self):
        return {
            **asdict(self),
            "coverage": (
                self.valid_count / self.total_count if self.total_count else None
            ),
            "complete": self.total_count > 0 and self.valid_count == self.total_count,
        }


def observe(values, *, total_count=None, unit="ratio", status=None):
    values = list(values)
    valid = [float(v) for v in values if finite(v)]
    total = len(values) if total_count is None else total_count
    return MetricObservation(
        sum(valid) / len(valid) if valid else None,
        status or ("observed" if valid else "unknown"),
        len(valid),
        total,
        unit,
    ).as_dict()


def flag_observation(values):
    return observe([float(v) if type(v) is bool else None for v in values])


def physical_risk_state(metric):
    flags = [
        get(metric, key)
        for key in (
            "unsafe_ttc",
            "unsafe_drac",
            "unsafe_dcpa",
            "unsafe_future_distance",
        )
    ]
    risk = get(metric, "physical_risk_index")
    if any(v is True for v in flags):
        return True
    if finite(risk):
        return risk >= 0.65
    return None


def decision_is_observed(decision):
    return (
        isinstance(decision, dict)
        and decision.get("native_success") is not False
        and decision.get("response_status")
        not in {"invalid_response", "request_failed", "fallback"}
    )


def pool_observations(observations, *, unit=None):
    observations = list(observations)
    for observation in observations:
        validate_observation(observation)
    units = {o.get("unit", "ratio") for o in observations}
    versions = {o.get("metric_version", METRIC_VERSION) for o in observations}
    if len(units) > 1 or len(versions) > 1:
        raise ValueError("Cannot pool different metric units or versions")
    unit = unit or next(iter(units), "ratio")
    if units and units != {unit}:
        raise ValueError("Pooled metric unit differs from its observations")
    total = sum(int(o.get("total_count", 0)) for o in observations)
    valid = sum(
        int(o.get("valid_count", 0)) for o in observations if finite(o.get("value"))
    )
    weighted = sum(
        o["value"] * o["valid_count"] for o in observations if finite(o.get("value"))
    )
    return MetricObservation(
        weighted / valid if valid else None,
        "observed" if valid else "unknown",
        valid,
        total,
        unit,
    ).as_dict()


def metric_from_record(record, key):
    obs = (record.get("metric_observations") or {}).get(key)
    if isinstance(obs, dict):
        return obs
    value = record.get(key)
    return {**observe([value]), "metric_version": LEGACY_METRIC_VERSION}


def validate_observation(observation):
    if (
        not isinstance(observation, dict)
        or not {"value", "status", "valid_count", "total_count"} <= observation.keys()
    ):
        raise ValueError("Metric observation fields missing")
    actual = MetricObservation(
        **{
            k: observation[k] for k in ("value", "status", "valid_count", "total_count")
        },
        unit=observation.get("unit", "ratio"),
        clock=observation.get("clock", "observed_samples"),
        metric_version=observation.get("metric_version", METRIC_VERSION)
    )
    expected = actual.as_dict()
    for name in ("coverage", "complete"):
        if name in observation and observation[name] != expected[name]:
            raise ValueError("Metric observation " + name + " contradicts counts")


def validate_metric_tree(record):
    """Check observation structure and prevent a nullable score being refilled."""
    if isinstance(record, list):
        for item in record:
            validate_metric_tree(item)
    elif isinstance(record, dict):
        observations = record.get("metric_observations", {})
        if not isinstance(observations, dict):
            raise ValueError("Metric observations must be an object")
        for name, observation in observations.items():
            validate_observation(observation)
            if observation.get("metric_version") != METRIC_VERSION:
                raise ValueError("Observation metric version mismatch")
            if name in record and record[name] != observation["value"]:
                raise ValueError("Metric score contradicts observation: " + name)
        for name, item in record.items():
            if name != "metric_observations":
                validate_metric_tree(item)
