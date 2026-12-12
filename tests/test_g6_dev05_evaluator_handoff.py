from copy import deepcopy
import gzip
import json

import pytest

from scripts import audit_g6_dev05_evaluator_handoff as h


@pytest.fixture(scope="module")
def result():
    return h.audit()


@pytest.fixture
def slots(result):
    return deepcopy(result["historical"]["0002"]["slots"])


def test_native_complete_and_interrupted(result):
    good, partial = (result["historical"][case] for case in ("0002", "0001"))
    assert good["comparison"]["qualified"]
    assert good["comparison"]["full_minus_fixed"] == pytest.approx(-0.0008446010332282677, abs=1e-14)
    assert [s["technical"]["sdk_sends"] for s in (good["slots"][k] for k in ("full", "fixed_profile"))] == [
        {"fast": 180, "slow": 97}, {"fast": 180, "slow": 90}]
    fixed = partial["slots"]["fixed_profile"]
    assert fixed["technical"] is None and fixed["trajectory_source"] == "execution.sqlite"
    assert fixed["score"]["safety"]["observed_frames"] == 241
    assert fixed["score"]["safety"]["declared_frames"] == 300
    assert [w["status"] for w in fixed["score"]["windows"]].count("observed") == 1
    assert partial["comparison"] == dict(declared_pairs=1, qualified=False, full_minus_fixed=None,
        physical_identification_interval=[-121.54092217451006, 0.08519861715660856])
    assert (result["historical_qualified"], result["historical_planned"]) == (1, 2)
    assert len(result["prospective"]) == 4
    assert all(v == {"qualified": 0, "planned": 2} for v in result["prospective"].values())
    assert not result["dispatchable"] and result["formal_N"] is None and result["model_calls"] == 0


@pytest.mark.parametrize("field", ["arm", "unit", "plan_sha256", "slot_id", "run_id",
                                    "target_identity", "evaluation_context"])
def test_foreign_owner_fails_before_interval(slots, field):
    slots["fixed_profile"][field] = "foreign"
    with pytest.raises(ValueError):
        h.pair(slots)


@pytest.mark.parametrize("field", ["metric_version", "schema", "run_id", "target_identity", "evaluation_context"])
def test_foreign_score_rejected(slots, field):
    slots["fixed_profile"]["score"][field] = "foreign"
    with pytest.raises(ValueError):
        h.pair(slots)


def test_duplicate_run_and_swapped_receipt(slots):
    fixed, full = slots["fixed_profile"], slots["full"]
    fixed["run_id"] = fixed["score"]["run_id"] = full["run_id"]
    with pytest.raises(ValueError, match="unmatched comparison"):
        h.pair(slots)
    fixed["technical"] = full["technical"]
    with pytest.raises(ValueError, match="technical receipt"):
        h.pair(slots)


def test_all_declared_members_required():
    with pytest.raises(ValueError):
        h.keyed([{"arm": "full"}] * 2, "arm", ["full", "fixed_profile"])


@pytest.mark.parametrize("reason", ["no_receipt", "nonterminal"])
def test_score_alone_cannot_qualify(slots, reason):
    fixed = slots["fixed_profile"]
    if reason == "no_receipt":
        fixed["technical"] = fixed["technical_sha256"] = None
    else:
        fixed["terminal"] = "STARTED_WITHOUT_FINAL_STATUS"
    c = h.pair(slots)
    assert not c["qualified"] and c["full_minus_fixed"] is None and c["declared_pairs"] == 1


@pytest.mark.parametrize("role,value", [("slow", 0), ("fast", False), ("slow", True)])
def test_native_role_requires_positive_integer(slots, role, value):
    slots["full"]["technical"]["sdk_sends"][role] = value
    assert not h.binding.observed(slots["full"])


def test_technical_pass_with_independently_truncated_score(slots, tmp_path):
    # Mechanical counterexample only: keep original native receipt; drop the later score window.
    fixed = slots["fixed_profile"]
    root = h.ROOT / "docs/plans" / h.CASES["0002"][1] / "runs" / fixed["slot_id"]
    pins = fixed["score"]["input_sha256"].copy()
    for name in h.SCORE_FILES:
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(h.sealed(root / name, pins[name]))
    rows = gzip.decompress(h.sealed(root / h.TRAJECTORY, pins[h.TRAJECTORY])).splitlines()
    data = gzip.compress(b"\n".join(r for r in rows if json.loads(r)["source_frame"] < 780), mtime=0)
    (tmp_path / h.TRAJECTORY).write_bytes(data)
    pins[h.TRAJECTORY] = h.hashlib.sha256(data).hexdigest()
    fixed["score"] = h.frozen.slot_report(tmp_path, pins)
    assert fixed["technical"]["technical_pass"] and fixed["score"]["safety"]["observed_frames"] == 180
    comp = h.pair(slots)
    assert fixed["score"]["preference_loss"] is None and comp["full_minus_fixed"] is None
    assert comp["declared_pairs"] == 1 and not comp["qualified"]
    lo, hi = comp["physical_identification_interval"]
    assert lo < 0 < hi


def test_prospective_evaluation_and_network_denied():
    for event, args in [("open", ("/fake/owner/hidden-targets.json",)), ("socket.connect", ())]:
        with pytest.raises(PermissionError):
            h.guard(event, args)


@pytest.mark.parametrize("name,field,value,message", [
    ("candidate-entry.json", "execution_identity", "foreign", "candidate, slot or plan"),
    ("execution.owner.json", "run_id", "foreign", "foreign journal marker"),
    ("g6-technical-acceptance.json", "technical_pass", False, "native receipt mismatch"),
])
def test_replay_rejects_misbound_archive_record(monkeypatch, name, field, value, message):
    original = h.binding.load

    def inject(path, pin):
        obj = original(path, pin)
        if h.Path(path).name == name:
            obj[field] = value
        return obj

    monkeypatch.setattr(h.binding, "load", inject)
    with pytest.raises(ValueError, match=message):
        h.replay("0001")
