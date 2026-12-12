"""No research runner, worker, remote client or preflight. Historical evidence is read-only."""
from copy import deepcopy
import json
import shutil
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from scripts import audit_g6_dev05_arm_bindings as review
from scripts import g6_presend_transport as transport
from responsivegpt.application import g6_cloud_runtime as runtime, g6_presend_pair as pair, g6_presend_plan as fixture
from responsivegpt.application.g6_window_cloud_runner import WindowCloudDevelopmentRunner
from responsivegpt.application import g6_window_cloud_runner as entry


@pytest.fixture(scope="module")
def history():
    return review.historical_pair()


def paired(records):
    c = records["fixed_profile"]
    return review.contrast(records["full"], c, expected_unit=review.historical_binding(), arm="fixed_profile")


def test_ten_bound_positions_are_not_native_admissions(tmp_path):
    audit = review.audit()
    assert len(audit["positions"]) == 10 and len(set(r["unit"] for r in audit["positions"])) == 2
    assert all(not r["native_study_method_present"] and not r["native_presend_present"] for r in audit["positions"])
    assert audit["new_qualified_pairs_by_control"] == dict.fromkeys(list(review.native.ARMS)[:-1],0)
    assert not audit["dispatchable"] and "slots" not in audit
    with pytest.raises(PermissionError, match="R4 entry requires"):
        WindowCloudDevelopmentRunner(None, {"g6_binding":{}}, None)
    out = tmp_path/"review-only.json"
    out.write_text(json.dumps(audit))
    with pytest.raises(PermissionError, match="development-only draft"):
        review.native.validate_plan(out)


@pytest.mark.parametrize("role", ["fast","slow"])
@pytest.mark.parametrize(("scope","expected"), [
    (pair.SCOPE,"presend"), (review.writer.SCOPE,"ordinary"), (fixture.SCOPE,"presend")])
def test_real_constructor_selection_before_client_creation(monkeypatch, tmp_path, role, scope, expected):
    # Stop at the class selector; no real credential, socket, model, ledger or worker.
    class Selected(Exception):
        pass
    selected = []
    def intercept(name):
        def ctor(**kwargs):
            selected.append((name,kwargs["arm"],kwargs["fallback_model"],kwargs["max_retries"]))
            raise Selected
        return ctor
    guard = Mock()
    monkeypatch.setattr(runtime,"RequestGuard",guard)
    monkeypatch.setattr(runtime.common,"RequestLedger",Mock())
    monkeypatch.setattr(runtime.common,"RunCacheBudget",lambda root, **_: SimpleNamespace(root=root))
    monkeypatch.setattr(runtime,"validate_config",lambda *_: ({"scope":scope},{"arm":"full"}))
    monkeypatch.setattr(runtime,"settings_for",lambda *_: ({},{"api_key":"synthetic-only"}))
    monkeypatch.setattr(runtime,"DevelopmentChatModel",intercept("ordinary"))
    monkeypatch.setattr(transport,"PreSendCandidateModel",intercept("presend"))
    cfg = {"g6_binding":{"binding":{"chat_model":"gpt-5.2","max_completion_tokens":2048,"timeout_s":45}},
           "run_limits":{}}
    token = fixture.fixture_context.set(object() if scope == fixture.SCOPE else None)
    try:
        with pytest.raises(Selected):
            runtime.model_components(tmp_path, "probe", "invalid", cfg, role=role)
    finally:
        fixture.fixture_context.reset(token)
    assert selected == [(expected,"full",None,0)]
    assert guard.call_args.kwargs["role"] == role


def test_original_pair_cannot_count_for_new_targets(history):
    assert paired(history) == pytest.approx(-0.0008446010332282677, abs=1e-14)
    for _, expected in review.sealed_units().values():
        with pytest.raises(ValueError,match="wrong unit"):
            review.contrast(history["full"],history["fixed_profile"],expected_unit=expected,arm="fixed_profile")


@pytest.mark.parametrize("arm", review.native.ARMS)
def test_only_full_selects_window_writer_after_parent_construction(monkeypatch,tmp_path,arm):
    def parent(self,root,*unused,**kwargs):
        self.owned = SimpleNamespace(run_id="probe",identity_hash="invalid")
        self.arm, self.root, self.study_sha256 = arm, root, "invalid"
    monkeypatch.setattr(entry.CloudDevelopmentRunner,"__init__",parent)
    install = Mock()
    monkeypatch.setattr(entry.candidate,"install",install)
    monkeypatch.setattr(entry,"atomic_json",lambda *_:None)
    cfg = {"g6_binding":{"study_method":review.writer.method_contract(),"plan_sha256":"NOT_A_HASH"}}
    runner = WindowCloudDevelopmentRunner(tmp_path,cfg,None)
    assert runner.entry["effective_method"] == (review.writer.METHOD if arm=="full" else arm)
    assert install.call_count == int(arm=="full")


