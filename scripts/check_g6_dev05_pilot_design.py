"""Verify a design, not a run. No candidate generation, simulation or execution entry point."""
import json
import math
import sys

from responsivegpt.domain.preference_state import PARAMETERS
from scripts.audit_g6_development_exposure import disjoint, guard, hashes
from scripts.audit_g6_dev04_criteria import ARMS, ROOT, require, sealed
from scripts.check_g6_dev04_policy import POLICY, PIN


DESIGN = "docs/plans/20261205_g6_dev05_pilot_design_v1/design.json"
DESIGN_SHA = "43513a701e84bc8faed6349e93d24e0acc4d0d82ac6ef2cea4979b92ef5ef45e"
INPUTS = {
    "design": (DESIGN, DESIGN_SHA),
    "criteria": (POLICY, PIN),
    "fairness": ("docs/plans/20261205_g6_fixture_admission_v1/fairness-draft.json",
                 "ed86a3594e2308cf0683f6dca11e5be3f815bd2aaacf9bb9682adc710838f07e"),
    "feasibility": ("docs/verification/20261205_g6_dev05_feasibility_v1/feasibility.json",
                    "bc25719990b858204fe3d98196ad7c97f8b3b5873a4b1e515cbd67abcbc78a62"),
    "exposure": ("docs/verification/20261205_g6_dev02_exposure_v1/inventory.json",
                 "1d2c7187e50172a634a6770e2e92929c6c21f1480127102f61619eb11b28ed19"),
    "public_snapshot": ("docs/plans/20261205_g6_write_context_manifest_v1/frozen/exposure.json",
                        "d8f9add4e5163abb7d05bc7b5fc9b9d03b1330b7296f02b696249e96704471b1"),
    "model_reference": ("docs/plans/20261201_g6_presend_real_pair_0002/development-plan.json",
                        "c4d9e947a8d5683b1cee8f420c3fd54e88517c3e592db4e9cb0288221129f705"),
}


def check_group_shape(groups, excluded_targets, excluded_contexts):
    """Validate two already fingerprints-only, unit-level packages; never draw or retry."""
    require(len(groups) == 2 and all(len(contexts) == 3 for _, contexts in groups), "need two three-context units")
    targets = hashes([target for target, _ in groups])
    contexts = hashes([context for _, items in groups for context in items])
    disjoint(targets, excluded_targets, "target")
    disjoint(contexts, excluded_contexts, "context")


def descriptive_sd(differences):
    require(len(differences) == 2, "keep both declared units")
    require(all(x is None or (type(x) in (int,float) and math.isfinite(x)) for x in differences), "invalid loss")
    return None if None in differences else abs(differences[0]-differences[1]) / math.sqrt(2)


def stop_case(arms, position, unavailable=()):
    """0 = pre-start stop, 1..10 = first incomplete slot, None = no early stop."""
    require(arms == [*ARMS, "full"], "unexpected order")
    slots = [(unit, arm) for unit in (1,2) for arm in arms]
    require(position is None or (type(position) is int and 0 <= position <= len(slots)), "bad stop")
    complete = len(slots) if position is None else max(0, position-1)
    attempted = len(slots) if position is None else position
    completed = set(slots[:complete])
    require(set(unavailable) <= completed, "only completed slots can have later scoring exclusions")
    qualified = completed - set(unavailable)
    counts = {a:sum((u,"full") in qualified and (u,a) in qualified for u in (1,2)) for a in ARMS}
    return {"first_incomplete":slots[position-1] if position else None,
            "completed":complete,"incomplete":attempted-complete,"never_started":len(slots)-attempted,
            "qualified_pairs":counts,"declared_pairs_per_control":2,
            "descriptive_sd_computable":{a:n == 2 for a,n in counts.items()}}


