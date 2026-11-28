"""Source-clock visibility only; preference commits remain a separate stage."""

from collections import OrderedDict
from dataclasses import dataclass
import json
import time
from ..evaluation.metric_observation import finite

SCHEMA_VERSION = "responsivegpt_contracts_v1"
DIMENSIONS = {"following_margin_s", "comfort_jerk_mps3", "progress_speed_mps"}
FEEDBACK_FIELDS = {
    "schema_version",
    "feedback_id",
    "user_id",
    "target_decision_id",
    "observed_at_time_s",
    "arrived_at_time_s",
    "source",
    "kind",
    "scope",
    "dimension",
    "direction",
    "expires_at_time_s",
    "raw_text",
}


@dataclass
class TaskClock:
    last_frame: int | None = None
    last_time: float | None = None
    frame_rate_hz: float | None = None

    def observe(self, scene):
        frame = scene.frame_index
        fps = scene.frame_rate_hz
        source_time = scene.source_time_s
        if type(frame) is not int or frame < 0:
            raise ValueError("Source frame must be an exact nonnegative integer")
        if fps is not None and (not finite(fps) or fps <= 0):
            raise ValueError("Invalid source frame rate")
        if (
            fps is not None
            and self.frame_rate_hz is not None
            and fps != self.frame_rate_hz
        ):
            raise ValueError("Changed source frame rate")
        if fps is not None:
            self.frame_rate_hz = fps
        if source_time is None and fps is not None:
            source_time = frame / fps
        if source_time is not None and (not finite(source_time) or source_time < 0):
            raise ValueError("Invalid source time")
        if self.last_frame is not None:
            if frame <= self.last_frame:
                raise ValueError("Nonmonotonic source frame")
            if source_time is not None and self.last_time is not None:
                if source_time <= self.last_time:
                    raise ValueError("Nonmonotonic source time")
                if (
                    fps
                    and abs(
                        (source_time - self.last_time) - (frame - self.last_frame) / fps
                    )
                    > 1e-6
                ):
                    raise ValueError("Source frame/time mismatch")
        self.last_frame, self.last_time = frame, source_time
        return {
            "source_frame": frame,
            "source_time_s": source_time,
            "frame_rate_hz": fps,
            "wall_arrival_s": time.time(),
            "status": "observed" if source_time is not None else "unknown",
        }


def feedback_timing(event, target, *, user_id, run_id, now_s):
    def result(status, reason=""):
        return {"status": status, "reason": reason}

    observed = event.get("observed_at_time_s")
    arrived = event.get("arrived_at_time_s")
    if (
        not all(finite(t) and t >= 0 for t in (observed, arrived, now_s))
        or observed > arrived
    ):
        return result("rejected", "invalid_time_order")
    if event.get("user_id") != user_id:
        return result("rejected", "wrong_user")
    if event.get("source") != "controlled_simulation":
        return result("rejected", "unsupported_source")
    if arrived > now_s:
        return result("pending", "not_arrived")
    if not target:
        return result("rejected", "target_unavailable")
    if target.get("run_id") != run_id or target.get("user_id") != user_id:
        return result("rejected", "wrong_target_owner")
    decision_time = target.get("source_time_s")
    if not finite(decision_time) or decision_time > observed:
        return result("rejected", "feedback_precedes_decision")
    if event.get("kind") == "behavior_comparison":
        end = target.get("window_end_time_s")
        if not finite(end) or end > observed:
            return result("rejected", "behavior_window_not_ended")
    if event.get("scope") == "temporary":
        expiry = event.get("expires_at_time_s")
        if not finite(expiry) or not arrived < expiry <= arrived + 60:
            return result("rejected", "invalid_ttl")
        return result("active" if now_s < expiry else "expired")
    return result("arrived")


