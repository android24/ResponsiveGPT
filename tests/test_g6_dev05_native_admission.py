import ast
from copy import deepcopy
import os
import sys

import pytest

from scripts import check_g6_dev05_native_admission as check


@pytest.fixture(scope="module")
def observed():
    # Source inspection is allowed; entering any of these functions is not.
    operations = (check.entry.prepare, check.entry.authorize, check.entry.execute_slot, check.entry.execute_batch,
                  check.entry.check_readiness, check.runtime.model_components, check.runtime.build_session,
                  check.runtime.G6SlowProcess.entry, check.native.validate_authorization,
                  check.review.frozen.slot_report)
    forbidden = {f.__code__ for f in operations}
    def trace(frame, event, arg):
        if event == "call" and frame.f_code in forbidden:
            pytest.fail("entered live or scoring path: " + frame.f_code.co_name)
    previous = sys.getprofile()
    sys.setprofile(trace)
    try:
        return check.report()
    finally:
        sys.setprofile(previous)


def test_frozen_positions_explain_gaps_without_executing(observed):
    rows = observed["positions"]
    assert observed["decision"] == "HOLD_NO_DISPATCH" and not observed["dispatchable"]
    assert observed["research_slots"] == observed["model_calls"] == observed["new_qualified_pairs"] == 0
    assert len(set(r["binding_sha256"] for r in rows)) == len(rows) == 10
    assert observed["gap_counts"]["dedicated_r4_writer"] == 2
    assert len(observed["gap_counts"]) == 11
    for row in rows:
        a, e = row["observed"], row["expected"]
        assert set(row["gaps"]) == {k for k in a if a[k] != e[k]}
        assert not a["scope_listed"]
        assert a["native_frozen_summary"] == "responsivegpt.evaluation.staged_preference.score_frozen_phase"
        assert e["native_frozen_summary"] == "scripts.report_g6_frozen_preference.slot_report"
        assert not a["reserved_spend_guard"] and not a["pilot_usd_cap_bound"]
        assert (a["attempts"], a["ledger_tokens"], a["wall_s"]) == (600, 2_000_000, 1800)
        assert (a["mode"], a["rule"]) == (e["mode"], e["rule"])
        assert ("dedicated_r4_writer" in row["gaps"]) == (row["arm"] == "full")


@pytest.mark.parametrize("scope,window,transport,tech,usd", [
    (check.native.technical.SCOPE, True, True, True, True),
    (check.native.presend.SCOPE, False, True, False, True),
    (check.review.writer.SCOPE, True, False, False, False),
    ("PUBLIC_SIMULATED_G6_DEVELOPMENT_NOT_G7", False, False, False, False),
])
def test_scoped_native_branches_are_not_interchangeable(scope, window, transport, tech, usd):
    route = check.native_route(scope)
    assert route["scope_listed"]
    assert route["runner"].endswith(".WindowCloudDevelopmentRunner") is window
    for role in ("fast_transport", "slow_transport"):
        assert route[role].endswith(".PreSendCandidateModel") is transport
    assert route["slot_technical_gate"] is tech
    assert route["reserved_spend_guard"] is usd


@pytest.fixture(scope="module")
def catalog():
    return (check.review.load(*check.READINESS)["positions"], check.spec.Resolver(), check.review.sealed_units(),
            {p["arm"]: p for p in check.review.load(*check.review.INPUTS["fairness"])["arms"]})


@pytest.mark.parametrize("fault", ["legacy_id", "order", "duplicate", "public_hash", "public_payload",
                                  "arm_policy", "borrowed_scope", "hidden_target", "invalid_ordinal"])
def test_rejects_changed_public_inputs(catalog, fault):
    original, resolver, units, policy = catalog
    rows, public = deepcopy(original), deepcopy(units)
    if fault == "legacy_id": rows[0]["unit"] = check.native.second.UNIT
    if fault == "order": rows[0], rows[1] = rows[1], rows[0]
    if fault == "duplicate": rows[-1] = rows[-2]
    if fault == "public_hash": rows[0]["public_input_sha256"] = "bad"
    if fault == "public_payload": public[rows[0]["unit"]][0]["programs"].reverse()
    if fault == "arm_policy": rows[0]["arm_policy_sha256"] = rows[1]["arm_policy_sha256"]
    if fault == "borrowed_scope": rows[0]["scope"] = check.native.technical.SCOPE
    if fault == "hidden_target": rows[0]["targets"] = {}
    if fault == "invalid_ordinal": rows[0]["position"] = True
    with pytest.raises(ValueError):
        check.verify_positions(rows, resolver, public, policy)


@pytest.mark.parametrize("field,value", [
    ("native_frozen_summary", "foreign.module.slot_report"), ("reserved_spend_guard", False),
    ("pilot_usd_cap_bound", 1), ("slow_transport", "scripts.foreign.PreSendCandidateModel"),
])
def test_rejects_cross_wiring_even_with_other_checks_positive(observed, field, value):
    expected = observed["positions"][0]["expected"]
    assert check.differences(expected, dict(expected, **{field:value})) == [field]


def test_unreviewed_condition_or_missing_budget_field_is_not_a_pass():
    with pytest.raises(ValueError, match="unreviewed scope"):
        check.scope_value(ast.parse("arbitrary()", mode="eval").body, "test")
    with pytest.raises(ValueError, match="missing comparison"):
        check.differences({"reserved_spend_guard": True}, {})


@pytest.mark.parametrize("event,args", [
    ("open", ("owner/hidden-targets.json", "r", os.O_RDONLY)),
    ("open", ("runs/x/evaluation/targets.json", "r", os.O_RDONLY)),
    ("open", ("local.out", "w", os.O_CREAT)), ("open", (".env", "r", os.O_RDONLY)),
    ("sqlite3.connect", ("requests.sqlite",)), ("socket.connect", ()), ("subprocess.Popen", ()),
    ("os.rename", ("a","b")),
])
def test_guard_forbids_private_reads_and_side_effects(event,args):
    with pytest.raises(PermissionError):
        check.guard(event,args)
