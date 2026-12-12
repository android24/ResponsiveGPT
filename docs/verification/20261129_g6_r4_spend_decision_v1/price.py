"""Apply recorded public rates to sealed token counts; never contact a provider."""
import argparse
from decimal import Decimal, ROUND_CEILING
from hashlib import sha256
import json
from pathlib import Path


HERE = Path(__file__).resolve().parent
BUDGET = HERE.parent / "20261129_g6_r4_unit_budget_v1" / "budget.json"
BUDGET_SHA = "1bcac4bfadf96104fd002a5bda1361e2594a55a523d4af9f4a71729578306105"
FIELDS = ("prompt", "cached_prompt", "completion")


def checked(path, digest):
    raw = path.read_bytes()
    if sha256(raw).hexdigest() != digest:
        raise ValueError("input digest mismatch: " + path.name)
    return json.loads(raw)


def cost(counts, rates):
    p, c, o = (counts[k] for k in FIELDS)
    if any(type(x) is not int or x < 0 for x in (p, c, o)) or c > p:
        raise ValueError("invalid token counts")
    return ((p - c) * rates[0] + c * rates[1] + o * rates[2]) / 1_000_000


def envelope(all_tokens, attempts, output_per_request, rates):
    if any(type(x) is not int or x <= 0 for x in (all_tokens, attempts, output_per_request)):
        raise ValueError("invalid plan limits")
    if not rates[2] >= rates[0] >= rates[1] >= 0:
        raise ValueError("cost envelope assumes output >= uncached >= cached")
    out = min(all_tokens, attempts * output_per_request)
    value = cost(dict(prompt=all_tokens-out, cached_prompt=0, completion=out), rates)
    return value.quantize(Decimal("0.01"), rounding=ROUND_CEILING)


def estimate(plan_path):
    b = checked(BUDGET, BUDGET_SHA)
    p = checked(plan_path, b["plan_sha256"])
    card = json.loads((HERE / "rates.json").read_bytes())
    binding = p["binding"]
    if (card["host"], card["model"]) != (binding["chat_endpoint"]["host"], binding["chat_model"]):
        raise ValueError("rate card does not match archived service")
    (unit,) = b["historical_complete_units"]
    rows = [r for r in b["historical_complete_slots"].values() if r["unit"] == unit]
    if len(rows) != 5 or {r["arm"] for r in rows} != set(b["reference_caps_by_arm"]):
        raise ValueError("not a complete matched unit")
    full = {k: sum(r[k] for r in rows) for k in FIELDS}
    results = {}
    for name, cols in card["rates"].items():
        rates = tuple(map(Decimal, cols))
        by_arm = {r["arm"]: cost(r,rates) for r in rows}
        if sum(by_arm.values()) != cost(full,rates):
            raise ValueError("arm reconciliation failed")
        results[name] = dict(old_unit_known_usd=str(cost(full,rates)),
                             old_by_arm_usd={arm:str(v) for arm,v in by_arm.items()},
                             r4_partial_known_usd=str(cost(b["r4_live"]["cost"],rates)),
                             conditional_new_upper_usd=str(envelope(p["budgets"]["max_tokens"],
                                p["budgets"]["max_attempts"], binding["max_completion_tokens"], rates)))
    return dict(currency="USD", budget_sha256=BUDGET_SHA, plan_sha256=b["plan_sha256"],
                rates_sha256=sha256((HERE/"rates.json").read_bytes()).hexdigest(), historical_unit=unit,
                historical_counts=full, r4_known_counts={k:b["r4_live"]["cost"][k] for k in FIELDS},
                unresolved_cloud_requests=b["r4_live"]["unresolved"], unverified_invoice=True,
                caps=dict(all_attempts=p["budgets"]["max_attempts"], total_tokens=p["budgets"]["max_tokens"],
                          output_per_chat=binding["max_completion_tokens"], wall_s=p["budgets"]["max_wall_time_s"]),
                scenarios=results, account_hard_limit_verified=False, dispatch_authorized=False)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("archived_plan", type=Path)
    ap.add_argument("output", type=Path)
    args = ap.parse_args()
    result = estimate(args.archived_plan)
    with args.output.open("x") as out:
        json.dump(result, out, indent=2)
        out.write("\n")
