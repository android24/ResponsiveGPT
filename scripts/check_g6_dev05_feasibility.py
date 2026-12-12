"""Read-only G6 design accounting. No holdout, dispatch, CLI inputs or sample selection."""
import json
import math
import sys

from scipy.stats import t

from scripts.check_g6_dev04_policy import ARMS, DEV03, PIN, POLICY, guard, paired_upper, require, sealed


V = "docs/verification/"
P = "docs/plans/"
SOURCES = {
    "fair": (P+"20261205_g6_fixture_admission_v1/fairness-draft.json", "ed86a3594e2308cf0683f6dca11e5be3f815bd2aaacf9bb9682adc710838f07e"),
    "cal": (V+"20261129_g6_mainline_calibration_v1/calibration.json", "fd30598ae61acc63cebf830a07214a271e438ec1e652ff731aaeaa8d07b46c90"),
    "first": (V+"20261129_g6_r4_unit_budget_v1/budget.json", "1bcac4bfadf96104fd002a5bda1361e2594a55a523d4af9f4a71729578306105"),
    "second": (V+"20261129_g6_r4_unit2_dispatch_v1/review.json", "626b2605b8f714c5023e127286365d3d40fa5e95702dcb4856be7209852f3eb8"),
    "original_batch": (P+"20261129_g6_r4_unit2_dispatch_v1/batch-status.json", "61374e3a5aa7aa515a55042cf89024743372617d1e1e12fe3239f09e163bb700"),
    "supplement": (V+"20261129_g6_r4_unit2_unstarted_v1/review.json", "a8b7a73145b82058388b75e82044a3e257003959381ee58423e6c804eb488b5f"),
    "pair1": (V+"20261129_g6_presend_real_pair_live_v1/terminal-review.json", "486afd48c47eb294b2d70d71cc057bfde09d2955ec2918484dd5714083163634"),
    "pair2": (V+"20261201_g6_pair_0002_live_v1/terminal-review.json", "10c1e0c3fd0e7cdc21693f231913d249f8591d79130603665d7f3e06ac5b9ec7"),
    "fixture": (V+"20261205_g6_fixture_admission_v1/review.json", "13060409f1502ab4115028cf610cbb10bf04c803187a789bdaef899f8fb73394"),
}
PLANS = {
    "second": "20261129_g6_r4_unit2_dispatch_v1",
    "supplement": "20261129_g6_r4_unit2_unstarted_v1",
    "pair1": "20261129_g6_presend_real_pair_v1",
    "pair2": "20261201_g6_presend_real_pair_0002",
}


def pair_counts(units, controls):
    result = {}
    for control in controls:
        intended = [u for u, rows in units.items() if control in rows and "full" in rows]
        complete = [u for u in intended if all(units[u][a]["qualified"] for a in ("full", control))]
        result[control] = {"declared_target_ids": intended, "qualified_target_ids": complete,
                           "not_declared": [u for u in units if u not in intended],
                           "missing_or_incomplete": [u for u in intended if u not in complete]}
    return result


def sd_limit(n, h, alpha):
    require(type(n) is int and n >= 2 and 0 < h and 0 < alpha < 0.5, "invalid precision inputs")
    return h * math.sqrt(n) / float(t.isf(alpha, n-1))


def unit_id(plan, method, arms):
    slots = plan["slots"]
    ids = {s["unit_id"] for s in slots}
    require(plan["candidate"] == method and len(ids) == 1 and len(slots) == len(arms)
            and {s["arm"] for s in slots} == set(arms), "method or declared arms mismatch")
    return ids.pop()


def record(row, qualified=False):
    require(type(qualified) is bool and (not qualified or
            (row["frames"] == 900 and row["status"] == "COMPLETED")), "invalid qualified slot")
    return dict(status=row["status"], frames=row["frames"], qualified=qualified)


