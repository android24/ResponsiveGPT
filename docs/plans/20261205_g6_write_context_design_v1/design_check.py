"""Validate a proposed allocation and interpret verified pair summaries. No runner or I/O on import."""
import hashlib
import json
import math
from itertools import product
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
PRIOR = ROOT / "docs/plans/20261205_g6_commit_permission_speed_v1/protocol.json"
POOL = ROOT / "docs/plans/20261108_g6_holdout_pool_v1/pool.json"
CELLS = set(product(("low", "high"), ("limited", "room")))
EXERCISE = {"EXPECTED_SPEED_DIRECTION", "NO_WRITE", "OTHER_COORDINATE", "WRONG_SPEED_DIRECTION"}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def validate(plan):
    require(plan["status"] == "DRAFT_NOT_AUTHORIZED" and plan["dispatch_argv"] is None, "not a draft")
    for path, digest in plan["basis"].items():
        require(hashlib.sha256((ROOT / path).read_bytes()).hexdigest() == digest, "changed source: " + path)
    prior = json.loads(PRIOR.read_text())
    design, comp, caps = (plan[k] for k in ("design", "comparison", "proposed_caps"))
    order = design["order"]
    require([r[0] for r in order] == [f"s{i:02}" for i in range(1, 9)], "slot identity")
    require({tuple(r[1:]) for r in order} == {(*cell, arm) for cell in CELLS for arm in ("allow","block")},
            "incomplete or duplicate factorial allocation")
    for a, b in zip(order[::2], order[1::2]):
        require(a[1:3] == b[1:3] and a[3] != b[3], "broken sequential pair")
    require([a[3] for a in order[::2]] == ["allow","block","allow","block"], "permission order")
    require(design["programs"] == ["constant","brake_recover","pulse"], "program drift")
    lead_bounds = json.loads(POOL.read_text())["initial_prior_bounds"]["lead_speed_mps"]
    low, high = design["public_speed_range_mps"]
    offsets = design["evaluation_lead_offset_mps"]
    require(low < high and offsets == {"limited": -2., "room": 2.} and
            lead_bounds[0] <= low + offsets["limited"] and high + offsets["room"] <= lead_bounds[1],
            "lead regime outside prior envelope or not prospective")
    step = prior["selection"]["speed_offset_mps"]
    require(design["goal_offset_mps"] == {"low": -step, "high": step}, "goal contrast drift")
    budget = prior["budget"]
    pairs = (("adaptation_frames","adaptation_frames_per_slot"), ("frozen_frames","frozen_frames_per_slot"),
             ("feedback_opportunities","feedback_opportunities_per_slot"), ("max_p2_replacements","p2_replaces_at_most"))
    require(all(comp[k] == budget[b] for k,b in pairs), "feedback or frame budget drift")
    require(comp["windows"] == prior["endpoint"]["intervals_seconds"] and comp["counts"] == prior["endpoint"]["required_frames"]
            and comp["window_weights"] == [0.5,0.5], "score drift")
    fields = {"local_attempts":"local_attempts_per_slot", "synthetic_tokens":"synthetic_tokens_per_slot",
              "wall_seconds":"supervisor_wall_seconds_per_slot"}
    require(all(caps["per_slot"][k] == budget[b] and caps["batch"][k] == len(order)*budget[b] for k,b in fields.items())
            and caps["batch"]["slots"] == len(order) and caps["batch"]["frames"] == len(order)*(
                comp["adaptation_frames"] + comp["frozen_frames"]), "aggregate budget")
    require(all(caps[k] == budget[k] for k in ("parallel_slots","cloud_calls","paid_tokens","retries","replacement_units")),
            "execution scope")


def describe(cells):
    """Consume old score.pair outputs after external integrity/exposure checks; no estimates from raw frames."""
    require(set(cells) == CELLS, "retain all enrolled cells; use None for unavailable")
    observed, counterexamples = {}, []
    for key, pair in sorted(cells.items()):
        if pair is None:
            continue
        require(pair["exercise"] in EXERCISE, "unknown exercise status")
        d = pair["delta"]
        if d is None:
            continue
        require(type(d) in (float, int) and math.isfinite(d), "nonfinite contrast")
        require(pair["exercise"] != "NO_WRITE" or d == 0, "unexplained no-write effect")
        observed[key] = d
        if d >= 0 or pair["exercise"] != "EXPECTED_SPEED_DIRECTION":
            counterexamples.append(key)
    m = {g: observed[g,"room"] - observed[g,"limited"] if (g,"room") in observed and (g,"limited") in observed
         else None for g in ("low","high")}
    return dict(joint="PREDICTION_NOT_MET" if counterexamples else "INCOMPLETE" if len(observed) < 4
                else "CONSISTENT_IN_FIXTURE", observed=len(observed), enrolled=4, modulation=m,
                counterexamples=counterexamples)


if __name__ == "__main__":
    validate(json.loads((HERE / "protocol.json").read_text()))
    print("DRAFT: 2 simulated targets x 2 exogenous frozen contexts x 2 permissions; no inputs selected or jobs started.")
