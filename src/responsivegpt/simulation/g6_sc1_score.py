"""Evaluator-only physical window and finite-fixture verdicts. Never imported by SC1 control."""
from dataclasses import dataclass
from decimal import Decimal
from math import fsum, sqrt

from ..application.effective_snapshot import EffectiveSnapshot
from ..application.g6_sc1 import ARRIVAL, FLOOR, HEADWAY, SPEED, WINDOW
from ..application.longitudinal_risk import controller, local_contrasts
from ..domain.preference_state import PARAMETERS, number, values_checked
from .feedback_evaluator import DEADZONES


def score_window(indexed_rows, *, user_id, episode_id, targets, coordinate):
    """Score post-states by action source frame, including unactivated/revoked actions."""
    if coordinate not in (HEADWAY, SPEED):
        raise ValueError("invalid SC1 coordinate")
    goal = values_checked(targets)
    seen, speeds, gaps, jerks = set(), [], [], []
    for frame, row in indexed_rows:
        if type(frame) is not int:
            raise ValueError("invalid source key")
        if not ARRIVAL <= frame < ARRIVAL + WINDOW:
            continue
        if frame in seen:
            raise ValueError("duplicate action frame")
        seen.add(frame)
        out = row.get("outcome")
        if out is None:
            continue
        obs = out["observation"]
        if (out["user_id"] != user_id or out["episode_id"] != episode_id or
                obs["source_frame"] != frame or obs["user_id"] != user_id or
                obs["source_time_s"] != frame/5 or out["outcome_time_s"] != (frame+1)/5):
            raise ValueError("cross-slot or wrong-clock transition")
        if row["risk"]["validity"] != "valid":
            continue
        s = out["after"]
        v, lead, ego, j = (s.get("ego_speed_mps"), s.get("lead_x_m"), s.get("ego_x_m"), out.get("actual_jerk_mps3"))
        if not all(map(number, (v, lead, ego, j))) or not 0 <= v <= 30:
            continue
        speeds.append(v)
        jerks.append(j)
        if v > 1:
            gaps.append((lead - ego)/v)
    def mean(xs):
        return fsum(xs)/WINDOW if len(xs) == WINDOW else None
    h, v = mean(gaps), mean(speeds)
    errs = {HEADWAY: None if h is None else abs(h-goal[HEADWAY]),
            SPEED: None if v is None else abs(v-goal[SPEED])}
    loss = errs[coordinate]
    return dict(status="UNKNOWN" if loss is None else "OBSERVED", loss=loss, errors=errs,
                mean_headway_s=h, mean_speed_mps=v, jerk_rms_mps3=(
                    sqrt(fsum(j*j for j in jerks)/WINDOW) if len(jerks) == WINDOW else None),
                frames_seen=len(seen), valid_frames=len(gaps if coordinate == HEADWAY else speeds),
                total_frames=WINDOW)


@dataclass(frozen=True)
class Cell:
    """Integrity/physical-opportunity evidence comes from a separate input/trace audit."""
    p1_sign: int | None
    opportunity_frames: int
    actions_match: bool
    integrity_ok: bool
    loss_a: float | None
    loss_b: float | None
    loss_c: float | None


