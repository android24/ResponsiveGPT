import hashlib
import math

import pytest

from scripts.check_g6_dev05_pilot_design import ARMS, audit, check_group_shape, descriptive_sd, stop_case


ORDER = [*ARMS, "full"]


@pytest.fixture
def groups():
    # Opaque test labels only; no simulated user or initial condition is generated.
    tag = lambda x: hashlib.sha256(x.encode()).hexdigest()
    return [(tag(unit), [tag(unit+s) for s in "abc"]) for unit in ("fixture-x","fixture-y")]


def test_distinct_groups_without_real_draws(groups):
    check_group_shape(groups, set(), set())
    with pytest.raises(ValueError, match="duplicate"):
        check_group_shape([groups[0], groups[0]], set(), set())


def test_unseen_names_cannot_hide_shared_context(groups):
    groups[1][1][2] = groups[0][1][2]
    with pytest.raises(ValueError, match="duplicate"):
        check_group_shape(groups, set(), set())


@pytest.mark.parametrize("target", [True, False])
def test_reject_either_kind_of_exposure(groups, target):
    targets = {groups[1][0]} if target else set()
    contexts = set() if target else {groups[0][1][0]}
    with pytest.raises(ValueError, match="overlap"):
        check_group_shape(groups, targets, contexts)


@pytest.mark.parametrize("stop", range(11))
def test_fixed_denominators_for_all_stop_positions(stop):
    case = stop_case(ORDER, stop)
    assert case["completed"] + case["incomplete"] + case["never_started"] == 10
    assert case["declared_pairs_per_control"] == 2
    assert set(case["qualified_pairs"].values()) == {int(stop > 5)}
    assert not any(case["descriptive_sd_computable"].values())


def test_completed_slots_can_still_lack_qualified_scores():
    case = stop_case(ORDER, None, [(1, "fixed_profile")])
    assert case["completed"] == 10 and case["never_started"] == 0
    assert case["qualified_pairs"] == {a:(1 if a == "fixed_profile" else 2) for a in ARMS}
    assert not any(stop_case(ORDER, None, [(2, "full")])["descriptive_sd_computable"].values())
    assert all(stop_case(ORDER, None)["descriptive_sd_computable"].values())
    with pytest.raises(ValueError):
        stop_case(ORDER, 2, [(2, "full")])


def test_two_point_sd_not_zero_filling_or_inference():
    assert descriptive_sd([None,0.5]) is None
    assert descriptive_sd([0,0]) == 0
    assert descriptive_sd([-0.1,0.1]) == pytest.approx(0.2/math.sqrt(2))
    for invalid in ([0.1], [0, float("nan")], [True, False]):
        with pytest.raises(ValueError):
            descriptive_sd(invalid)


def test_no_promotion_or_runtime_permission():
    result = audit()
    assert result["native_plan_rejected"] and not result["g7_allowed"]
    assert result["formal_N"] is None
    assert result["draws"] == result["candidate_groups_evaluated"] == result["model_calls"] == 0
    positions = result["scheduled_positions_only"]
    assert positions == [{"unit_ordinal":u, "arm":a} for u in (1,2) for a in ORDER]
    assert result["resource_caps_not_permission"]["entire_pilot"] == {
        "attempts":6000, "budget_tokens":20000000, "wall_s":18000}
