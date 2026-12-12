from copy import deepcopy
import json
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from responsivegpt.application import g6_cloud_runtime as runtime, g6_window_cloud_runner as window
from responsivegpt.interface import g6_cloud_development as entry
from scripts import check_g6_dev05_native_routing_v2 as audit


routing, native = audit.routing, audit.review.native


@pytest.fixture(scope="module")
def catalog():
    return list(audit.inputs())


def test_all_bindings_and_cloud_config_refusals():
    report = audit.report()
    assert not report["dispatchable"]
    assert len(report["positions"]) == sum(r["cloud_config_rejected"] for r in report["positions"]) == 10


@pytest.mark.parametrize("i", range(10))
def test_selected_native_runner_installs_only_full(catalog, i, tmp_path, monkeypatch):
    expected, binding, slot = catalog[i]
    route = routing.select(routing.SCOPE, slot)
    cfg = audit.normalize(slot, binding)
    def inert_parent(self, root, config, targets):
        self.arm = config["g6_binding"]["native_route"]["arm"]
        self.root, self.study_sha256 = root, "fixture"
        self.owned = SimpleNamespace(run_id="fixture", identity_hash="fixture")
    monkeypatch.setattr(window.CloudDevelopmentRunner, "__init__", inert_parent)
    install = Mock()
    monkeypatch.setattr(window.candidate, "install", install)
    monkeypatch.setattr(window, "atomic_json", Mock())
    runner = route.runner_type()(tmp_path, cfg, None)
    assert runner.entry["effective_method"] == expected["effective_method"]
    assert install.call_count == int(slot["arm"] == "full")
    if install.called:
        install.assert_called_once_with(runner)


@pytest.mark.parametrize("fault", ["foreign_unit","borrowed_scope","suffix","arm","initial","eval","rule",
                                  "cap","model","frames","extra","two_users"])
def test_unknown_or_cross_wired_routes_fail(catalog, fault):
    _, binding, slot = deepcopy(catalog[0])
    p = slot["public_execution"]
    if fault == "foreign_unit": slot["unit_id"] = "dev05-other"
    if fault == "suffix": slot["slot_id"] += "x"
    if fault == "arm": slot["arm"] = "full"
    if fault == "initial": p["initial"]["gap_m"] += 1
    if fault == "eval": slot["evaluation_initial"]["gap_m"] += 1
    if fault == "rule": p["update_rule"] = "risk_conditioned"
    if fault == "cap": p["run_limits"]["max_tokens"] -= 1
    if fault == "model": binding["chat_model"] = "other"
    if fault == "frames": p["max_frames"] = 899
    if fault == "two_users": p["users"] = ["a","b"]
    if fault == "extra": slot["targets"] = {}
    with pytest.raises((PermissionError, ValueError)):
        if fault == "borrowed_scope":
            routing.select(native.technical.SCOPE, slot)
        else:
            audit.normalize(slot, binding)


@pytest.mark.parametrize("scope", [routing.SCOPE, "PUBLIC_SIMULATED_G6_DEVELOPMENT_NOT_G7"])
def test_borrowing_plan_scope_cannot_reach_files_or_authorization(catalog, tmp_path, scope):
    _, _, slot = catalog[0]
    # Invalid diagnostic with nonexistent member files, no targets or runnable contents.
    shape = dict.fromkeys(("binding","budgets","stop_policy","execution_path","source_sha256","split","split_sha256",
                           "holdout_manifest","exposure_index","exposure_index_sha256","targets","targets_sha256"))
    shape.update(scope=scope, schema_version=native.VERSION, status="PREPARED_NO_INFERENCE",
                 real_model_calls_authorized=False, slots=[{"unit_id":slot["unit_id"],"slot_id":"other"}])
    path = tmp_path/"invalid.json"
    path.write_text(json.dumps(shape))
    with pytest.raises(PermissionError, match="offline only"):
        native.validate_authorization(path, tmp_path/"authorization.json")
    assert list(tmp_path.iterdir()) == [path]


