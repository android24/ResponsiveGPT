import json
import math

import pytest

from scripts.check_g6_dev04_policy import PIN, POLICY, audit, contrast, sealed, verdict


P = json.loads(sealed(POLICY, PIN))


def arm(loss=(0, 0), event=(0, 0)):
    return {"loss": loss, "event": event}


@pytest.mark.parametrize("pref,safe,expected", [
    (-0.04, 0, ("SUPPORTED", "SUPPORTED", "SUPPORTED")),
    (-0.035, 0, ("INCONCLUSIVE", "SUPPORTED", "INCONCLUSIVE")),
    (-0.04, 1e-12, ("SUPPORTED", "INCONCLUSIVE", "INCONCLUSIVE")),
    (None, None, ("INCONCLUSIVE", "INCONCLUSIVE", "INCONCLUSIVE")),
])
def test_separate_boundaries(pref, safe, expected):
    v = verdict(pref, safe, P)
    assert (v["preference"], v["safety"], v["joint"]) == expected


def test_declared_failures_widen_rather_than_disappear():
    f = {1: arm((0, 0.5), (0, 1)), 2: arm()}
    c = {1: arm((0.1, 0.2)), 2: arm((0.2, 0.2), (1, 1))}
    r = contrast(P, [1, 2], f, c, iid=True, t_justified=True)
    assert r["identification_not_ci"] == pytest.approx([-0.2, 0.1])
    assert r["certain_control_only"] == r["possible_full_only"] == 1
    assert r["preference_upper"] > r["identification_not_ci"][1]
    with pytest.raises(ValueError, match="denominator"):
        contrast(P, [1, 2], f, {2: c[2]})
    with pytest.raises(ValueError, match="denominator"):
        contrast(P, [1, 2, 2], f, c)


def test_no_sampling_evidence_no_populational_bound():
    units = [1, 2]
    f, c = {1: arm(), 2: arm()}, {1: arm((0.1, 0.1)), 2: arm((0.2, 0.2))}
    both = contrast(P, units, f, c, t_justified=True)
    assert both["identification_not_ci"] is not None
    assert both["preference_upper"] is both["safety_upper"] is None
    only_safe = contrast(P, units, f, c, iid=True)
    assert only_safe["preference_upper"] is None and only_safe["safety_upper"] > 0


def test_one_or_degenerate_pair_sd_not_precision():
    for n in (1, 3):
        units = range(n)
        r = contrast(P, units, dict.fromkeys(units, arm()), dict.fromkeys(units, arm((1, 1))),
                     iid=True, t_justified=True)
        assert r["preference_upper"] is None


def test_unusable_endpoint_does_not_become_unknown_negative_or_drop_unit():
    f, c = {1: arm(None, None), 2: arm()}, {1: arm(), 2: arm()}
    r = contrast(P, [1, 2], f, c, iid=True, t_justified=True)
    assert r["declared"] == 2 and r["safety_bounded"] == r["preference_bounded"] == 1
    assert r["preference_upper"] is r["safety_upper"] is None
    with pytest.raises(ValueError):
        contrast(P, [1], {1: arm((0, math.inf))}, {1: arm()})
    with pytest.raises(ValueError):
        verdict(float("nan"), 0, P)


def test_archived_design_no_authorization():
    r = audit()
    bounds = r["upper_at_0_13_14_control_only_full_only_zero"]
    assert bounds["0"] == pytest.approx(0.022280543)
    assert bounds["13"] > 0 >= bounds["14"]
    assert r["example_pass_probability_if_iid_p10_zero_p01_point02"] == pytest.approx(0.00075211687)
    assert r["formal_N"] is None and not r["formal_inference"] and r["model_calls"] == 0
