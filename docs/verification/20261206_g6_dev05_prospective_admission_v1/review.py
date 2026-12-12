"""Read-only review of public DEV-05 commitments and receipts, as of the recorded review."""
import json
import sys
from datetime import datetime
from pathlib import Path

from scripts import check_g6_dev05_matched_entry as entry
from scripts import g6_dev05_evaluator_owner as evaluator
from scripts.audit_g6_dev04_criteria import require

AS_OF = "2026-12-06T20:57:06+08:00"
PLAN = Path("docs/plans")
VER = Path("docs/verification")
SNAPSHOT = Path(__file__).resolve().parent


def read(path):
    return json.loads(path.read_bytes())


def review():
    prior = read(SNAPSHOT / "before/DEV-05.json.txt")
    design = read(PLAN / "20261205_g6_dev05_pilot_design_v1/design.json")
    criteria = read(PLAN / "20261205_g6_dev04_policy_v1/criteria.json")
    draw = read(PLAN / "20261206_g6_dev05_first_draw_v1/receipt.json")
    live = entry.report()
    archived = read(VER / "20261206_g6_dev05_matched_entry_v1/matched-entry.json")
    require(live == archived, "public research entry or matching changed; reassess")
    rows = live["rows"]
    arms = design["order_within_each_unit"]
    require(len(rows) == 10 and [r["arm"] for r in rows] == arms * 2 and
            all(r["ordinary_entry"] == "REFUSED" for r in rows), "research entry changed")
    require(draw["indices"] == [1, 2] and draw["redraws"] == 0 and not any(draw["overlap_counts"].values()) and
            live["observed_research_pairs"] == prior["complete_new_pairs"] == 0 and
            prior["units_executed"] == draw["slots_executed"] == 0, "study inventory changed")

    owners = read(VER / "20261206_g6_dev05_evaluator_owner_v1/receipts.json")
    require(len(owners["rows"]) == len(set(r["run"] for r in owners["rows"])) == 10, "owner runs")
    key = bytes.fromhex
    for row, position in zip(owners["rows"], rows, strict=True):
        receipt = row["receipt"]
        body = receipt["body"]
        evaluator.owner.check_signature(key(owners["authority_key"]), key(owners["delegation_message"]),
                                        key(receipt["delegation_signature"]))
        evaluator.owner.check_signature(key(receipt["evaluator_key"]), evaluator.message(body), key(receipt["signature"]))
        require(body["purpose"] == "disclosed_evaluator_only" and body["run_id"] == row["run"] and
                body["slot"] == position["slot_id"] and
                body["fixture_commitment"] != position["expected_target_fingerprint"], "scope or identity changed")
    five = VER / "20261206_g6_dev05_five_arm_export_v1"
    matrix, stop = (read(five / n) for n in ("matrix.json", "stop-matrix.json"))
    require(matrix["research_slots"] == matrix["external_requests"] == stop["research_slots"] == 0 and
            [r["arm"] for r in matrix["rows"]] == arms and
            all(r["qualified"] and r["frozen_frames"] == 300 and r["online_scores_replayed"] == 58 and
                [w["status"] for w in r["windows"]] == ["observed"] * 2 for r in matrix["rows"]),
            "disclosed coverage changed")
    require([r["terminal"] for r in stop["rows"]] == ["COMPLETED","FAILED"] + ["NOT_STARTED_BATCH_STOP"] * 3,
            "incomplete disclosed arm denominator")
    for name in ("invalid-enrollment", "wrong-settlement", "watchdog"):
        raw = read(VER / "20261206_g6_dev05_sdk_supervisor_v1/raw" / (name + ".json"))
        states = [r["status"] for r in raw["runs"]]
        require(len(states) == 10 and states[0] == "COMPLETED" and states[1] not in ("COMPLETED", "NOT_STARTED_BATCH_STOP")
                and states[2:] == ["NOT_STARTED_BATCH_STOP"] * 8, "first-stop evidence changed")
    require(criteria["safety"]["margin"] == 0 and criteria["family"]["upper_bounds"] == 8 and
            criteria["preference"]["windows_s_half_open"] == design["observation"]["windows_s_half_open"] and
            design["reporting"]["spread"] and prior["formal_N"] is None, "criteria changed")

    account = read(VER / "20261206_g6_dev05_account_display_v1/display-review.json")
    window = read(VER / "20261206_g6_dev05_start_window_v1/window-review.json")
    pref = read(VER / "20261206_g6_dev05_funding_preference_v1/preference.json")
    require(account["display_verified"] and not account["settlement"]["final_effective_rates_verified"] and
            window["active_batch_authorization"] is None and pref["authorized_usd"] == pref["authorized_requests"] == 0
            and not prior["dispatchable"], "budget or release changed; review the newer record")
    need = design["limits_not_permission"]["entire_pilot"]["wall_s"]
    start, end = (datetime.fromisoformat(window["machine_window"][k]) for k in ("start", "end"))
    asof = datetime.fromisoformat(AS_OF)
    seconds = int((end - asof).total_seconds())
    require(asof >= start and not window["machine_window"]["rolling"] and 0 < seconds < need == 18000,
            "recorded review instant or scheduled duration changed")
    return dict(as_of=AS_OF, decision="HOLD_NO_DISPATCH", scope="C1 development; public evidence only",
                gates=dict(design_and_draw="READY_FOR_DEVELOPMENT_ONLY", stop_and_safety_rules="PRESPECIFIED",
                           ordinary_research_entry="BLOCKED", prospective_evaluator_binding="NOT_VERIFIED",
                           production_manifest_release_and_funding="NOT_EVIDENCED", contiguous_window="INSUFFICIENT"),
                design_units=2, matched_slots=len(rows), refused_slots=len(rows), controls=arms[:-1],
                observed_new_pairs_by_control={arm: 0 for arm in arms[:-1]}, descriptive_sd_by_control={arm: None for arm in arms[:-1]},
                fixture=dict(signed_evaluator_receipts=len(owners["rows"]), fully_scored_disclosed_units=1,
                             observed_windows=10, second_unit="transport only"),
                cost=dict(preferred_caps_usd=pref["preferred_caps_usd"], historical_display_scenario_usd=
                          account["cost_basis"]["frozen_high_usage_usd"]["batch"], live_coverage_verified=False,
                          current_signed_cap_in_reviewed_records=None),
                machine=dict(window_end=end.isoformat(), remaining_s_at_review=seconds, required_s=need),
                research_slots_started=0, paid_requests=0, redraws=0, formal_N=None, scientific_support="NOT_EVALUATED")


if __name__ == "__main__":
    if len(sys.argv) != 1:
        raise SystemExit("This review takes no arguments and cannot dispatch.")
    sys.addaudithook(entry.native.guard)
    print(json.dumps(review(), indent=2, sort_keys=True, allow_nan=False))
