"""Independent, read-only reconstruction of the fixed wiring fixture (no dispatch)."""
from collections import Counter
from contextlib import closing
import json
import sqlite3

from fixture import ARMS, INITIAL, PROFILE, RAW, TARGET, USER
from responsivegpt.application import g6_window_candidate as r4
from responsivegpt.application.effective_snapshot import EffectiveSnapshot
from responsivegpt.application.g6_sc1 import ARRIVAL, FIRST, SPEED, WINDOW
from responsivegpt.domain.preference_state import PARAMETERS, content_hash
from responsivegpt.evaluation.preference_fixed_windows import _physical_row
from responsivegpt.infrastructure.execution_store import unpack_body
from responsivegpt.simulation.feedback_evaluator import ControlledEvaluator
from responsivegpt.simulation.g6_sc1_score import audit_window_actions, score_window


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def rows(path, query):
    with closing(sqlite3.connect(path.as_uri()+"?mode=ro&immutable=1", uri=True)) as db:
        db.row_factory = sqlite3.Row
        return list(db.execute(query))


def read(path):
    return json.loads(path.read_bytes())


def body(row):
    value = unpack_body(row["body"])
    require(content_hash(value) == row["body_hash"], "journal digest")
    return value


def verify_arm(arm):
    root = RAW/arm
    journal, pref, evaluation = root/"execution.sqlite", root/"preferences.sqlite", root/"evaluation/scores.sqlite"
    cfg, summary, freeze = [read(root/f) for f in ("config.json","summary.json","freeze-capsule.json")]
    binding = read(root/"sc1-binding.json")
    identity = binding["identity"]
    require(content_hash(identity) == binding["sha256"] and identity["arm"] == arm and
            identity["wiring"] == r4.digest(r4.ROOT/"src/responsivegpt/application/g6_sc1_runner.py") and
            identity["adapter"] == r4.digest(r4.ROOT/"src/responsivegpt/application/g6_sc1.py") and
            identity["binding"]["run_id"] == summary["run_id"] == freeze["run_id"] and
            cfg["initial"] == INITIAL and cfg["initial_preferences"] == {USER:PROFILE} and
            read(root/"evaluation/targets.json")["targets"] == {USER:TARGET}, "fixture/owner identity")
    require(summary["technical_complete"] and summary["frozen_store_unchanged"] and
            summary["frozen_state_checks"] == 300 and not summary["cost"]["unresolved_requests"] and
            r4.digest(pref) == freeze["preference_store_sha256"], "handoff or unresolved request")
    models = Counter(json.loads(line)["request"]["model"] for line in (root/"provider_calls.jsonl").read_text().splitlines())
    require(set(models) == {"contract-local-v1","contract-embedding-v1"} and
            sum(models.values()) == summary["cost"]["attempts"], "non-fixture transport")
    base = {r["frame_id"]:body(r) for r in rows(journal,"SELECT * FROM phases WHERE phase='checked'")}
    actual = {r["frame_id"]:body(r)["execution"] for r in rows(journal,"SELECT * FROM phases WHERE phase='outcome'")}
    require(set(base) == set(actual) == set(range(900)), "missing frame")
    versions = {r["version"]:json.loads(r["body"]) for r in rows(pref,"SELECT * FROM versions")}
    require(versions[0] == PROFILE and not rows(pref,"SELECT 1 FROM audits WHERE action IN ('intent_revoked','intent_expired')"),
            "unexpected fixture state")
    safety, prefix, active, held = Counter(), [], [], 0
    for f in range(900):
        b, t = base[f], actual[f]
        obs = _physical_row(t, USER)
        s = EffectiveSnapshot.from_dict(b["effective_snapshot"])
        v = EffectiveSnapshot.from_dict(t["effective_snapshot"])
        sc, act = t["sc1"], t["outcome"]
        require(obs.source_frame == f and sc["base_snapshot"] == b["effective_snapshot"] and
                sc["base_decision"] == b["decision_result"] and v.effective_hash == sc["control_hash"] and
                v.profile_hash == s.profile_hash and v.profile_version == s.profile_version and
                s.values == versions[s.profile_version] and t["bias_origin"] == b["bias_origin"] and
                not any(x.startswith("sc1:") for x in s.composition_reasons), "control view leaked upstream")
        require(b["sc1_arbiter"] == dict(frozen=f>=600,active_intent_ids=[],explicit_veto=False),
                "unexpected arbiter permission")
        if sc["offset"] != 0:
            active.append(f)
            require(ARRIVAL <= f < ARRIVAL+WINDOW and arm != "A" and s.profile_version == 0 and
                    sc["source"] == ("P1:"+FIRST if arm == "B" else "public_window:0"), "late or foreign offset")
        else:
            require(s.effective_hash == v.effective_hash and
                    abs(act["executed_accel_mps2"]-b["decision_result"]["final_accel_mps2"]) <= 1e-9, "residual action")
        require(v.values == {**s.values, SPEED:s.values[SPEED]+sc["offset"]} and
                (arm == "B" or sc["evidence_digest"] is None), "unexpected execution authority")
        if b["bias_origin"]:
            origin = b["bias_origin"]
            at = round(origin["source_time_s"]*5)
            require(origin["proposal"]["snapshot_hash"] == base[at]["effective_snapshot"]["effective_hash"],
                    "held or cached proposal references compensated view")
            held += at < f
        if f < ARRIVAL:
            prefix.append([t["observation"], s.effective_hash, t["bias_mps2"], act["executed_accel_mps2"], act["after"]])
        safety.update(dict(collision=bool(act["collision"]), hard_violation=t["decision_result"]["compliance"]=="violation",
                           unknown=t["risk"]["validity"]!="valid", infeasible=t["risk"]["feasibility"]=="known_infeasible",
                           intervention="common_constraint_projection" in t["controller"]["intervention_reasons"],
                           terminated=bool(act["terminal"])))
    receipts = {r["decision_id"]:body(r) for r in rows(evaluation,"SELECT * FROM receipts")}
    ledger = {r["feedback_id"]:r for r in rows(pref,"SELECT * FROM feedback")}
    gates = read(root/"cw1.json")
    events = []
    for row in rows(evaluation,"SELECT * FROM deliveries ORDER BY arrived_at"):
        event = body(row)
        fid, did = event["feedback_id"], event["target_decision_id"]
        kind, start = fid.split(":")[0], int(did.split(":")[-1])
        evaluator = ControlledEvaluator({USER:TARGET}, program=kind)
        score = evaluator.score(USER,[actual[f] for f in range(start,start+15)],required_frames=15)
        snap = base[start]["effective_snapshot"]
        idx = sorted(PARAMETERS).index(gates["request"]["dimension"]) if kind == "P2" else start%300//5
        require(receipts[did]["score"] == score and receipts[did]["source_snapshot_hash"] == snap["effective_hash"] and
                evaluator.feedback(user_id=USER, decision_id=did, source_snapshot=snap, window_score=score,
                                   observed_at_s=(start+15)/5, query_index=idx) == event, "feedback/outcome mismatch")
        if start >= 600:
            require(fid not in ledger and json.loads(row["result"])["status"] == "withheld_frozen_evaluation","freeze leak")
        else:
            require(body(ledger[fid]) == event, "missing learned delivery")
        events.append(event)
    require([int(e["target_decision_id"].split(":")[-1]) for e in events] ==
            [0,60,120,180,300,360,420,480,600,660,720,780] and len(ledger)==8, "missing feedback")
    answer, request = gates["answer"], gates["request"]
    commits = [json.loads(r["body"]) for r in rows(pref,"SELECT body FROM audits WHERE action='proposal_committed'")]
    require(len(commits) == max(versions) == 1 and commits[0]["result"]["scope"] == "persistent" and
            commits[0]["proposal"]["evidence_ids"] == [answer["id"]] and
            answer["digest"] == ledger[answer["id"]]["body_hash"] and request["sign"] == answer["sign"] and
            versions[1] == {**PROFILE,SPEED:PROFILE[SPEED]+answer["sign"]*.5}, "unconfirmed persistent change")
    pending = [json.loads(r["body"]) for r in rows(pref,"SELECT body FROM audits WHERE action='feedback_pending'")]
    qualified_at_v0 = {r["feedback_id"] for r in pending if r["profile_version"] == 0 and r["reason"] == "window_informative"}
    require(all(base[f]["effective_snapshot"]["profile_version"] == 0 for f in range(answer["slot"]+16)) and
            request["dimension"] == SPEED and request["version"] == 0 and
            set(request["evidence"]) <= qualified_at_v0,
            "write predates independent clarification or has unqualified evidence")
    q = read(root/"candidate-windows.json")
    fid = "P1:"+FIRST
    receipt = q["qualifications"][fid]
    require(q["run_id"] == summary["run_id"] and q["inputs"][fid]["feedback"] == events[0] and
            receipt["input_hash"] == content_hash(q["inputs"][fid]) and
            receipt["result_hash"] == content_hash(receipt["result"]) and
            receipt["result"]["status"] == "informative" and events[0]["direction"] == -1, "missing native qualification")
    road_error = PROFILE[SPEED] - sum(actual[f]["outcome"]["after"]["ego_speed_mps"] for f in range(WINDOW))/WINDOW
    road_sign = int(road_error > 1e-9) - int(road_error < -1e-9)
    require(road_sign == 1, "public-direction positive control not exercised")
    sign = {"A":0, "B":events[0]["direction"], "C":road_sign}[arm]
    # No intent/explicit veto in this fixture, verified above against approvals and delivery clocks.
    audit = audit_window_actions(((f,base[f],actual[f],True) for f in range(ARRIVAL,ARRIVAL+WINDOW)),
                                 coordinate=SPEED, source_direction=sign)
    require(audit["complete"] and audit["executed_frames"] == len(active) and
            (active and active[0] == ARRIVAL if arm != "A" else not active) and held>0, "missing exercise")
    metric = score_window(actual.items(),user_id=USER,episode_id="episode:0",targets=TARGET,coordinate=SPEED)
    require(metric["valid_frames"] == 15, "censored receipt")
    return dict(arm=arm,run_id=summary["run_id"],prefix_sha256=content_hash(prefix),active_frames=active,
                first_p1_sha256=content_hash(events[0]),qualified=receipt["result"]["status"],
                direction=sign,audit=audit,diagnostic_window=metric,safety=safety,held_frames=held,
                frozen_checks=300,learned_deliveries=8,withheld_deliveries=4,confirmed_writes=len(commits),
                p2=answer["id"],models=models,source_frames=900)


def review():
    batch = read(RAW/"batch.json")
    require(batch["jobs"] == dict.fromkeys(ARMS,"COMPLETED") and
            batch["fixture_sha256"] == r4.digest(r4.ROOT/"docs/verification/20261204_g6_sc1_runner_v1/fixture.py")
            and batch["wiring_sha256"] == r4.digest(r4.ROOT/"src/responsivegpt/application/g6_sc1_runner.py"),
            "incomplete fixture or source mismatch")
    reports = [verify_arm(a) for a in ARMS]
    require(len({r["prefix_sha256"] for r in reports}) == len({r["first_p1_sha256"] for r in reports}) == 1
            and len({r["run_id"] for r in reports}) == len(ARMS), "nonmatched prefix or recycled run")
    return dict(scope="non-registered wiring fixture only", registered_slots_started=0, reports=reports)


if __name__ == "__main__":
    print(json.dumps(review(), indent=2, allow_nan=False))