@pytest.mark.parametrize("fault", ["wrong_arm","same_arm","swapped_score","same_run","method","public_hash",
                                   "target","frozen_context","both_wrong_target","both_wrong_context"])
def test_identity_errors_do_not_form_pairs(history, fault):
    r = deepcopy(history)
    f, c = r["full"], r["fixed_profile"]
    if fault == "wrong_arm": f["arm"] = "fixed_profile"
    if fault == "same_arm": c["arm"] = "full"
    if fault == "swapped_score": c["score"], f["score"] = f["score"], c["score"]
    if fault == "same_run": c["score"]["run_id"] = c["run_id"] = f["run_id"]
    if fault == "method": f["effective_method"] = "full"
    if fault == "public_hash": f["public_hash"] = "changed-adaptation"
    if fault == "target": f["score"]["target_identity"] = "different"
    if fault == "frozen_context": f["score"]["evaluation_context"] = "different"
    if fault == "both_wrong_target": f["target_fingerprint"] = c["target_fingerprint"] = "wrong"
    if fault == "both_wrong_context": f["score"]["evaluation_context"] = c["score"]["evaluation_context"] = "wrong"
    with pytest.raises(ValueError):
        paired(r)


@pytest.mark.parametrize("fault", ["failed","slow_missing","fast_missing","ledger","pre_send","second_window",
    "reversed","raw_only","nonfinite","forced","partial","integrity","bad_mean","interval"])
def test_preserve_observations_but_withhold_unqualified_point(history, fault):
    r = deepcopy(history)
    f = r["full"]
    s, t = f["score"], f["technical"]
    if fault == "failed": f["terminal"] = "COMPLETED_AFTER_WALL_LIMIT"
    if fault == "slow_missing": t["sdk_sends"]["slow"] = 0
    if fault == "fast_missing": t["sdk_sends"].pop("fast")
    if fault in ("ledger","pre_send"): t["checks"][fault] = False
    if fault == "second_window": s["windows"].pop()
    if fault == "reversed": s["windows"].reverse()
    if fault == "raw_only": s["windows"][0]["preference_loss"] = None
    if fault == "nonfinite": s["windows"][0]["preference_loss"] = float("nan")
    if fault == "forced": s["windows"][0]["status"] = "constraint_limited"
    if fault == "partial": s["safety"]["observed_frames"] = 299
    if fault == "integrity": s["integrity_errors"] = ["wrong clock"]
    if fault == "bad_mean": s["preference_loss"] = 0
    if fault == "interval": s["windows"][0]["identification_interval"] = [0,100]
    assert paired(r) is None
    assert s["safety"]["declared_frames"] == 300 and s["raw_behavior_loss"] is not None


def test_native_technical_pass_alone_cannot_prove_two_preference_points(tmp_path, history):
    path, _ = review.INPUTS["model_reference"]
    plan = review.load(*review.INPUTS["model_reference"])
    sid = next(x["slot_id"] for x in plan["slots"] if x["arm"]=="full")
    folder = (review.ROOT/path).parent/"runs"/sid
    manifest = review.load(review.PAIR_REVIEW+"manifest.json",review.PAIR_FILES)
    pins = manifest["raw"]
    for n in ("requests.sqlite","g6-presend-dials.jsonl","g6-connection-fast.jsonl","g6-connection-slow.jsonl"):
        assert review.native.sha(folder/n) == pins[str((folder/n).relative_to(review.ROOT))]
        shutil.copyfile(folder/n,tmp_path/n)
    result = review.load(folder/"g6-development-result.json",pins[str((folder/"g6-development-result.json").relative_to(review.ROOT))])
    terminal = review.load(review.PAIR_REVIEW+"terminal-review.json",manifest["files"]["terminal-review.json"])
    cost = next(r["cost"] for r in terminal["arms"] if r["arm"]=="full")
    raw = dict(result["frozen_evaluation"], windows=[],observed_window_count=0,value=None,status="partially_identified")
    tech = pair.slot_acceptance(tmp_path,result["summary"],raw,cost)
    assert tech == history["full"]["technical"]
    r = deepcopy(history)
    r["full"]["technical"] = tech
    r["full"]["score"]["windows"] = []
    assert paired(r) is None
    print(json.dumps(dict(input="historical-copy-with-windows-removed",remaining_windows=len(raw["windows"]),
                          sdk_sends=tech["sdk_sends"],technical_pass=tech["technical_pass"],
                          qualified_full_minus_fixed=paired(r))))
