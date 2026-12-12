"""Recompute a fixed offline decision, not a runner, a quote or an authorization."""
from decimal import Decimal, ROUND_CEILING
from hashlib import sha256
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]


def read(path, digest):
    raw = (ROOT / path).read_bytes()
    if sha256(raw).hexdigest() != digest:
        raise ValueError("Unreviewed input: " + path)
    return json.loads(raw)


def decision():
    design = read("docs/plans/20261205_g6_dev05_pilot_design_v1/design.json",
                  "43513a701e84bc8faed6349e93d24e0acc4d0d82ac6ef2cea4979b92ef5ef45e")
    draw = read("docs/plans/20261206_g6_dev05_first_draw_v1/receipt.json",
                "4cc61628cd5dc6062f9c705959137a903412b906d781ed2ff7dbdad5c1811c1e")
    native = read("docs/verification/20261206_g6_dev05_arm_bindings_v1/bindings-review.json",
                  "fcd72032314c5b34b896817c6b90883f280f703c01f0e5984454b540da35f782")
    fixture = read("docs/verification/20261206_g6_dev05_native_factory_v1/factory-observations.json",
                   "3c535b36fdb99b16222320350ea27ec1bf75fcd8127b920365b14320ef727f94")
    tariff = read("docs/verification/20261129_g6_r4_spend_decision_v1/rates.json",
                  "53dbcfc9bb3f6de60d7d89df00339920b47dfacfc8fa5534e5cac37d10875c83")
    arms = design["order_within_each_unit"]
    groups = design["unit_count"]
    model = design["observation"]["real_model_reference"]
    limits = design["limits_not_permission"]
    native_keys = [(r["unit"], r["arm"]) for r in native["positions"]]
    fixture_keys = [(r["unit"], r["arm"]) for r in fixture["positions"]]
    if not (native_keys == fixture_keys and len(set(native_keys)) == groups * len(arms)
            and [a for _, a in native_keys] == arms * groups and arms[-1] == "full"
            and tariff["model"] == model["chat_model"] and tariff["order"] == ["uncached_input", "cached_input", "output"]
            and draw["status"] == "PREPARED_OFFLINE_ONLY" and draw["slots_executed"] == 0
            and not any(draw["overlap_counts"].values()) and not native["dispatchable"]
            and not fixture["dispatchable"] and not native["native_method_and_transport_bound"]
            and design["authorized_requests"] == design["authorized_spend_usd"] == 0):
        raise ValueError("Decision premises no longer match the frozen design")
    ri, _, ro = map(Decimal, tariff["rates"]["undiscounted"])
    if not ro >= ri >= 0:
        raise ValueError("Cost envelope assumes output is at least as expensive as input")
    levels = {}
    for level, n in (("per_slot", 1), ("per_unit", len(arms)), ("entire_pilot", len(native_keys))):
        bound = limits[level]
        if bound != {k: v * n for k, v in limits["per_slot"].items()}:
            raise ValueError("Resource levels do not reconcile: " + level)
        out = min(bound["budget_tokens"], bound["attempts"] * model["max_completion_tokens"])
        inp = bound["budget_tokens"] - out
        cost = (inp * ri + out * ro) / 1_000_000
        levels[level] = dict(**bound, conditional_input_tokens=inp, conditional_output_tokens=out,
                             archived_scenario_usd=str(cost.quantize(Decimal(".01"), rounding=ROUND_CEILING)))
    return dict(decision="HOLD_NO_DISPATCH", dispatchable=False, formal_N=None,
                authorized_requests=design["authorized_requests"], authorized_usd=design["authorized_spend_usd"],
                pilot_settlement_cap_usd=design["proposed_monetary_cap_usd"], max_parallel_slots=limits["parallel_slots"],
                qualifying_new_pairs=native["new_qualified_pairs_by_control"],
                new_research_slots_executed=native["prospective_research_slots_run"], new_model_calls=native["new_model_calls"],
                positions_reviewed=len(native_keys), native_method_and_transport_bound=native["native_method_and_transport_bound"],
                compatible_fixture_roles=sum(len(r["observed"]["roles"]) for r in fixture["positions"]),
                rate_snapshot_date=tariff["checked_on_shanghai_date"], limits=levels,
                # Full is last. Count only completed earlier units, assuming all earlier slots qualified.
                first_technical_stop_pairs_per_control={str(i): (i - 1) // len(arms)
                                                        for i in range(1, len(native_keys) + 1)})


if __name__ == "__main__":
    print(json.dumps(decision(), indent=2, sort_keys=True, allow_nan=False))
