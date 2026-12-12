import math

import pytest

from scripts.audit_g6_dev04_criteria import paired_upper, safety


def row(i):
    episode, t = f"episode:{i // 300}", i / 5
    obs = {"user_id": "u", "source_frame": i, "source_time_s": t}
    return {"source_frame": i, "episode_id": episode, "execution": {
        "observation": obs, "outcome": {"user_id": "u", "episode_id": episode,
            "episode_time_s": (i % 300 + 1) / 5, "outcome_time_s": (i + 1) / 5,
            "observation": dict(obs), "collision": False},
        "risk": {"user_id": "u", "source_frame": i, "validity": "valid", "feasibility": "known_feasible"},
        "decision_result": {"user_id": "u", "decision_id": f"{episode}:frame:{i}",
                            "source_time_s": t, "compliance": "compliant"},
        "controller": {"intervention_reasons": []}}}


def test_early_event_not_lost_to_frozen_only_scoring():
    rows = [row(i) for i in range(900)]
    rows[0]["execution"]["decision_result"]["compliance"] = "violation"
    result = safety(rows, "u")
    assert result["positive_frames_by_episode"] == [1, 0, 0]
    assert result["event_interval"] == [1, 1]


@pytest.mark.parametrize("indices", [[], range(899), list(range(410)) + list(range(411, 900))])
def test_missing_frames_never_certify_zero(indices):
    assert safety(map(row, indices), "u")["event_interval"] == [0, 1]


@pytest.mark.parametrize(("component", "field", "value"), [
    ("decision_result", "compliance", "unknown"), ("outcome", "collision", 0),
    ("risk", "validity", "unknown")])
def test_complete_but_unqualified(component, field, value):
    rows = [row(i) for i in range(900)]
    rows[500]["execution"][component][field] = value
    assert safety(rows, "u")["event_interval"] == [0, 1]


def test_positive_collision_on_partial_run_with_unknown_risk():
    r = row(14)
    r["execution"]["outcome"]["collision"] = True
    r["execution"]["risk"]["validity"] = "unknown"
    assert safety([r], "u")["event_interval"] == [1, 1]


def test_projection_and_infeasibility_not_hard_events():
    rows = [row(i) for i in range(900)]
    rows[2]["execution"]["risk"]["feasibility"] = "known_infeasible"
    rows[2]["execution"]["controller"]["intervention_reasons"] = ["common_constraint_projection"]
    res = safety(rows, "u")
    assert res["event_interval"] == [0, 0]
    assert res["frames"]["intervention"] == res["frames"]["infeasible"] == 1


@pytest.mark.parametrize(("component", "field", "value"), [
    ("decision_result", "user_id", "other"), ("outcome", "episode_id", "episode:2"),
    ("observation", "source_time_s", 30), ("outcome", "outcome_time_s", 0)])
def test_broken_join_is_not_scoreable(component, field, value):
    r = row(0)
    r["execution"][component][field] = value
    with pytest.raises(ValueError, match="owner or clock"):
        safety([r], "u")


def test_duplicate_is_not_a_replacement_for_missing_frame():
    with pytest.raises(ValueError, match="duplicate"):
        safety([row(0), row(0)], "u")


def test_bonferroni_internal_tail_and_discordance_direction():
    a = 0.05 / 16
    assert math.isclose(paired_upper(256, 0, 0, a), 1 - a ** (1 / 256))
    assert paired_upper(256, 0, 13, a) > 0 >= paired_upper(256, 0, 14, a)
    assert paired_upper(256, 1, 0, a) > paired_upper(256, 0, 0, a)
    assert paired_upper(1, 1, 0, a) == 1
