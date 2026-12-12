"""Read-only DEV-05 binding review. No run, model construction, admission or authorization."""
import json
import math
import runpy
import sys
from dataclasses import dataclass

from responsivegpt.application import g6_cloud_contract as native, g6_window_candidate as writer
from responsivegpt.evaluation.staged_preference import VERSION as METRIC
from scripts import check_g6_dev05_ten_slot_readiness as prepared
from scripts import report_g6_frozen_preference as frozen
from scripts.audit_g6_dev04_criteria import ROOT, require
from scripts.audit_g6_development_exposure import guard
from scripts.check_g6_dev05_pilot_design import INPUTS


FIXTURE = ROOT / "runs/g6_public_fixture_admission_v1"
FOLDER = "docs/verification/20261205_g6_fixture_admission_v1/"
PAIR_REVIEW = "docs/verification/20261201_g6_pair_0002_live_v1/"
PAIR_FILES = "6f270a7da0c45f87d1768bb39c85aeea53bd6c40043f435eedd4fec49628a1f2"
TECH = {"complete","frozen","ledger","cloud_accounting","planning_observed","fast","slow","pre_send","spend_cap"}
load = prepared.load


@dataclass(frozen=True)
class UnitBinding:
    unit: str
    public_hash: str
    target_fingerprint: str
    evaluation_context: str


def sealed_units():
    receipt = load(prepared.BASE+"receipt.json",prepared.RECEIPT)
    pins = receipt["package_sha256"]
    pub = load(prepared.BASE+"public-inputs.json",pins["public-inputs.json"])
    exposure = load(prepared.BASE+"exposure-after.json",pins["exposure-after.json"])
    require([u["unit"] for u in pub["units"]] == [g["unit"] for g in exposure["drawn_groups"]]
            and len(pub["units"]) == 2, "sealed unit mismatch")
    return {u["unit"]:(u,UnitBinding(u["unit"],prepared.identity(u),g["target"],g["contexts"][2]))
            for u,g in zip(pub["units"],exposure["drawn_groups"],strict=True)}


def historical_binding():
    path, pin = INPUTS["model_reference"]
    plan = load(path,pin)
    u, = load((ROOT/path).parent/plan["split"],plan["split_sha256"])["units"]
    public = dict(unit=u["unit_id"],programs=["constant","brake_recover","pulse"],
                  adaptation_initial=u["adaptation_initial"],evaluation_initial=u["evaluation_initial"])
    return UnitBinding(u["unit_id"],prepared.identity(public),u["target_fingerprint"],u["context_fingerprints"][2])


def observed(slot):
    """Point eligibility for an already source-verified record, not a new native technical gate."""
    t, score = slot["technical"], slot["score"]
    if (slot["terminal"] != "COMPLETED" or t["technical_pass"] is not True or set(t["checks"]) != TECH
            or not all(x is True for x in t["checks"].values())
            or not all(type(t["sdk_sends"].get(r)) is int and t["sdk_sends"][r] > 0 for r in ("fast","slow"))):
        return False
    if (score["schema"] != frozen.VERSION or score["metric_version"] != METRIC
            or score["integrity_errors"] or score["status"] != "observed"
            or score["safety"]["observed_frames"] != 300 or score["safety"]["declared_frames"] != 300):
        return False
    ws = score["windows"]
    if [w["window_s"] for w in ws] != [list(w) for w in frozen.WINDOWS]:
        return False
    for w in ws:
        v = w["preference_loss"]
        if (w["status"] != "observed" or w["integrity_errors"] or type(v) not in (float,int)
                or not math.isfinite(v) or w["identification_interval"] != [v,v]):
            return False
    mean = sum(w["preference_loss"] for w in ws)/len(ws)
    return (type(score["preference_loss"]) in (float,int) and score["preference_loss"] == mean
            and score["identification_interval"] == [mean,mean])