def audit():
    sources = dict(SOURCES, criteria=(POLICY, PIN))
    def read(key):
        return json.loads(sealed(*sources[key]))
    policy, fair, cal = (read(k) for k in ("criteria", "fair", "cal"))
    sources["qualified"] = (DEV03, policy["development_basis"]["dev03_review"])
    qualified = read("qualified")["historical"]
    old, second, sup, p1, p2, fixture = (read(k) for k in ("first","second","supplement","pair1","pair2","fixture"))
    arms = [row["arm"] for row in fair["arms"]]
    require(arms == [*ARMS, "full"] and policy["controls"] == ARMS and not fair["dispatchable"]
            and not fixture["external_model_requests"] and not fixture["independent_research_units"]
            and old["candidate_method"] == fair["method"]["method_hash"], "contract mismatch")
    reports = dict(second=second, supplement=sup, pair1=p1, pair2=p2)
    plans = {}
    for key, folder in PLANS.items():
        sources[key+"_plan"] = (P+folder+"/development-plan.json", reports[key]["plan_sha256"])
        plans[key] = read(key+"_plan")
    units = {"dev-cloud-r4-0001": {r["arm"]: record(r) for r in old["r4_live"]["rows"]}}
    uid = unit_id(plans["second"], fair["method"], arms)
    require(unit_id(plans["supplement"], fair["method"], arms[1:]) == uid and uid not in units
            and second["first_slot"]["slot"] == uid+"__fixed_profile"
            and second["complete_pairs"] == 0 and not sup["paired_observed_full_vs"], "supplement identity")
    units[uid] = {r["arm"]: record(r) for r in sup["supplement"]}
    units[uid]["fixed_profile"] = record(second["first_slot"])
    require(all(set(v) == set(arms) for v in units.values()), "incomplete five-arm inventory")
    original = read("original_batch")
    earlier = {r["slot_id"]:r["status"] for r in original["runs"]}
    require(original["plan_sha256"] == second["plan_sha256"] and len(earlier) == len(arms)
            and all(earlier[r["slot_id"]] == ("FAILED" if r["arm"] == "fixed_profile" else "NOT_STARTED_BATCH_STOP")
                    for r in plans["second"]["slots"]), "supplement must not overwrite previously run arms")
    ledgers = {}
    for key, report in (("pair1",p1), ("pair2",p2)):
        uid = unit_id(plans[key], fair["method"], ["full", "fixed_profile"])
        require(uid not in units, "duplicate paired development target")
        units[uid] = {}
        ledgers[uid] = {}
        for row in report["arms"]:
            arm = row["arm"]
            clean = (row["status"] == "COMPLETED" and row.get("technical_review", {}).get("technical_pass")
                     and row.get("frozen_status") == "observed")
            if key == "pair2":
                q = qualified["real_pair_0002"][uid+"__"+arm]
                require(len(q["windows"]) == 2 and math.isclose(q["preference_loss"], row["frozen_value"]),
                        "qualified score mismatch")
            units[uid][arm] = record(row, bool(clean))
            cost = row["cost"]
            ledgers[uid][arm] = dict(chat=row["chat"], embedding=row["local"], known_cloud=row["known_cloud_tokens"],
                local_reserved=cost["local_embedding_reserved_tokens"], cloud_reserved=row["unknown_usage_cloud_reservation"],
                ledger_tokens=cost["known_tokens"]+cost["reserved_tokens"], runner_wall_s=row.get("runner_wall_s"))
        require(set(units[uid]) == {"fixed_profile","full"} and
                report["technical_pair_pass"] == all(row["qualified"] for row in units[uid].values()),
                "terminal status mismatch")
    coverage = pair_counts(units, ARMS)
    require(all(len(r["qualified_target_ids"]) < 2 for r in coverage.values()),
            "new variance evidence: re-review applicability before sizing")

    precision = cal["precision_design"]
    capacity, h = precision["capacity_not_formal_N"], precision["target_halfwidth"]
    delta, alpha = policy["preference"]["delta"], policy["family"]["endpoint_alpha"]
    require(2*h == delta and math.isclose(sd_limit(capacity,h,alpha), precision["max_paired_sd_at_capacity"]),
            "precision anchor changed")
    intervals = {r["arm"]: r["observed_only_rescore"]["identification_interval"] for r in p1["arms"]}
    f, c = intervals["full"], intervals["fixed_profile"]
    paired = [f[0]-c[1], f[1]-c[0]]
    width = paired[1]-paired[0]
    caps = fair["common"]["comparison_caps"]
    per_slot = {**old["reference_caps_by_arm"]["full"]}
    total = dict(attempts=caps["total"]["max_attempts"], budget_tokens=caps["total"]["max_tokens"],
                 wall_s=caps["total"]["max_wall_time_s"])
    require(total == old["reference_caps_unit"] == {k: len(arms)*v for k,v in per_slot.items()}
            and all(old["reference_caps_by_arm"][a] == per_slot for a in arms)
            and caps["wall_s_per_arm"] == per_slot["wall_s"]
            and fair["common"]["public_inputs"]["run_limits"]["max_tokens"] == per_slot["budget_tokens"]
            and fair["common"]["public_inputs"]["run_limits"]["max_attempts"] == per_slot["attempts"]
            and caps["total"]["max_parallel_slots"] == 1, "resource envelope mismatch")
    return {
        "status": "DEV05_HOLD_NO_GO_FORMAL", "method_sha256": fair["method"]["method_hash"],
        "sources": {p:hsh for p,hsh in sources.values()}, "units_by_declared_target": units,
        "coverage_not_pooled_for_inference": coverage, "paired_sd_by_control": dict.fromkeys(ARMS),
        "unit2_original_then_supplement": [earlier, {r["slot"]:r["status"] for r in sup["supplement"]}],
        "excluded": {"legacy_other_method_units": cal["scope"]["historical_full_version_units"],
                     "public_fixture_slots": len(qualified["public_five"]), "mechanism_slots": len(qualified["write_eight"])},
        "precision": {"target_halfwidth": h, "capacity_not_formal_N": capacity,
            "design_grid": {n: {"max_sd_for_halfwidth": sd_limit(n,h,alpha),
                        "safety_upper_no_discordance": paired_upper(n,0,0,policy["family"]["safety_tail_alpha"])}
                        for n in (16,32,64,128,capacity)},
            "pair1_historical_partial_stress_only": {"loss_difference_interval":paired,
                "one_interval_width":width, "width_contribution_at_capacity":width/capacity,
                "width_budget_at_capacity":delta*capacity, "min_n_for_width_alone":math.ceil(width/delta)}},
        "resources": {"per_arm_reference_not_authorization": {a:per_slot for a in arms},
            "one_serial_five_arm_reference": total, "two_units_arithmetic_only": {k:2*v for k,v in total.items()},
            "real_two_arm_ledgers_separate": ledgers, "fixture_simulated_chat_not_real_usage":
                {a:fixture["arms"][a]["simulated_posts"] for a in arms},
            "historical_pair_batch_wall_s": {"pair1":p1["wall_elapsed_s"], "pair2":p2["wall_elapsed_s"]},
            "other_real_stops_unsettled_cloud_tokens_separate": {
                "r4_first":old["r4_live"]["cost"]["other_reserve"],
                "r4_second_original":second["first_slot"]["unknown_usage_cloud_reservation"],
                "r4_second_supplement":sum(r["unknown_usage_cloud_reservation"] for r in sup["supplement"])},
            "monetary_budget_authorized": None},
        "unmet": ["No contrast has 2 independent qualified R4 pairs; paired upper-endpoint SD not established.",
                  "No prospective iid sampling and missingness/t-approximation basis at a justified N.",
                  "Reference caps are not an authorized formal budget; operator time, rates and aggregate affordability not locked."],
        "stops": {"before_start":"NO-GO without variance/precision, sampling basis, complete budget, immutable manifest and authorization",
            "within_batch":fair["accounting"]["stop_policy"], "collision":fair["common"]["collision_rule"],
            "declared_denominator":"Preserve failed and never-started slots; do not infer event-free missing tails.",
            "sequential":"No interim efficacy/futility looks, sample replacement, favorable-seed extension or borrowing caps.",
            "unresolved":"Stop, retain consumed and reserved resources; never resend an ambiguous outstanding call."},
        "next_evidence":"Design-only: two fresh complete independent five-arm development units are a mathematical floor for one SD per arm from a single five-arm protocol, not sufficient precision or run authorization.",
        "formal_N":None, "g7_allowed":False, "model_calls":0, "new_units":0, "formal_outcomes_read":False}


if __name__ == "__main__":
    sys.addaudithook(guard)
    print(json.dumps(audit(), indent=2, sort_keys=True, allow_nan=False))