def load_feedback_schedule(path):
    if not path:
        return {}
    grouped = {}
    seen = set()
    with open(path, encoding="utf-8") as stream:
        for line in stream:
            row = json.loads(line)
            event = row.get("feedback")
            index = row.get("event_index")
            if (
                set(row) != {"event_index", "feedback"}
                or type(index) is not int
                or index < 0
                or not isinstance(event, dict)
                or set(event) != FEEDBACK_FIELDS
            ):
                raise ValueError("Unsupported feedback envelope/fields")
            if event["schema_version"] != SCHEMA_VERSION or any(
                not isinstance(event[k], str) or not event[k]
                for k in ("feedback_id", "user_id", "target_decision_id")
            ):
                raise ValueError("Unsupported feedback identity/version")
            if event["source"] not in {"controlled_simulation", "model_inference"}:
                raise ValueError("Unsupported feedback source")
            if any(
                not finite(event[k]) or event[k] < 0
                for k in ("observed_at_time_s", "arrived_at_time_s")
            ):
                raise ValueError("Invalid feedback time")
            if event["kind"] not in {
                "explicit_preference",
                "behavior_comparison",
                "environment_notice",
            } or event["scope"] not in {
                "persistent",
                "temporary",
                "environment",
                "uncertain",
            }:
                raise ValueError("Invalid feedback kind/scope")
            if (
                event["dimension"] not in DIMENSIONS | {None}
                or type(event["direction"]) is not int
                or event["direction"] not in (-1, 0, 1)
                or not isinstance(event["raw_text"], str)
            ):
                raise ValueError("Invalid feedback value")
            if (
                event["scope"] in {"persistent", "temporary"}
                and event["dimension"] is None
            ):
                raise ValueError("Feedback dimension missing")
            if event["kind"] == "environment_notice" and (
                event["scope"] != "environment" or event["direction"] != 0
            ):
                raise ValueError("Environment notice cannot be preference evidence")
            if event["scope"] != "temporary" and event["expires_at_time_s"] is not None:
                raise ValueError("Expiry outside temporary scope")
            if event["scope"] == "temporary" and (
                not finite(event["expires_at_time_s"])
                or not event["arrived_at_time_s"]
                < event["expires_at_time_s"]
                <= event["arrived_at_time_s"] + 60
            ):
                raise ValueError("Invalid temporary expiry")
            key = (event["user_id"], event["feedback_id"])
            if key in seen:
                raise ValueError(
                    "Repeated feedback identity in input schedule; reconcile explicitly"
                )
            seen.add(key)
            grouped.setdefault(index, []).append(event)
            if len(seen) > 10000:
                raise ValueError("Feedback schedule exceeds bounded run")
    return grouped


class TemporalInputGate:
    def __init__(self, events, *, user_id, run_id):
        self.pending = sorted(
            events, key=lambda e: (e["arrived_at_time_s"], e["feedback_id"])
        )
        self.user_id = user_id
        self.run_id = run_id
        self.targets = OrderedDict()
        self.intents = {}
        self.arrived = OrderedDict()

    def record_decision(self, decision_id, source_time_s):
        self.targets[decision_id] = {
            "user_id": self.user_id,
            "run_id": self.run_id,
            "source_time_s": source_time_s,
            "window_end_time_s": (
                source_time_s + 3 if source_time_s is not None else None
            ),
        }
        while len(self.targets) > 64:
            self.targets.popitem(last=False)

    def advance(self, clock):
        now = clock["source_time_s"]
        if (self.pending or self.intents) and now is None:
            raise ValueError("Timed feedback needs reliable source time")
        audit = []
        while self.pending and self.pending[0]["arrived_at_time_s"] <= now:
            event = self.pending.pop(0)
            status = feedback_timing(
                event,
                self.targets.get(event["target_decision_id"]),
                user_id=self.user_id,
                run_id=self.run_id,
                now_s=now,
            )
            audit.append({"feedback_id": event["feedback_id"], **status})
            if status["status"] == "active":
                key = event["dimension"]
                self.intents[key] = event
            elif status["status"] == "arrived":
                self.arrived[event["feedback_id"]] = event
                same = [
                    key
                    for key, e in self.arrived.items()
                    if e["dimension"] == event["dimension"]
                ]
                if len(same) > 32:
                    removed = same[0]
                    del self.arrived[removed]
                    audit.append(
                        {
                            "feedback_id": removed,
                            "status": "expired_not_delivered",
                            "reason": "visibility_buffer_bound",
                        }
                    )
        expired = [
            k
            for k, e in self.intents.items()
            if now is not None and now >= e["expires_at_time_s"]
        ]
        for k in expired:
            audit.append(
                {
                    "feedback_id": self.intents[k]["feedback_id"],
                    "status": "expired",
                    "reason": "ttl_boundary",
                }
            )
            del self.intents[k]
        active = list(self.intents.values())
        arrived = list(self.arrived.values())
        visible = [*arrived, *active]
        return {
            "arrived_feedback": arrived,
            "active_intents": active,
            "audit": audit,
            "feedback_text": (
                json.dumps(
                    {"source": "controlled_simulation", "feedback": visible},
                    ensure_ascii=False,
                )
                if visible
                else ""
            ),
        }

    def mark_delivered(self, feedback_ids):
        """Inference visibility acknowledgement, never a learning/commit record."""
        for feedback_id in feedback_ids:
            self.arrived.pop(feedback_id, None)
