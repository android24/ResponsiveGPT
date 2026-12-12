import json
import io
from dataclasses import asdict, replace
from itertools import product
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from responsivegpt.application import g6_window_cloud_runner as native_entry
from scripts import g6_dev05_offline_binding as binding


UNITS = ("dev05-offline-20261206-01","dev05-offline-20261206-02")
ARMS = ("fixed_profile","full_history_direct","transparent_update","respond_pattern_plus_transparent","full")
POSITIONS = tuple(product(UNITS,ARMS))


@pytest.fixture(scope="module")
def resolver():
    return binding.Resolver()


def synthetic(route):
    # Fabricated schema sentinels only, not scores computed on these targets.
    uid = route.unit
    prep = binding.review.prepared
    pins = prep.load(prep.BASE+"receipt.json",prep.RECEIPT)["package_sha256"]
    target = prep.load(prep.BASE+"owner/hidden-targets.json",pins["owner/hidden-targets.json"])[uid]
    public = next(u for u in prep.load(prep.BASE+"public-inputs.json",pins["public-inputs.json"])["units"] if u["unit"]==uid)
    run = "probe:"+route.fingerprint
    windows = [dict(window_s=w, status="observed", integrity_errors=[], preference_loss=1.0,
                    identification_interval=[1.,1.]) for w in ([3,12],[42,57])]
    return dict(origin=binding.VERSION, binding_sha256=route.fingerprint, run_id=run, unit=uid,arm=route.arm,
                public_hash=prep.identity(public),effective_method=route.effective_method,
                role_receipts={role:dict(run_id=run, role=role, constructor="scripts.g6_presend_transport.PreSendCandidateModel",
                                         port_sha256=binding.content_hash(asdict(getattr(route,role))))
                               for role in ("fast","slow")},
                target_fingerprint=prep.target_fingerprint(target),terminal="COMPLETED",
                technical=dict(technical_pass=True,sdk_sends={"fast":1,"slow":1},
                               checks=dict.fromkeys(binding.review.TECH,True)),
                score=dict(schema=binding.review.frozen.VERSION,metric_version=binding.review.METRIC,
                    run_id=run,target_identity=binding.content_hash(dict(targets={"fixture:"+uid:target},program="P1")),
                    evaluation_context=prep.groups(public["adaptation_initial"],public["evaluation_initial"])[2],
                    integrity_errors=[],status="observed",safety=dict(observed_frames=300,declared_frames=300),
                    windows=windows,preference_loss=1.,identification_interval=[1.,1.]))


@pytest.mark.parametrize(("unit","arm"),POSITIONS)
def test_ten_offline_constructors(resolver,unit,arm):
    b = resolver.resolve(unit,arm)
    r, s = resolver.construct(b)
    assert (r.unit,r.arm,r.public_hash) == (unit,arm,b.public_hash)
    assert r.constructor.endswith(".WindowCloudDevelopmentRunner")
    assert r.study_method == binding.review.writer.METHOD
    assert r.effective_method == (binding.review.writer.METHOD if arm=="full" else arm)
    assert [h.rsplit(".",1)[-1] for h in r.hooks] == {
        "fixed_profile":["install_control"],"full_history_direct":["install_control"],
        "transparent_update":["_postwork"],"respond_pattern_plus_transparent":["install_pattern_policy","_postwork"],
        "full":["install"]}[arm]
    assert (r.mode,r.rule) == (("structured","risk_conditioned") if arm=="full" else ("direct","transparent"))
    for role in ("fast","slow"):
        p = getattr(r,role)
        assert p.role == role and p.constructor == "scripts.g6_presend_transport.PreSendCandidateModel"
        assert (p.chat_model,p.max_completion_tokens,p.max_retries,p.fallback_model) == ("gpt-5.2",2048,0,None)
    assert s.windows == ((3,12),(42,57)) and s.schema == binding.review.frozen.VERSION
    assert s.scorer == "scripts.report_g6_frozen_preference.slot_report"
    assert resolver.check_fixture_score(unit,arm,r,s,synthetic(b))