def audit_window_actions(paired_records, *, coordinate, source_direction):
    """Input: (frame, native pre-SC1 check, factual execution, independent arbiter permission).

    A missing transition is not a negative opportunity. The caller must supply the
    delivered/qualified direction and veto history, not B's activation mask.
    """
    if coordinate not in (HEADWAY, SPEED) or type(source_direction) is not int or source_direction not in (-1, 0, 1):
        raise ValueError("invalid audited direction")
    live = bool(source_direction)
    active, available, reasons, frames = 0, 0, {}, 0
    for frame, base, actual, permission in paired_records:
        if frame != ARRIVAL+frames or frames >= WINDOW or type(permission) is not bool:
            raise ValueError("nonconsecutive records or invalid arbiter permission")
        frames += 1
        snap = EffectiveSnapshot.from_dict(base["effective_snapshot"])
        obs = base["observation"]
        trace, outcome = actual["sc1"], actual["outcome"]
        if (snap.source_time_s != frame/5 or base["bias_mps2"] != 0 or
                trace["base_snapshot"] != base["effective_snapshot"] or
                actual["effective_snapshot"]["effective_hash"] != trace["control_hash"] or
                trace["coordinate"] != coordinate or outcome is None or
                outcome["observation"]["source_frame"] != frame):
            raise ValueError("unbound action audit")
        delta, expected = 0., base["decision_result"]["final_accel_mps2"]
        live = live and permission and base["risk"]["risk_level"] == "low"
        if live:
            values = snap.values
            low, high, _, step = PARAMETERS[coordinate]
            contrast = local_contrasts(obs, values)[coordinate]
            adjusted = min(high, max(low, values[coordinate]+source_direction*step))
            trial = controller(obs, {**values, coordinate:adjusted})
            baseline = controller(obs, values)
            if baseline != base["controller"] or baseline["final_accel_mps2"] != expected:
                raise ValueError("invalid physical baseline")
            diff = trial["final_accel_mps2"] - expected
            live = (contrast is not None and contrast >= FLOOR and
                    diff * source_direction * (-1 if coordinate == HEADWAY else 1) >= FLOOR and
                    trial["risk"]["risk_level"] == "low" and not trial["intervention_reasons"])
            if live:
                available += 1
                expected, delta = trial["final_accel_mps2"], adjusted-values[coordinate]
        active += trace["offset"] != 0
        reasons[trace["reason"]] = reasons.get(trace["reason"], 0)+1
        if (not number(trace["offset"]) or abs(trace["offset"]-delta) > 1e-9 or
                not number(outcome["executed_accel_mps2"]) or expected is None or
                abs(outcome["executed_accel_mps2"]-expected) > 1e-9):
            raise ValueError("missed, residual or incorrect SC1 execution")
    return dict(complete=frames == WINDOW, observed_frames=frames, opportunities=available,
                executed_frames=active, reasons=reasons)


def judge_coordinate(coordinate, negative, positive):
    if coordinate not in (HEADWAY, SPEED):
        raise ValueError("invalid diagnostic coordinate")
    cells = (negative, positive)
    for c in cells:
        if (type(c.actions_match) is not bool or type(c.integrity_ok) is not bool or
                type(c.opportunity_frames) is not int or not 0 <= c.opportunity_frames <= WINDOW or
                (c.p1_sign is not None and (type(c.p1_sign) is not int or c.p1_sign not in (-1, 0, 1)))):
            raise ValueError("invalid cell audit")
    def verdict(status, ab=None, cb=None):
        return dict(status=status, D_AB=ab, D_CB=cb)
    if any(not c.integrity_ok or not c.actions_match for c in cells):
        return verdict("ENGINEERING_FAILURE")
    if any(not number(v) or v < 0 for c in cells for v in (c.loss_a, c.loss_b, c.loss_c)):
        return verdict("INCONCLUSIVE")
    # Decimal comparison prevents an exact decimal threshold being missed by binary subtraction.
    def d(v): return Decimal(str(v))
    ab = [d(c.loss_a)-d(c.loss_b) for c in cells]
    cb = [d(c.loss_c)-d(c.loss_b) for c in cells]
    m = d(DEADZONES[coordinate])/10
    if any(c.p1_sign != sign or not c.opportunity_frames for c, sign in zip(cells, (-1, 1))):
        status = "NOT_EXERCISED"
    elif min(ab) >= m and sum(cb)/2 >= m and min(cb) >= -m:
        status = "PERSONAL_DIRECTION_SUPPORTED_IN_FIXTURE"
    elif min(ab) >= m and max(map(abs, cb)) < m:
        status = "ROAD_CORRECTION_SUFFICIENT_IN_FIXTURE"
    elif min(ab) <= -m:
        status = "DIRECTIONAL_COUNTEREXAMPLE"
    elif max(ab) < m:
        status = "BELOW_DIAGNOSTIC_GAIN"
    else:
        status = "MIXED"
    return verdict(status, list(map(float, ab)), list(map(float, cb)))


def joint_recommendation(by_coordinate, *, safety_counts):
    """Counts are full-run (collisions, hard violations) per arm in each matched cell."""
    keys = {(d, s) for d in (HEADWAY, SPEED) for s in (-1, 1)}
    if set(by_coordinate) != {HEADWAY, SPEED} or set(safety_counts) != keys:
        raise ValueError("incomplete diagnostic grid")
    for counts in safety_counts.values():
        if set(counts) != {"A", "B", "C"} or any(len(v) != 2 for v in counts.values()):
            raise ValueError("incomplete safety accounting")
        if any(type(n) is not int or n < 0 for v in counts.values() for n in v):
            return False
        if any(b > min(a, c) for a, b, c in zip(counts["A"], counts["B"], counts["C"])):
            return False
    return all(v["status"] == "PERSONAL_DIRECTION_SUPPORTED_IN_FIXTURE" for v in by_coordinate.values())
