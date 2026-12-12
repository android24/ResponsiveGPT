"""Offline DEV-05 review. Emit evidence bindings, never a native execution plan."""
import hashlib
import json
import sys

from responsivegpt.application.g6_cloud_contract import HARD_LIMITS
from scripts.audit_g6_dev04_criteria import require, sealed
from scripts.audit_g6_development_exposure import groups, guard, target_fingerprint
from scripts.check_g6_dev05_pilot_design import DESIGN_SHA, INPUTS, check_group_shape


BASE = "docs/plans/20261206_g6_dev05_first_draw_v1/"
RECEIPT = "4cc61628cd5dc6062f9c705959137a903412b906d781ed2ff7dbdad5c1811c1e"


def identity(value):
    raw = json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(raw.encode()).hexdigest()


def load(path, pin):
    return json.loads(sealed(path, pin))


def bindings(public, owner, exposure, design, fairness):
    ordered = [f"dev05-offline-20261206-{i:02d}" for i in (1, 2)]
    require(public["dispatchable"] is False and [u["unit"] for u in public["units"]] == ordered
            and set(owner) == set(ordered), "sealed unit identity/order")
    require([a["arm"] for a in fairness["arms"]] == design["order_within_each_unit"], "arm order")
    rows, observed = [], []
    for i, u in enumerate(public["units"], 1):
        uid = u["unit"]
        require(set(u) == {"unit","programs","adaptation_initial","evaluation_initial"}
                and u["programs"] == design["sampling"]["programs"], "public fields/programs")
        ctx = groups(u["adaptation_initial"], u["evaluation_initial"])
        target = target_fingerprint(owner[uid])
        observed.append({"index":i, "unit":uid, "target":target, "contexts":ctx})
        for a in fairness["arms"]:
            rows.append({"position":len(rows)+1, "unit":uid, "arm":a["arm"],
                         "public_input_sha256":identity(u), "arm_policy_sha256":identity(a)})
    require(observed == exposure["drawn_groups"], "target/context binding mismatch")
    check_group_shape([(g["target"], g["contexts"]) for g in observed], set(), set())
    require(all(g["target"] in exposure["exposed_targets"]
                and set(g["contexts"]) <= set(exposure["exposed_contexts"]) for g in observed),
            "missing cumulative exclusion")
    return rows


def audit():
    receipt = load(BASE+"receipt.json", RECEIPT)
    pins = receipt["package_sha256"]
    public, owner, exposure = [load(BASE+k, pins[k]) for k in
                               ("public-inputs.json","owner/hidden-targets.json","exposure-after.json")]
    d, f = (load(*INPUTS[k]) for k in ("design","fairness"))
    require(receipt["design_sha256"] == exposure["design_sha256"] == DESIGN_SHA
            and receipt["status"] == exposure["status"] == "PREPARED_OFFLINE_ONLY"
            and receipt["dispatchable"] is False and not any(receipt["overlap_counts"].values())
            and [len(set(exposure[k])) for k in ("exposed_targets","exposed_contexts")] == [57,163],
            "draw receipt mismatch")
    rows = bindings(public, owner, exposure, d, f)
    caps = d["limits_not_permission"]
    for key, single, total in (("attempts","max_attempts_per_slot","max_total_attempts"),
                               ("budget_tokens","max_tokens_per_slot","max_total_tokens"),
                               ("wall_s","max_wall_s_per_slot","max_total_wall_s")):
        one = caps["per_slot"][key]
        require(one == HARD_LIMITS[single] and 5*one == caps["per_unit"][key]
                and 10*one == caps["entire_pilot"][key] == HARD_LIMITS[total], "cap drift: "+key)
    require(len(rows) == HARD_LIMITS["max_slots"] == 10 and HARD_LIMITS["max_units"] == 2
            and caps["parallel_slots"] == 1, "supervisor capacity mismatch")
    return {"schema":"g6_dev05_readiness_review_only_v1", "status":"HOLD_NO_DISPATCH",
            "source_receipt_sha256":RECEIPT, "design_sha256":DESIGN_SHA,
            "fairness_sha256":INPUTS["fairness"][1], "method_sha256":d["method_sha256"],
            "positions":rows, "design_caps_not_authorization":caps,
            "dispatchable":False, "authorized_requests":0, "authorized_spend_usd":0,
            "monetary_cap_usd":None, "research_slots_executed":0, "new_qualified_pairs":0,
            "formal_N":None, "scientific_support":"NOT_EVALUATED"}


if __name__ == "__main__":
    if len(sys.argv) != 1:
        raise SystemExit("Read-only fixed-input review; no arguments accepted.")
    sys.addaudithook(guard)
    print(json.dumps(audit(), indent=2, sort_keys=True, allow_nan=False))