def test_catalog_is_exact_stable_and_public(resolver,monkeypatch):
    deny = Mock(side_effect=AssertionError("live constructor reached"))
    monkeypatch.setattr(binding.PreSendCandidateModel,"__init__",deny)
    monkeypatch.setattr(native_entry.WindowCloudDevelopmentRunner,"__init__",deny)
    other = binding.Resolver()
    assert resolver.keys() == other.keys() == POSITIONS
    fingerprints = set()
    private_fields = {"targets","target_fingerprint","target_identity","authorization","api_key","run_limits"}
    for key in POSITIONS:
        b = other.resolve(*key)
        assert b == resolver.resolve(*key) and other.construct(b)
        fingerprints.add(b.fingerprint)
        public = json.dumps(asdict(b))
        assert all(f'"{k}"' not in public for k in private_fields)
    assert len(fingerprints) == 10
    deny.assert_not_called()


def test_public_constructor_path_never_opens_hidden_targets(monkeypatch):
    original = io.open
    def public_only(path,*args,**kwargs):
        if str(path).endswith("/owner/hidden-targets.json"):
            raise PermissionError("hidden evaluator input")
        return original(path,*args,**kwargs)
    monkeypatch.setattr(io,"open",public_only)
    assert len(binding.report()["positions"]) == 10


def test_drift_fails_before_returning_any_binding(monkeypatch):
    monkeypatch.setattr(binding.review.native,"source_hashes",lambda: {"changed":"identity"})
    with pytest.raises(ValueError,match="unreviewed source"):
        binding.Resolver()


@pytest.mark.parametrize(("unit","arm"), [
    ("dev-cloud-r4-presend-pair-0002","full"),("dev05-offline-20261206-01__full","full"),
    (UNITS[0],"Full"),(UNITS[0],"baseline"),(UNITS[0]," full"),("dev05-offline-20261206-03","full")])
def test_nothing_inferred_from_name_or_prefix(resolver,unit,arm):
    with pytest.raises(ValueError,match="unregistered"):
        resolver.resolve(unit,arm)


@pytest.mark.parametrize("field", ["fast","slow","runner","hooks","mode","rule","scorer","embedding_digest","windows"])
def test_no_substitution_or_generic_fallback(resolver,field):
    b = resolver.resolve(UNITS[0],"full")
    fake = (replace(getattr(b,field), constructor="DevelopmentChatModel") if field in ("fast","slow")
            else ())
    with pytest.raises(ValueError,match="altered binding"):
        resolver.construct(replace(b,**{field:fake}))


@pytest.mark.parametrize("bad", ["role","scorer","old","other_unit","other_arm","old_run",
    "public_hash","target_fingerprint","effective_method","score_owner","evaluation_context","target_identity"])
def test_cross_wired_evidence_is_rejected(resolver,bad):
    unit,arm = UNITS[0],"full"
    b = resolver.resolve(unit,arm)
    r,s = resolver.construct(b)
    data = synthetic(b)
    if bad == "role": r = replace(r,slow=r.fast)
    elif bad == "scorer": s = replace(s,binding_sha256="foreign")
    elif bad == "old": data = binding.review.historical_pair()["full"]
    elif bad == "other_unit": data = synthetic(resolver.resolve(UNITS[1],arm))
    elif bad == "other_arm": data = synthetic(resolver.resolve(unit,"fixed_profile"))
    elif bad == "old_run": data["run_id"] = data["score"]["run_id"] = "old-run"
    elif bad == "score_owner": data["score"]["run_id"] = "foreign"
    elif bad in ("evaluation_context","target_identity"): data["score"][bad] = "foreign"
    else: data[bad] = "foreign"
    with pytest.raises(ValueError):
        resolver.check_fixture_score(unit,arm,r,s,data)