def contrast(full, control, *, expected_unit, arm):
    for s, expected in ((full,"full"), (control,arm)):
        require(s["unit"] == expected_unit.unit and s["arm"] == expected and s["public_hash"] == expected_unit.public_hash,
                "wrong unit, public contexts or arm")
        require(s["target_fingerprint"] == expected_unit.target_fingerprint
                and s["score"]["evaluation_context"] == expected_unit.evaluation_context, "foreign target or frozen context")
        require(s["run_id"] == s["score"]["run_id"] and
                s["effective_method"] == (writer.METHOD if expected == "full" else expected),
                "wrong score owner or method")
    require(arm in native.ARMS and arm != "full", "not a registered control")
    a, b = full["score"], control["score"]
    require(a["run_id"] != b["run_id"] and a["target_identity"] == b["target_identity"]
            and a["evaluation_context"] == b["evaluation_context"], "unmatched frozen owners")
    if not observed(full) or not observed(control):
        return None
    return frozen.contrast(a,b)["delta"]


def historical_pair():
    """Read the two original technical receipts and independently rescore their pinned raw data."""
    path, plan_pin = INPUTS["model_reference"]
    root = (ROOT/path).parent
    plan = load(path,plan_pin)
    manifest = load(PAIR_REVIEW+"manifest.json",PAIR_FILES)
    terminal = load(PAIR_REVIEW+"terminal-review.json",manifest["files"]["terminal-review.json"])
    require(terminal["plan_sha256"] == plan_pin, "foreign terminal review")
    arms = {a["arm"]:a for a in terminal["arms"]}
    slots = {}
    for s in plan["slots"]:
        arm, uid, sid = s["arm"], s["unit_id"], s["slot_id"]
        folder = root/"runs"/sid
        def pin(name):
            return manifest["raw"][str((folder/name).relative_to(ROOT))]
        result = load(folder/"g6-development-result.json",pin("g6-development-result.json"))
        cfg = load(folder/"config.json",pin("config.json"))
        names = ("config.json","study.json","run_identity.json","evaluation/targets.json",
                 "evaluation/scores.owner.json","trajectory.jsonl.gz")
        score = frozen.slot_report(folder,{n:pin(n) for n in names})
        entry = result["summary"]["candidate_entry"]
        require((result["unit_id"],result["arm"],entry["run_id"],entry["plan_sha256"]) ==
                (uid,arm,score["run_id"],plan_pin) and cfg["g6_binding"]["slot_id"] == sid
                and entry["comparison"] == writer.method_contract()
                and entry["effective_method"] == (writer.METHOD if arm == "full" else arm), "wrong R4 receipt")
        study = load(folder/"study.json",pin("study.json"))
        require(study["arm"] == arm and cfg["initial"] == s["public_execution"]["initial"]
                and cfg["programs"] == s["public_execution"]["programs"]
                and study["evaluation_initial"] == s["evaluation_initial"], "unmatched adaptation/frozen inputs")
        public_hash = prepared.identity(dict(unit=uid, programs=cfg["programs"],
            adaptation_initial=cfg["initial"], evaluation_initial=study["evaluation_initial"]))
        tech = load(folder/"g6-technical-acceptance.json",pin("g6-technical-acceptance.json"))
        require(tech == arms[arm]["technical_review"], "technical receipt mismatch")
        owner = load(folder/"evaluation/targets.json",pin("evaluation/targets.json"))
        slots[arm] = dict(unit=uid,arm=arm,public_hash=public_hash,score=score,
                          target_fingerprint=prepared.target_fingerprint(owner["targets"][cfg["users"][0]]),
                          run_id=entry["run_id"],effective_method=entry["effective_method"],
                          terminal=arms[arm]["status"],technical=tech)
    require(set(slots) == {"full","fixed_profile"}, "unexpected historical pair")
    return slots


