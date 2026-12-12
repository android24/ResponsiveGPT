import math

import pytest

from scripts.check_g6_dev05_feasibility import ARMS, audit, pair_counts, record, sd_limit, unit_id


@pytest.fixture(scope="module")
def result():
    return audit()


def test_count_independent_declared_targets_not_slots(result):
    cov = result["coverage_not_pooled_for_inference"]
    assert len(result["units_by_declared_target"]) == 4
    assert [len(cov[a]["qualified_target_ids"]) for a in ARMS] == [1, 0, 0, 0]
    assert [len(cov[a]["declared_target_ids"]) for a in ARMS] == [4, 2, 2, 2]
    assert all(v is None for v in result["paired_sd_by_control"].values())
    for a in ARMS:
        row = cov[a]
        assert set(row["declared_target_ids"]) == set(row["qualified_target_ids"] + row["missing_or_incomplete"])
        assert not set(row["declared_target_ids"]).intersection(row["not_declared"])


def test_supplement_not_new_target_or_retroactive_completion(result):
    old, new = result["unit2_original_then_supplement"]
    assert len(old) == 5 and len(new) == 4 and set(new).isdisjoint(old)
    assert list(old.values()).count("NOT_STARTED_BATCH_STOP") == 4
    assert list(new.values()).count("NOT_STARTED_BATCH_STOP") == 3
    assert result["units_by_declared_target"]["dev-cloud-r4-0002"]["full_history_direct"]["frames"] == 255


def test_qualified_requires_both_slots_not_one_window():
    arm = lambda q: {"qualified":q}
    cov = pair_counts({"x":{"full":arm(True),"a":arm(False)}, "y":{"full":arm(True)}}, ["a"])["a"]
    assert cov["missing_or_incomplete"] == ["x"] and cov["not_declared"] == ["y"]
    with pytest.raises(ValueError, match="qualified"):
        record({"status":"COMPLETED","frames":899}, True)


def test_mixed_identity_rejected():
    p = {"candidate":"r4", "slots":[{"unit_id":"x","arm":"full"},{"unit_id":"y","arm":"a"}]}
    with pytest.raises(ValueError):
        unit_id(p,"r4",["full","a"])
    p["slots"][1]["unit_id"] = "x"
    with pytest.raises(ValueError):
        unit_id(p,"legacy",["full","a"])


def test_precision_and_missingness_stress_not_formal_n(result):
    p = result["precision"]
    assert sd_limit(256,0.0175,0.00625) == pytest.approx(0.11130765)
    with pytest.raises(ValueError):
        sd_limit(1,0.0175,0.00625)
    assert p["design_grid"][256]["safety_upper_no_discordance"] == pytest.approx(1-0.003125**(1/256))
    s = p["pair1_historical_partial_stress_only"]
    assert math.isclose(s["width_contribution_at_capacity"],s["one_interval_width"]/256)
    assert s["min_n_for_width_alone"] == 3476 and s["width_contribution_at_capacity"] > 0.035
    assert result["formal_N"] is None and not result["g7_allowed"]


def test_caps_and_ledgers_separate_from_authorization(result):
    r = result["resources"]
    assert r["one_serial_five_arm_reference"] == dict(attempts=3000,budget_tokens=10000000,wall_s=9000)
    assert r["two_units_arithmetic_only"]["wall_s"] == 18000
    actual = r["real_two_arm_ledgers_separate"]["dev-cloud-r4-presend-pair-0001"]["fixed_profile"]
    assert actual["cloud_reserved"] == 11875 and actual["local_reserved"] > 0
    assert actual["ledger_tokens"] == actual["known_cloud"]+actual["cloud_reserved"]+actual["local_reserved"]
    assert r["monetary_budget_authorized"] is None and result["model_calls"] == result["new_units"] == 0
