"""Offline single-opportunity SC1 adapter. No evaluator, model or writer port."""
from dataclasses import dataclass, replace
from math import fsum

from ..domain.feedback import FeedbackEvent
from ..domain.preference_state import PARAMETERS, content_hash, identifier, number
from .effective_snapshot import EffectiveSnapshot
from .execution_service import ExecutionService
from .g6_window_candidate import METHOD as R4_METHOD
from .longitudinal_risk import controller, local_contrasts

HEADWAY = "following_margin_s"
SPEED = "progress_speed_mps"
WINDOW = 15
ARRIVAL = WINDOW + 1  # W0: window closes at 15/5; delivery is one source frame later.
FIRST = "episode:0:frame:0"
FLOOR = .01


@dataclass(frozen=True)
class Binding:
    run_id: str
    user_id: str
    episode_id: str
    leader_id: str
    context_group_id: str
    profile_version: int
    profile_hash: str

    def matches(self, env, snapshot):
        return (all(identifier(k) for k in (self.run_id, self.leader_id)) and
                self.user_id == env.user_id == snapshot.user_id and self.episode_id == env.episode_id and
                self.context_group_id == env.context_group_id == snapshot.context_group_id and
                self.profile_version == snapshot.profile_version and self.profile_hash == snapshot.profile_hash)


@dataclass(frozen=True)
class RoadSample:
    action_frame: int
    after_gap_m: float
    after_speed_mps: float


def public_samples(rows, binding):
    """Journal projection outside the road-direction function. Missing is not zero."""
    samples = []
    for i, row in enumerate(rows):
        out = row.get("outcome")
        if out is None or row["risk"]["validity"] != "valid":
            return ()
        snap = EffectiveSnapshot.from_dict(row["effective_snapshot"])
        obs = out["observation"]
        if (i >= WINDOW or obs["source_frame"] != i or snap.source_time_s != i/5
                or obs["source_time_s"] != i/5 or out["outcome_time_s"] != (i+1)/5
                or snap.user_id != binding.user_id or obs["user_id"] != binding.user_id
                or out["user_id"] != binding.user_id or out["episode_id"] != binding.episode_id
                or (snap.context_group_id, snap.profile_version, snap.profile_hash) !=
                (binding.context_group_id, binding.profile_version, binding.profile_hash)):
            raise ValueError("unbound road source window")
        after = out["after"]
        if not all(number(after.get(k)) for k in ("lead_x_m", "ego_x_m", "ego_speed_mps")):
            return ()
        samples.append(RoadSample(i, after["lead_x_m"]-after["ego_x_m"], after["ego_speed_mps"]))
    return tuple(samples) if len(samples) == WINDOW else ()


def road_direction(coordinate, initial_setting, samples):
    """Allowlist: no IDs, user feedback, qualification mask or evaluator fields."""
    if coordinate not in (HEADWAY, SPEED) or not number(initial_setting):
        raise ValueError("invalid public coordinate")
    if len(samples) != WINDOW:
        return 0
    observed = []
    for frame, s in enumerate(samples):
        if (type(s) is not RoadSample or type(s.action_frame) is not int or s.action_frame != frame
                or not number(s.after_speed_mps) or not number(s.after_gap_m)
                or not 0 <= s.after_speed_mps <= 30 or (coordinate == HEADWAY and s.after_speed_mps <= 1)):
            return 0
        observed.append(s.after_gap_m / s.after_speed_mps if coordinate == HEADWAY else s.after_speed_mps)
    residual = initial_setting - fsum(observed) / WINDOW
    return 1 if residual > 1e-9 else -1 if residual < -1e-9 else 0


