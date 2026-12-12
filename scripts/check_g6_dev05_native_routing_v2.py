"""Compare actual v2 class selections to the sealed ten-position v1 specification."""
import json
import sys

from responsivegpt.application import g6_native_routing as routing
from scripts import audit_g6_dev05_arm_bindings as review
from scripts.check_g6_dev05_native_admission import guard
from scripts.g6_dev05_offline_binding import symbol


def inputs():
    specs = review.load("docs/verification/20261206_g6_dev05_offline_resolver_v1/constructor-probes.json",
                        "5f7bedbaf6b53af6e750b50964e336bba989dd4c9734935f69b02c797449f710")["positions"]
    fixture = review.load(review.FIXTURE/"development-plan.json",
                          "16f990abbfb5917c49aff85ae7fc6ad097a629e245597d01fa6d3a2d492a6f68")
    model = review.load(*review.INPUTS["model_reference"])["binding"]
    templates = {s["arm"]:s["public_execution"] for s in fixture["slots"]}
    units = review.sealed_units()
    review.require([(s["unit"], s["arm"]) for s in specs] ==
                   [(u, a) for u in units for a in review.native.ARMS], "changed ten-position catalog")
    for expected in specs:
        uid, arm = expected["unit"], expected["arm"]
        pub, _ = units[uid]
        yield expected, model, dict(unit_id=uid, arm=arm, slot_id=uid+"__"+arm,
            public_execution=dict(templates[arm], users=["audit-placeholder"], programs=pub["programs"],
                                  initial=pub["adaptation_initial"]), evaluation_initial=pub["evaluation_initial"])


def normalize(slot, binding):
    return review.native.normalize_config(slot["public_execution"], binding=binding, scope=routing.SCOPE,
        slot=slot, slot_id=slot["slot_id"], plan_path="NO_PLAN", plan_sha256="NOT_A_HASH",
        authorization_path="NO_AUTH", authorization_sha256="NOT_A_HASH")


def report():
    rows = []
    for expected, binding, slot in inputs():
        cfg = normalize(slot, binding)
        meta = cfg["g6_binding"]
        route = routing.select(routing.SCOPE, slot)
        runner = symbol(route.runner_type())
        constructors = {p["role"]:symbol(route.model_type(p["role"])) for p in expected["role_ports"]}
        review.require(meta["native_route"] == dict(version=routing.VERSION, unit=expected["unit"], arm=expected["arm"],
            public_sha256=expected["public_input_sha256"], dispatchable=False)
            and meta["study_method"]["method_hash"] == expected["study_method"]
            and runner == expected["runner"] and set(constructors) == {"fast","slow"}
            and (cfg["reasoning_mode"], cfg["update_rule"]) == (expected["mode"], expected["rule"])
            and all(constructors[p["role"]] == p["constructor"] and
                    all(meta["presend"][k] == p[k] for k in ("adapter_sha256","policy_sha256"))
                    for p in expected["role_ports"]), "native role/method selection drift")
        try:
            review.native.validate_config(cfg)
        except PermissionError as exc:
            review.require(str(exc) == "DEV-05 native selection is offline only; no dispatch", "wrong refusal")
        else:
            raise ValueError("offline configuration was admitted")
        rows.append(dict(meta["native_route"], runner=runner, roles=constructors, cloud_config_rejected=True))
    return dict(version=routing.VERSION, positions=rows, source_inventory=review.prepared.identity(review.native.source_hashes()),
                status="PASS_METHOD_ROUTING_ONLY", dispatchable=False, spend_gate_qualified=False,
                evaluator_handoff_qualified=False, research_slots=0, new_qualified_pairs=0, model_calls=0, formal_N=None)


if __name__ == "__main__":
    if len(sys.argv) != 1:
        raise SystemExit("Fixed offline diagnostic; no arguments accepted.")
    sys.addaudithook(guard)
    print(json.dumps(report(), indent=2, sort_keys=True, allow_nan=False))