@pytest.mark.parametrize("role", ["fast","slow"])
def test_execution_boundaries_block_before_settings_or_preflight(catalog, monkeypatch, role):
    _, binding, slot = catalog[0]
    cfg = audit.normalize(slot, binding)
    for obj, key in [(runtime,"settings_for"),(entry,"slot_config"),(entry,"check_readiness")]:
        monkeypatch.setattr(obj,key,Mock(side_effect=AssertionError("reached side effect")))
    with pytest.raises(PermissionError, match="offline only"):
        entry.execute_slot("NO_PLAN","NO_AUTH",slot["slot_id"])
    with pytest.raises(PermissionError, match="offline only"):
        runtime.model_components(None,"invalid","invalid",cfg,role=role)
    monkeypatch.setattr(runtime, "validate_config", lambda *_: ({"scope":routing.SCOPE},slot))
    with pytest.raises(PermissionError, match="offline only"):
        runtime.model_components(None,"invalid","invalid",cfg,role=role)


def test_renaming_both_ids_does_not_release_sealed_context(catalog):
    _, _, slot = catalog[-1]
    disguised = dict(slot, unit_id="legacy", slot_id="legacy__full")
    with pytest.raises(PermissionError, match="contexts cannot enter"):
        routing.select(native.technical.SCOPE, disguised)


@pytest.mark.parametrize("scope,window_runner,presend", [
    (native.presend.SCOPE, False, True), (native.technical.SCOPE, True, True),
    (audit.review.writer.SCOPE, True, False), (native.second.SCOPE, True, False),
    (native.supplement.SCOPE, True, False), ("PUBLIC_SIMULATED_G6_DEVELOPMENT_NOT_G7", False, False)])
def test_legacy_role_and_runner_types(scope, window_runner, presend):
    route = routing.select(scope, {"arm":"full"})
    assert (route.runner_type() is window.WindowCloudDevelopmentRunner) == window_runner
    for role in ("fast","slow"):
        assert (route.model_type(role) is not runtime.DevelopmentChatModel) == presend
    with pytest.raises(ValueError):
        route.model_type("other")


def test_legacy_normalization_matches_sealed_configs():
    review = audit.review
    plan, pair = review.load(review.FIXTURE/"development-plan.json",
        "16f990abbfb5917c49aff85ae7fc6ad097a629e245597d01fa6d3a2d492a6f68"), review.load(*review.INPUTS["model_reference"])
    pair_dir = (review.ROOT / review.INPUTS["model_reference"][0]).parent
    for root, p in ((review.FIXTURE,plan),(pair_dir,pair)):
        for slot in p["slots"]:
            old = json.loads((root/"runs"/slot["slot_id"]/"config.json").read_bytes())
            g = old["g6_binding"]
            cfg = native.normalize_config(slot["public_execution"], binding=p["binding"], scope=p["scope"], slot=slot,
                **{k:g[k] for k in ("plan_path","plan_sha256","authorization_path","authorization_sha256","slot_id")})
            assert cfg == old


def test_disclosed_five_arms_still_construct_both_fixture_roles(tmp_path):
    from tests import g6_dev05_native_factory_fixture as fixture
    plan, slots = fixture.inputs()
    for arm, slot in slots.items():
        public = slot["public_execution"]
        stub = SimpleNamespace(fingerprint="inert:"+arm, mode=public["reasoning_mode"], rule=public["update_rule"])
        result = fixture.capture(tmp_path, slot, plan["binding"], plan["scope"], stub)
        assert result["peer_order"] == ["fast","slow"]
        for role in ("fast","slow"):
            r = result["roles"][role]
            assert r["arm"] == arm and r["constructor"] == "scripts.g6_presend_transport.PreSendCandidateModel"
            assert r["fallback_model"] is None and r["max_retries"] == 0