def audit():
    previous = prepared.audit()
    design, fairness = [load(*INPUTS[k]) for k in ("design","fairness")]
    method = writer.method_contract()
    require(method == fairness["method"] and method["method_hash"] == previous["method_sha256"], "R4 identity")
    prior = load(FOLDER+"review.json","13060409f1502ab4115028cf610cbb10bf04c803187a789bdaef899f8fb73394")
    inventory = runpy.run_path(str(ROOT/FOLDER/"review.py"))["inventory"]
    require(prior["raw_inventory"] == inventory(FIXTURE), "five-arm reference drift")
    fixture = load(FIXTURE/"development-plan.json",prior["plan_sha256"])
    templates = {s["arm"]:s for s in fixture["slots"]}
    policy = {p["arm"]:p for p in fairness["arms"]}
    reference = load(*INPUTS["model_reference"])
    presend = fairness["common"]["presend"]
    require(native.technical.identity(ROOT) == reference["presend"] and
            all(reference["presend"][k] == fixture["presend"][k] == v for k,v in presend.items()),
            "pre-send roles, runtime or adapter drift")
    require(fairness["common"]["frozen_windows_s"] == design["observation"]["windows_s_half_open"] ==
            [list(w) for w in frozen.WINDOWS], "measurement window drift")
    for k, v in design["observation"]["real_model_reference"].items():
        require(reference["binding"][k] == v, "real binding drift: "+k)
    require(list(templates) == list(policy) == list(native.ARMS), "five-arm order")
    for arm, slot in templates.items():
        folder = FIXTURE/"runs"/slot["slot_id"]
        entry = json.loads((folder/"candidate-entry.json").read_bytes())
        cfg = json.loads((folder/"config.json").read_bytes())
        require(entry["effective_method"] == (writer.METHOD if arm=="full" else arm) and
                entry["comparison"] == method and cfg["g6_binding"]["slot_id"] == slot["slot_id"] and
                all(cfg[k] == policy[arm][k] for k in ("reasoning_mode","update_rule")) and
                all(prior["arms"][arm]["simulated_posts"][r] > 0 for r in ("fast","slow")), "fixture arm/role drift")
    units = sealed_units()
    rows = []
    for position in previous["positions"]:
        uid, arm = position["unit"], position["arm"]
        u, binding_key = units[uid]
        p = policy[arm]
        # Exercise the actual normalizer using an impossible plan/authorization identity.
        # Do not prepare a plan, invent a research owner, or serialize the returned config.
        inputs = dict(templates[arm]["public_execution"], users=["audit-placeholder"],
                      initial=u["adaptation_initial"], programs=u["programs"])
        cfg = native.normalize_config(inputs,binding=reference["binding"],plan_path="NO_PLAN",
            authorization_path="NO_AUTH",plan_sha256="NOT_A_HASH",authorization_sha256="NOT_A_HASH",
            slot_id=uid+"__"+arm)
        binding = cfg["g6_binding"]
        require(all(cfg[k] == p[k] for k in ("reasoning_mode","update_rule")) and
                position["public_input_sha256"] == binding_key.public_hash, "public arm/input drift")
        rows.append(dict(position, expected_effective_method=writer.METHOD if arm=="full" else arm,
                         reasoning_mode=p["reasoning_mode"], update_rule=p["update_rule"],
                         preference_policy=p["preference_policy"],
                         native_study_method_present="study_method" in binding,
                         native_presend_present="presend" in binding))
    hist = historical_pair()
    ctrl = hist["fixed_profile"]
    delta = contrast(hist["full"], ctrl, expected_unit=historical_binding(),arm=ctrl["arm"])
    require(delta is not None, "historical positive control failed")
    return dict(status="REVIEW_ONLY_HOLD_NO_DISPATCH",dispatchable=False,positions=rows,
                sealed_draw_receipt=prepared.RECEIPT, design_sha256=previous["design_sha256"],
                reference_transport=presend,
                fixture_arms_with_two_simulated_roles=list(templates),
                historical_pair_only=dict(scope=reference["scope"],full_minus_fixed=delta,
                    role_sends={a:r["technical"]["sdk_sends"] for a,r in hist.items()}),
                native_method_and_transport_bound=sum(r["native_study_method_present"] and r["native_presend_present"]
                                                      for r in rows),
                prospective_research_slots_run=0, new_qualified_pairs_by_control=dict.fromkeys(list(policy)[:-1],0),
                declared_opportunities_per_control=2, new_model_calls=0,formal_N=None,scientific_support="NOT_EVALUATED")


if __name__ == "__main__":
    if len(sys.argv) != 1:
        raise SystemExit("Fixed offline audit; no arguments or execution mode.")
    sys.addaudithook(guard)
    print(json.dumps(audit(),indent=2,sort_keys=True,allow_nan=False))