class OfflineSC1:
    """One fresh instance per run. Only unmodified native checked actions enter execute."""
    def __init__(self, arm, coordinate, binding, initial_setting):
        if arm not in ("A", "B", "C") or coordinate not in (HEADWAY, SPEED):
            raise ValueError("invalid SC1 arm or coordinate")
        low, high, _, _ = PARAMETERS[coordinate]
        if not number(initial_setting) or not low <= initial_setting <= high:
            raise ValueError("invalid public initial setting")
        self.arm, self.coordinate, self.binding, self.initial = arm, coordinate, binding, initial_setting
        self.last_frame, self.used, self.direction = -1, False, 0
        self.source, self.reason = None, "no_opportunity"
        self.event_digest = None

    def _open(self, arm, frame, binding):
        if arm != self.arm:
            raise ValueError("wrong arm input port")
        if self.used or frame != ARRIVAL or self.last_frame != frame - 1:
            return False
        self.used = True
        if binding != self.binding:
            self.reason = "source_binding_mismatch"
            return False
        return True

    def offer_road(self, frame, binding, samples):
        if self._open("C", frame, binding):
            self.direction = road_direction(self.coordinate, self.initial, samples)
            self.source, self.reason = "public_window:0", "road_direction" if self.direction else "no_road_direction"

    def offer_personal(self, frame, binding, event, *, inputs, receipt):
        """Use the native R4 window attestation, not a caller's 'qualified' bit."""
        if (self.arm == "B" and binding == self.binding and self.event_digest and event
                and event.get("feedback_id") == self.source and content_hash(event) != self.event_digest):
            self.revoke("conflicting_source")
            raise ValueError("conflicting replay of qualified feedback")
        if not self._open("B", frame, binding):
            return
        self.reason = "no_qualified_p1"
        if event is None or inputs is None or receipt is None:
            return
        e = FeedbackEvent.parse(event)
        if not (e.feedback_id == "P1:" + FIRST and e.target_decision_id == FIRST and
                e.user_id == binding.user_id and e.source == "controlled_simulation" and
                e.kind == "behavior_comparison" and e.scope == "persistent" and
                e.observed_at_time_s == WINDOW/5 and e.arrived_at_time_s == ARRIVAL/5 and
                e.dimension == self.coordinate and e.direction != 0):
            return
        if (receipt["method_hash"] != R4_METHOD or receipt["input_hash"] != content_hash(inputs)
                or receipt["result_hash"] != content_hash(receipt["result"])
                or inputs["feedback"] != event):
            raise ValueError("R4 qualification integrity mismatch")
        if receipt["result"]["status"] != "informative":
            return
        r = receipt["result"]
        if (r["coordinate"], r["direction"], r["exact_frames"]) != (e.dimension, e.direction, WINDOW):
            raise ValueError("R4 qualification direction mismatch")
        c = inputs["capsule"]
        if not (inputs["owner"]["run_id"] == c["run_id"] == binding.run_id and c["user"] == binding.user_id
                and c["context"] == binding.context_group_id and c["episode"] == binding.episode_id
                and c["decision"] == FIRST and c["start"] == 0
                and c["persistent"]["version"] == binding.profile_version
                and c["persistent"]["content_hash"] == binding.profile_hash
                and [r["source_frame"] for r in inputs["window"]] == list(range(WINDOW))):
            raise ValueError("R4 qualification scope mismatch")
        self.direction, self.source, self.reason = e.direction, e.feedback_id, "qualified_p1"
        self.event_digest = e.content_hash

    def revoke(self, reason):
        self.used, self.direction, self.reason = True, 0, reason

    def observe_feedback(self, event, *, binding, frame):
        """Personal arm only. An arbiter can independently veto either arm at execution."""
        if self.arm != "B":
            raise ValueError("personal feedback is not a road input")
        e = FeedbackEvent.parse(event)
        if (self.direction and self.binding == binding and e.source == "controlled_simulation"
                and e.user_id == binding.user_id and e.dimension == self.coordinate
                and e.kind in ("explicit_preference", "behavior_comparison")
                and e.observed_at_time_s <= e.arrived_at_time_s <= frame/5
                and e.direction != self.direction):
            self.revoke("personal_feedback_veto")

    def execute(self, env, checked, *, binding, frozen, veto):
        """Consume a current base check once. Never accept a cached SC1 control view."""
        obs = env.observation()
        frame = obs["source_frame"]
        base = EffectiveSnapshot.from_dict(checked["effective_snapshot"])
        if ("sc1" in checked or any(r.startswith("sc1:") for r in base.composition_reasons)
                or checked["bias_mps2"] != 0 or
                base.source_time_s != frame/5 or checked["decision_result"]["snapshot_hash"] != base.effective_hash):
            raise ValueError("not a current offline zero-bias base check")
        if type(frozen) is not bool or type(veto) is not bool:
            raise ValueError("missing arbiter state")
        if frame <= self.last_frame:
            raise ValueError("out-of-order SC1 execution")
        if frame != self.last_frame + 1:
            self.revoke("restart_or_gap")
        self.last_frame = frame
        if self.direction:
            if frozen or veto or binding != self.binding or not binding.matches(env, base):
                self.revoke("frozen_or_veto" if frozen or veto else "scope_changed")
            elif not ARRIVAL <= frame < ARRIVAL + WINDOW:
                self.revoke("expired")
            elif checked["risk"]["risk_level"] != "low" or checked["risk"]["feasibility"] != "known_feasible":
                self.revoke("unsafe_base")
        delta = 0.
        execution = checked
        if self.direction:
            if obs != checked["observation"]:
                raise ValueError("observation changed before SC1 control")
            dim = self.coordinate
            values = base.values
            baseline = controller(obs, values, bias=0.)
            if (baseline != checked["controller"] or baseline["risk"] != checked["risk"] or
                    baseline["final_accel_mps2"] != checked["decision_result"]["final_accel_mps2"]):
                raise ValueError("modified base controller")
            contrast = local_contrasts(obs, values, bias=0.)[dim]
            low, high, _, step = PARAMETERS[dim]
            trial = min(high, max(low, values[dim] + self.direction * step))
            values[dim] = trial
            candidate = controller(obs, values, bias=0.)
            change = candidate["final_accel_mps2"] - baseline["final_accel_mps2"]
            signed = self.direction * change * (-1 if dim == HEADWAY else 1)
            if (contrast is None or contrast < FLOOR or signed < FLOOR or
                    candidate["risk"]["risk_level"] != "low" or candidate["intervention_reasons"]):
                self.revoke("no_safe_directional_contrast")
            else:
                delta = trial - base.values[dim]
                view = replace(base, coordinates=tuple(values.items()),
                               composition_reasons=(*base.composition_reasons, "sc1:"+self.arm+":"+self.source))
                result = dict(checked["decision_result"], snapshot_hash=view.effective_hash,
                              candidate_accel_mps2=candidate["candidate_accel_mps2"],
                              final_accel_mps2=candidate["final_accel_mps2"])
                execution = dict(checked, effective_snapshot=view.to_dict(), decision_result=result,
                                 controller=candidate, risk=candidate["risk"])
        # Native execute rechecks the selected view against the same state before env.step.
        row = ExecutionService().execute(env, execution)
        row["sc1"] = dict(arm=self.arm, coordinate=self.coordinate, offset=delta, source=self.source,
                          reason=self.reason, start=ARRIVAL, end_exclusive=ARRIVAL+WINDOW,
                          evidence_digest=self.event_digest, base_decision=checked["decision_result"],
                          base_snapshot=checked["effective_snapshot"], control_hash=execution["effective_snapshot"]["effective_hash"],
                          base_accel_mps2=checked["decision_result"]["final_accel_mps2"])
        return row