def audit():
    data = {key:json.loads(sealed(*pin)) for key,pin in INPUTS.items()}
    d, c, f = data["design"], data["criteria"], data["fairness"]
    basis, exposure, snapshot = data["feasibility"], data["exposure"], data["public_snapshot"]
    require(d["dispatchable"] is d["draw_authorized"] is False and d["authorized_requests"] == 0
            and d["authorized_spend_usd"] == 0 and d["proposed_monetary_cap_usd"] is d["formal_N"] is None
            and d["unit_count"] == 2 and basis["status"] == "DEV05_HOLD_NO_GO_FORMAL", "scope drift")
    require(d["criteria_sha256"] == PIN and d["fairness_sha256"] == INPUTS["fairness"][1]
            and d["method_sha256"] == f["method"]["method_hash"] == basis["method_sha256"], "identity drift")
    arms, obs, common = d["order_within_each_unit"], d["observation"], f["common"]
    real = data["model_reference"]
    require(real["candidate"] == f["method"] and all(real["binding"][k] == v
            for k,v in obs["real_model_reference"].items()) and all(real["presend"][k] == v
            for k,v in common["presend"].items()), "real method/model/transport mismatch")
    require(arms == [a["arm"] for a in f["arms"]] == [*c["controls"], c["reference"]]
            and obs["adaptation"] == common["adaptation_frames"] and obs["frozen"] == common["frozen_frames"]
            and obs["frames_per_arm"] == common["public_inputs"]["max_frames"]
            and obs["feedback_program"] == common["public_inputs"]["feedback_program"]
            and all(a["adaptation_feedback_limit"] == obs["adaptation_opportunities_max"] for a in f["arms"])
            and obs["windows_s_half_open"] == c["preference"]["windows_s_half_open"] == common["frozen_windows_s"],
            "unmatched arms or measurement")
    samp = d["sampling"]
    require(samp["target_limits"] == {k:list(v[:2]) for k,v in PARAMETERS.items()}
            and samp["initial_limits"] == snapshot["initial_envelope"]
            and samp["programs"] == common["public_inputs"]["programs"]
            and samp["context_mapping"] == ["adaptation","adaptation","evaluation"], "prior drift")
    exclusions = {}
    for dim in ("targets","contexts"):
        historical = hashes(exposure["exposed_"+dim])
        reserved = hashes(snapshot["snapshot"]["reserved_"+dim])
        require(len(reserved) == exposure["reserved"][dim], "reserved denominator")
        disjoint(historical, reserved, dim)
        exclusions[dim] = {"development":len(historical),"reserved_public_fingerprints":len(reserved)}
    caps = d["limits_not_permission"]
    require(all(caps["per_slot"] == basis["resources"]["per_arm_reference_not_authorization"][a] for a in arms)
            and caps["per_unit"] == basis["resources"]["one_serial_five_arm_reference"]
            and caps["entire_pilot"] == basis["resources"]["two_units_arithmetic_only"]
            and caps["parallel_slots"] == 1, "resource cap drift")

    # Exercise the native validation boundary only; never enter prepare, authorize or run.
    from responsivegpt.application.g6_cloud_contract import validate_plan
    try:
        validate_plan(ROOT / DESIGN)
    except PermissionError as exc:
        require(str(exc) == "A versioned development-only draft is required", "unexpected native rejection")
    else:
        raise ValueError("design was accepted as a native run plan")
    return {
        "status":"DESIGN_VERIFIED_NOT_DISPATCHABLE","inputs":{p:h for p,h in INPUTS.values()},
        "native_plan_rejected":True,"exclusions_at_design_time_refresh_required":exclusions,
        "scheduled_positions_only":[{"unit_ordinal":u,"arm":a} for u in (1,2) for a in arms],
        "candidate_groups_evaluated":0,"resource_caps_not_permission":caps,
        "hypothetical_first_stop":{str(k):stop_case(arms,k) for k in range(11)},
        "hypothetical_complete_qualified":stop_case(arms,None),
        "all_complete_but_one_control_score_unknown":stop_case(arms,None,[(2,arms[0])]),
        "all_complete_but_one_full_score_unknown":stop_case(arms,None,[(2,"full")]),
        "draws":0,"new_research_units":0,"model_calls":0,"formal_N":None,"g7_allowed":False,
    }


if __name__ == "__main__":
    if len(sys.argv) != 1:
        raise SystemExit("Design check accepts no arguments, targets, seeds or execution modes.")
    sys.addaudithook(guard)
    print(json.dumps(audit(), indent=2, sort_keys=True, allow_nan=False))