@pytest.mark.parametrize("bad",["missing","fallback","foreign_role","foreign_run","changed_settings"])
def test_claiming_correct_binding_does_not_override_role_receipt(resolver,bad):
    b = resolver.resolve(UNITS[0],"full")
    r,s = resolver.construct(b)
    data = synthetic(b)
    receipts = data["role_receipts"]
    if bad == "missing": receipts.pop("slow")
    elif bad == "fallback": receipts["slow"]["constructor"] = "DevelopmentChatModel"
    elif bad == "foreign_role": receipts["slow"] = receipts["fast"]
    elif bad == "foreign_run": receipts["fast"] = resolver.construct(resolver.resolve(UNITS[1],"full"))[0].role_receipts()["fast"]
    else: receipts["slow"]["port_sha256"] = "changed"
    with pytest.raises(ValueError,match="role receipt"):
        resolver.check_fixture_score(b.unit,b.arm,r,s,data)


@pytest.mark.parametrize("bad", ["no_windows","second_window","reversed","constrained","late","ledger","slow","fast"])
def test_technical_or_scoring_gap_is_not_a_point(resolver,bad):
    b = resolver.resolve(UNITS[0],"full")
    r,s = resolver.construct(b)
    data = synthetic(b)
    w = data["score"]["windows"]
    if bad == "no_windows": w.clear()
    elif bad == "second_window": w.pop()
    elif bad == "reversed": w.reverse()
    elif bad == "constrained": w[0]["status"] = "constraint_limited"
    elif bad == "late": data["terminal"] = "COMPLETED_AFTER_WALL_LIMIT"
    elif bad == "ledger": data["technical"]["checks"]["ledger"] = False
    else: data["technical"]["sdk_sends"][bad] = 0
    assert not resolver.check_fixture_score(b.unit,b.arm,r,s,data)


@pytest.mark.parametrize(("unit","arm"),POSITIONS)
def test_selected_r4_entry_only_installs_writer_for_full(resolver,unit,arm,monkeypatch,tmp_path):
    r,_ = resolver.construct(resolver.resolve(unit,arm))
    def inert_parent(self,root,*_,**kwargs):
        self.owned = SimpleNamespace(run_id="inert",identity_hash="not-a-hash")
        self.arm,self.root,self.study_sha256 = r.arm,root,"not-a-hash"
    monkeypatch.setattr(native_entry.CloudDevelopmentRunner,"__init__",inert_parent)
    install = Mock()
    monkeypatch.setattr(native_entry.candidate,"install",install)
    monkeypatch.setattr(native_entry,"atomic_json",lambda *_:None)
    entry = native_entry.WindowCloudDevelopmentRunner(tmp_path,{"g6_binding":{
        "study_method":binding.review.writer.method_contract(),"plan_sha256":"NO_PLAN"}},None)
    assert entry.entry["effective_method"] == r.effective_method
    assert install.call_count == int(r.arm=="full")


def test_probe_report_remains_non_executable(tmp_path):
    report = binding.report()
    assert not report["dispatchable"] and "slots" not in report and report["research_slots_executed"] == 0
    assert report["new_qualified_pairs"] == 0 and report["model_calls"] == 0
    artifact = tmp_path/"probe-only.json"
    artifact.write_text(json.dumps(report))
    with pytest.raises(PermissionError,match="development-only draft"):
        binding.review.native.validate_plan(artifact)


@pytest.mark.parametrize(("unit","control"),product(UNITS,ARMS[:-1]))
def test_eight_paired_fixture_contracts_not_research_points(resolver,unit,control):
    def fixture(arm):
        b = resolver.resolve(unit,arm)
        return (*resolver.construct(b),synthetic(b))
    full,compared = fixture("full"),fixture(control)
    assert resolver.check_fixture_pair(unit,control,full,compared) is True
    with pytest.raises(ValueError,match="receipt mismatch"):
        resolver.check_fixture_pair(unit,control,compared,full)
    compared[2]["score"]["windows"].pop()
    assert resolver.check_fixture_pair(unit,control,full,compared) is False
