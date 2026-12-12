"""Reproduce a non-executable resource proposal from fixed, disclosed inputs only."""
from decimal import Decimal as D, ROUND_CEILING
from hashlib import sha256
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
PINS = {
    "docs/plans/20261205_g6_dev05_pilot_design_v1/design.json":
        "43513a701e84bc8faed6349e93d24e0acc4d0d82ac6ef2cea4979b92ef5ef45e",
    "docs/verification/20261129_g6_r4_unit_budget_v1/budget.json":
        "1bcac4bfadf96104fd002a5bda1361e2594a55a523d4af9f4a71729578306105",
    "docs/verification/20261205_g6_dev05_feasibility_v1/feasibility.json":
        "bc25719990b858204fe3d98196ad7c97f8b3b5873a4b1e515cbd67abcbc78a62",
    "docs/verification/20261206_g6_dev05_pilot_decision_v1/decision.json":
        "b97ba68e48d5a804abb5252d53462d5612ef2c5b987fdb42fa26f5bfb1d085ca",
    str((HERE/"public-pricing.json").relative_to(ROOT)):
        "6c026a17baca6c838ecc8a847530d47ab2465f8fa97320275e68dec51433bc67",
}


def check(ok, reason):
    if not ok:
        raise ValueError(reason)


def read(path, pin):
    path = ROOT/path
    check(path == path.resolve(), "redirected review source")
    raw = path.read_bytes()
    check(sha256(raw).hexdigest() == pin, "changed source: " + str(path))
    return json.loads(raw, parse_float=D)


def cost(inp, out, rates):
    ri, ro = (D(rates[k]) for k in ("input", "output"))
    check(0 <= ri <= ro and min(inp, out) >= 0, "invalid cost envelope")
    return (inp*ri + out*ro)/1_000_000


def cents_up(value):
    return str(value.quantize(D(".01"), rounding=ROUND_CEILING))


def proposal():
    design, history, feasibility, old, prices = [read(k, v) for k,v in PINS.items()]
    model = design["observation"]["real_model_reference"]
    arms = design["order_within_each_unit"]
    n = design["unit_count"]
    check(prices["model"] == model["chat_model"] and n == 2 and len(set(arms)) == len(arms) == 5
          and arms[-1] == "full" and design["limits_not_permission"]["parallel_slots"] == 1
          and design["authorized_requests"] == design["authorized_spend_usd"] == 0
          and not prices["account_tariff_verified"], "scope drift")
    levels = {}
    for k, count in (("per_slot",1), ("per_unit",len(arms)), ("entire_pilot",n*len(arms))):
        limits = design["limits_not_permission"][k]
        check(limits == {key: val*count for key,val in design["limits_not_permission"]["per_slot"].items()},
              "inconsistent limits")
        out = min(limits["budget_tokens"], limits["attempts"]*model["max_completion_tokens"])
        inp = limits["budget_tokens"] - out
        upper = cents_up(cost(inp, out, prices["higher_display"]))
        check(upper == old["limits"][k]["archived_scenario_usd"], "old envelope disagrees")
        levels[k] = dict(**limits, input_scenario_tokens=inp, output_scenario_tokens=out,
                         proposed_upper_usd=upper, tighter_alternative_usd=str(10*count),
                         lower_display_scenario_usd=cents_up(cost(inp,out,prices["lower_display"])))

    # One intact earlier unit for workload planning, not five independent observations.
    unit, = history["historical_complete_units"]
    rows = [r for r in history["historical_complete_slots"].values() if r["unit"] == unit]
    check(len(rows) == len(arms) and {r["arm"] for r in rows} == set(arms), "historical membership")
    check(all(r["known_tokens"] == r["prompt"] + r["completion"] and r["other_reserve"] == 0
              for r in rows), "unsettled or inconsistent reference")
    inp = sum(r["prompt"] for r in rows)
    out = sum(r["completion"] for r in rows)
    wall = sum(r["wall_s"] for r in rows)
    check(abs(wall - history["historical_complete_units"][unit]["wall_s"]) < D(".001"), "clock mismatch")
    reference = dict(unit=unit, prior_version_only=True, known_cloud_input=inp, known_cloud_output=out,
                     attempts=sum(r["attempts"] for r in rows), known_chat=sum(r["chat"] for r in rows),
                     local_embedding=sum(r["embeddings"] for r in rows), five_slot_seconds=str(wall),
                     five_slot_reference_usd=str(cost(inp,out,prices["higher_display"])),
                     ten_slot_extrapolation_usd=str(n*cost(inp,out,prices["higher_display"])),
                     ten_slot_extrapolation_hours=str(round(n*wall/3600,3)))
    resources = feasibility["resources"]
    interrupted = resources["real_two_arm_ledgers_separate"]["dev-cloud-r4-presend-pair-0001"]["fixed_profile"]
    check(interrupted["cloud_reserved"] > 0, "lost adverse reference")
    return dict(schema="dev05_funding_discussion_only_v1", status="HOLD_NO_DISPATCH",
                dispatchable=False, authorized_requests=0, authorized_usd=0, selected_option=None,
                live_caps_usd=None, account_rate=None, new_units_opened=0, formal_N=None,
                opportunities_per_control={a:n for a in arms if a != "full"}, declared_slots=n*len(arms),
                order_within_unit=arms, levels=levels, earlier_five_arm_resource_reference=reference,
                historic_interrupted_fixed_known_cloud_tokens=interrupted["known_cloud"],
                historic_interrupted_fixed_unsettled_cloud_token_reservation=interrupted["cloud_reserved"],
                first_stop=design["stopping"], input_sha256=PINS)


if __name__ == "__main__":
    if len(sys.argv) != 1:
        raise SystemExit("Fixed offline budget review. No run, approval or provisioning mode.")
    print(json.dumps(proposal(), sort_keys=True, indent=2, allow_nan=False))
