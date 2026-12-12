"""Requalify disclosed development receipts, not admission to a model study."""
import gzip
import json
import os
import sqlite3
import sys
from contextlib import closing
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path[:0] = [str(ROOT / "src"), str(ROOT)]
FIX = ROOT / "docs/plans/20261129_g6_presend_integration_v1"
LIVE = ROOT / "docs/plans/20261201_g6_presend_real_pair_0002"
V = ROOT / "docs/verification"


def guard(event, args):
    if event in {"socket.connect", "socket.getaddrinfo", "socket.sendto", "socket.bind"}:
        raise PermissionError("network prohibited in DEV-01 audit")
    if event == "open" and isinstance(args[0], (str, bytes)):
        path = Path(os.fsdecode(args[0]))
        if "20261108_g6_holdout_pool_v1" in path.parts or path.name == ".env":
            raise PermissionError("private settings and formal pool excluded")


def require(ok, msg):
    if not ok:
        raise ValueError(msg)


def read(p):
    return json.loads(p.read_bytes())


def main():
    from responsivegpt.application import g6_cloud_contract as c, g6_presend_pair as pair
    from responsivegpt.application import g6_presend_plan as presend, g6_window_candidate as writer
    from responsivegpt.application.g6_matched_controls_v2 import ARMS
    from responsivegpt.application.longitudinal_risk import controller
    from responsivegpt.evaluation.staged_preference import score_frozen_phase

    sources = c.source_hashes()
    used = {}

    def sealed(p, want):
        h = c.sha(p)
        require(h == want, "sealed member changed: " + str(p))
        used[str(p.relative_to(ROOT))] = h
        return p

    seal = read(sealed(ROOT / pair.INTEGRATION, pair.INTEGRATION_SHA))
    terminal = read(sealed(V / "20261201_g6_pair_0002_live_v1/manifest.json",
                           "6f270a7da0c45f87d1768bb39c85aeea53bd6c40043f435eedd4fec49628a1f2"))

    def member(p):
        return sealed(p, seal["raw"][str(p.relative_to(ROOT))])

    path = FIX / "development-plan.json"
    old = read(sealed(path, seal["plan_sha256"]))
    live = read(sealed(LIVE / "development-plan.json", terminal["plan_sha256"]))
    require(old["candidate"] == live["candidate"] == writer.method_contract(), "R4 method identity")
    require(old["scope"] == presend.SCOPE and live["scope"] == pair.SCOPE, "different study scopes")
    require([s["arm"] for s in old["slots"]] == list(ARMS), "fixture arm set/order")
    require([s["arm"] for s in live["slots"]] == list(pair.ARMS) == ["full", "fixed_profile"],
            "re-evaluate real dispatch coverage")
    require(not old["presend"]["cloud_inference_allowed"], "fixture is not live admission")
    try:
        presend.no_paid_entry(old)
    except PermissionError:
        pass
    else:
        raise ValueError("fixture accepted live dispatch")

    def drift(plan):
        previous = plan["source_sha256"]
        return dict(bound=len(previous), changed=sorted(k for k in previous.keys() & sources.keys()
                                                       if previous[k] != sources[k]),
                    removed=sorted(previous.keys()-sources.keys()), added=sorted(sources.keys()-previous.keys()))

    refusals = {}
    for label, old_path in (("fixture", path), ("pair_0002", LIVE / "development-plan.json")):
        try:
            c.validate_plan(old_path)
        except PermissionError as exc:
            require(str(exc) == "Development source identity drift", f"{label}: unexpected refusal: {exc}")
            refusals[label] = str(exc)
        else:
            raise ValueError(f"{label}: reassess the active admission before using this historical audit")

    status = read(member(FIX / "offline-status.json"))
    require(status["status"] == "OFFLINE_QUALIFIED" and
            [r["arm"] for r in status["results"]] == list(ARMS), "archived fixture did not finish")
    targets = read(member(FIX / "evaluation-inputs.json"))["targets_by_unit"]
    ticket = member(FIX / "offline-fixture.json")
    baseline = None
    rows = {}
    for slot in old["slots"]:
        arm, sid = slot["arm"], slot["slot_id"]
        root = FIX / "runs" / sid
        cfg = c.normalize_config(slot["public_execution"], binding=old["binding"], plan_path=path,
                                 plan_sha256=c.sha(path), authorization_path=ticket,
                                 authorization_sha256=c.sha(ticket), slot_id=sid)
        require(cfg == read(member(root / "config.json")), arm + ": current normalized inputs differ")
        require(cfg["feedback_program"] == "P1" and
                (cfg["reasoning_mode"], cfg["update_rule"]) ==
                (("structured", "risk_conditioned") if arm == "full" else ("direct", "transparent")),
                arm + ": undeclared method difference")
        entry = read(member(root / "candidate-entry.json"))
        require(entry["effective_method"] == (writer.METHOD if arm == "full" else arm), arm + ": method")
        study = read(member(root / "study.json"))
        common = ({k:v for k,v in cfg.items() if k not in ("reasoning_mode", "update_rule", "g6_binding")},
                  {k:v for k,v in study.items() if k != "arm"}, cfg["g6_binding"]["binding"])
        if baseline is None:
            baseline = common
        require(common == baseline, arm + ": unequal common inputs, caps or schedule")

        db = member(root / "evaluation/scores.sqlite")
        require(not db.with_name(db.name+"-wal").exists(), "uncheckpointed evaluation database")
        with closing(sqlite3.connect(db.as_uri()+"?immutable=1&mode=ro", uri=True)) as conn:
            deliveries = conn.execute("SELECT decision_id,body,result FROM deliveries ORDER BY arrived_at").fetchall()
        expected = [(f"episode:{ep}:frame:{ep*300+i}", ep == 2) for ep in range(3) for i in (0,60,120,180)]
        require([(i,json.loads(r)["status"] == "withheld_frozen_evaluation") for i,_,r in deliveries] == expected,
                arm + ": feedback opportunity or frozen delivery drift")
        require(all(json.loads(body)["source"] == "controlled_simulation" and
                    json.loads(body)["user_id"] == cfg["users"][0] and
                    json.loads(body)["target_decision_id"] == i for i,body,_ in deliveries), arm + ": feedback owner")

        with gzip.open(member(root / "trajectory.jsonl.gz")) as stream:
            trajectory = list(map(json.loads, stream))
        require([r["source_frame"] for r in trajectory] == list(range(900)), arm + ": missing frames")
        frozen_profiles = {(s["profile_version"], s["profile_hash"]) for s in
                           (r["execution"]["effective_snapshot"] for r in trajectory[600:])}
        require(len(frozen_profiles) == 1, arm + ": persistent profile changed while frozen")
        version, _ = next(iter(frozen_profiles))
        for item in trajectory:
            e = item["execution"]
            control = controller(e["observation"], e["effective_snapshot"]["values"], bias=e["bias_mps2"])
            require(control == e["controller"] and control["risk"] == e["risk"] and
                    control["final_accel_mps2"] == e["decision_result"]["final_accel_mps2"],
                    f"{arm}: shared control mismatch at {item['source_frame']}")
        score = score_frozen_phase(cfg["users"][0], trajectory, targets=targets[slot["unit_id"]],
                                   initial_gap_m=slot["evaluation_initial"]["gap_m"])
        require(score == read(member(root / "offline-frozen-score.json")) and score["status"] == "observed"
                and score["safety"]["observed_frames"] == 300, arm + ": frozen score or safety disagreement")
        summary = read(member(root / "summary.json"))
        require(summary["technical_complete"] and summary["frozen_store_unchanged"]
                and summary["frozen_state_checks"] == 300, arm + ": freeze receipt")
        rows[arm] = dict(controller_frames=900, adapt_deliveries=8, withheld=4, freeze_checks=300,
                         frozen_profile_version=version,
                         observed_windows=score["observed_window_count"], frozen_loss=score["value"])

    stopped = read(V / "20261129_g6_r4_unit2_unstarted_v1/review.json")
    require(stopped["original_declared_comparisons"] == 4 and stopped["paired_observed_full_vs"] == []
            and stopped["prior_fixed_profile"] == "failed_385_of_900_not_retried"
            and [(s["arm"],s["status"],s["frames"]) for s in stopped["supplement"]] ==
            [(a,"FAILED" if i == 0 else "NOT_STARTED_BATCH_STOP",255 if i == 0 else 0)
             for i,a in enumerate(ARMS[1:])], "failed/unstarted denominator changed")
    return dict(fixture=rows, current_source_count=len(sources), fixture_source_delta=drift(old),
                real_pair_source_delta=drift(live), real_pair_arms=list(pair.ARMS), historical_refusals=refusals,
                absent_from_real_pair=[a for a in ARMS if a not in pair.ARMS],
                historical_stopped_complete_pairs="0/4, separate unit",
                scope="archived mechanical fixture rescored by current code; not a new run or authorization",
                verdict="PARTIAL_COVERAGE_DEV01_HOLD", verified_members=used)


if __name__ == "__main__":
    sys.addaudithook(guard)
    print(json.dumps(main(), indent=2, sort_keys=True))
