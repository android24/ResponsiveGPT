"""Reconcile the completed public mechanical batch without rerunning a model."""
from contextlib import closing
import gzip
import hashlib
import json
from pathlib import Path
import sqlite3
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "src")]
from scripts import qualify_g6_presend_v2 as gate


def read(path):
    return json.loads(path.read_bytes())


def inventory(folder):
    # SQLite shared memory is process-local. A nonempty WAL would contain evidence.
    members = []
    for file in sorted(folder.rglob("*")):
        if not file.is_file():
            continue
        if file.name.endswith("-wal"):
            gate.require(file.stat().st_size == 0, "uncheckpointed WAL: " + file.name)
            continue
        if file.name.endswith("-shm"):
            continue
        digest = hashlib.sha256(file.read_bytes()).hexdigest()
        members.append(f"{digest}  {file.relative_to(folder).as_posix()}\n")
    return {"members": len(members), "sha256": hashlib.sha256("".join(members).encode()).hexdigest()}


@gate.fixture_only()
def review():
    folder = ROOT / "runs/g6_public_fixture_admission_v1"
    path = folder / "development-plan.json"
    batch = gate.preflight(path)
    plan = gate.native.contract.validate_plan(path)
    public = gate.fairness.sealed_json(folder / plan["targets"], gate.native.presend.TARGETS_SHA)
    target = public["targets_by_unit"][gate.native.presend.UID]
    status = read(folder / "offline-status.json")
    check = gate.require
    check(batch.report() == read(HERE / "preflight.json"), "preflight drift")
    check(status["plan_sha256"] == batch.plan_sha and status["contract_sha256"] == batch.contract_sha
          and status["status"] == "OFFLINE_QUALIFIED" and not (folder / "authorization.json").exists(),
          "not a successfully completed offline batch")
    check(status["slots"] == {s.arm:"VERIFIED" for s in batch.slots}
          and [r["arm"] for r in status["results"]] == list(gate.fairness.ARMS), "wrong denominator/order")
    arms = {}
    for slot, receipt in zip(batch.slots, status["results"], strict=True):
        p = folder / "runs" / slot.sid
        cfg = read(p / "config.json")
        check(gate.canonical(cfg) == slot.config, "constructor input drift: " + slot.arm)
        summary = read(p / "summary.json")
        check(summary["technical_complete"] and summary["frozen_store_unchanged"] and
              summary["frozen_state_checks"] == 300 and not summary["claim_supported"], "frozen state")
        with gzip.open(p / "trajectory.jsonl.gz") as stream:
            rows = list(map(json.loads, stream))
        check([r["source_frame"] for r in rows] == list(range(900)), "physical frame denominator")
        score = gate.native.score_frozen_phase(cfg["users"][0], rows, targets=target, initial_gap_m=slot.gap)
        check(score == read(p / "offline-frozen-score.json") and score["observed_window_count"] == 2
              and score["safety"]["observed_frames"] == 300, "frozen rescore")
        db = p / "evaluation/scores.sqlite"
        wal = db.with_name(db.name + "-wal")
        check(not wal.exists() or wal.stat().st_size == 0, "uncheckpointed evaluation database")
        with closing(sqlite3.connect(db.as_uri() + "?mode=ro&immutable=1", uri=True)) as conn:
            delivered = conn.execute("SELECT decision_id,result FROM deliveries ORDER BY arrived_at").fetchall()
        adapt_status = "pending" if slot.arm == "fixed_profile" else "queued"
        expected = [(f"episode:{ep}:frame:{ep*300+i}", "withheld_frozen_evaluation" if ep == 2 else adapt_status)
                    for ep in range(3) for i in (0,60,120,180)]
        check([(i,json.loads(v)["status"]) for i,v in delivered] == expected,
              "feedback clock mismatch: " + slot.arm)
        posts = {}
        for role in ("fast", "slow"):
            events = [json.loads(s)["attempt_id"] for s in (p / f"wire-{role}.jsonl").read_text().splitlines()]
            check(len(set(events)) == len(events) == receipt["synthetic_posts"][role], "wire count")
            posts[role] = len(events)
        check(receipt["one_injected_recovery_per_role"] and receipt["matched_cost"] and receipt["matched_frozen_score"]
              and receipt["matched_frames"] == 900, "reference comparison incomplete")
        arms[slot.arm] = dict(frames=len(rows), frozen_checks=summary["frozen_state_checks"],
                              adapt_opportunities=8, adapt_status=adapt_status,
                              frozen_withheld=4, simulated_posts=posts, observed_windows=2)
    return dict(engineering="PASS_DISCLOSED_FIXTURE_ONLY", scientific_claims="NOT_EVALUATED",
                independent_research_units=0, external_model_requests=0, plan_sha256=batch.plan_sha,
                raw_inventory=inventory(folder),
                contract_sha256=batch.contract_sha, arms=arms,
                frames=sum(a["frames"] for a in arms.values()),
                frozen_checks=sum(a["frozen_checks"] for a in arms.values()),
                simulated_posts=sum(sum(a["simulated_posts"].values()) for a in arms.values()))


if __name__ == "__main__":
    print(json.dumps(review(), indent=2))
