"""Verify slot membership, budget and completeness against the native terminal files."""
from hashlib import sha256
import json
from pathlib import Path
from status import FOLDER, HERE, snapshot


def read(p):
    return json.loads(p.read_bytes())


def digest(p):
    return sha256(p.read_bytes()).hexdigest()


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def verify():
    state = read(FOLDER / "batch-status.json")
    plan = read(FOLDER / "development-plan.json")
    observed = snapshot()
    parent = FOLDER.with_name("20261129_g6_r4_unit2_dispatch_v1")
    prior = read(parent / "batch-status.json")
    require(plan["continuation"]["source_plan_sha256"] == digest(parent/"development-plan.json") and
            plan["continuation"]["terminal_sha256"] == digest(parent/"batch-status.json"), "parent identities")
    require(state["pending"] == 0 and state["plan_sha256"] == observed["plan_sha256"] ==
            digest(FOLDER / "development-plan.json") and
            state["authorization_sha256"] == digest(FOLDER / "authorization.json"), "batch identity/terminal state")
    old_cost = prior["runs"][0]["cost"]
    attempts = old_cost["attempts"]
    tokens = old_cost["known_tokens"] + old_cost["reserved_tokens"]
    pairs, complete = [], set()
    report = []
    for slot, record, counters in zip(plan["slots"], state["runs"], observed["rows"], strict=True):
        sid = slot["slot_id"]
        require(sid == record["slot_id"] == counters["slot"] and slot["arm"] != "fixed_profile", "slot identity")
        directory = FOLDER / "runs" / sid
        row = dict(arm=slot["arm"], **counters)
        report.append(row)
        if record["status"].startswith("NOT_STARTED"):
            require(not directory.exists() and not (FOLDER/(sid+".started.consumed.json")).exists(), "not-started evidence")
            continue
        require(record["status"] != "STARTED_WITHOUT_FINAL_STATUS", "batch is still running")
        cost = record.get("cost")
        result = directory / "g6-development-result.json"
        if cost is not None:
            require(cost["attempts"] == counters["local"] + counters["chat"], "request ledger")
            attempts += cost["attempts"]
            tokens += cost["known_tokens"] + cost["reserved_tokens"]
        if result.exists():
            data = read(result)
            summary, frozen = data["summary"], data["frozen_evaluation"]
            require(data["arm"] == slot["arm"] and data["unit_id"] == slot["unit_id"]
                    and not data["formal_result"] and data["scientific_support"] == "NOT_EVALUATED"
                    and summary["source_frames"] == counters["frames"], "result identity/denominator")
            row.update(stop=summary["status"], frozen_checks=summary["frozen_state_checks"],
                       frozen_status=frozen["status"], frozen_loss=frozen["value"], safety=frozen["safety"])
        if record["status"] == "COMPLETED":
            require(result.exists() and summary["technical_complete"] and counters["frames"] == 900
                    and row["frozen_checks"] == 300 and cost["unresolved_requests"] == 0, "incomplete success")
            if frozen["status"] == "observed" and frozen["value"] is not None:
                complete.add(slot["arm"])
    if "full" in complete:
        pairs = sorted(complete - {"full"})
    require(attempts <= 3000 and tokens <= 10000000, "original cumulative resource ceilings")
    return dict(at=observed["at"], plan_sha256=state["plan_sha256"], supplement=report,
                prior_fixed_profile="failed_385_of_900_not_retried", parent_unknown_cloud_reservation=19724,
                total_attempts_including_old=attempts, known_plus_reserved_tokens_including_old=tokens,
                paired_observed_full_vs=pairs, original_declared_comparisons=4,
                scientific_support="NOT_EVALUATED", terminal_batch=state["runs"][-1]["status"])


if __name__ == "__main__":
    result = verify()
    with (HERE / "review.json").open("x") as out:
        print(json.dumps(result, indent=2), file=out)
    print(json.dumps(result, indent=2))
