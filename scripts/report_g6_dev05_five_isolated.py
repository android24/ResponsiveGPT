"""Recompute first-public-unit engineering results after all five isolated workers exit."""
import gzip
import json
from pathlib import Path
import sys

from responsivegpt.domain.preference_state import content_hash
from scripts import report_g6_dev05_adaptive_entry as pair
from scripts.audit_g6_dev05_feedback_opportunities import checked, db
from scripts.report_g6_dev05_disclosed_five_arm import pattern_actions
from tests.g6_disclosed_five_arm import policy_evidence, unpack_body
from tests.test_g6_dev05_research_evaluator import fixture_goal

entry, require, record = pair.entry, pair.require, pair.record
scope = entry.supervisor.FIVE_ISOLATED


def verify_feedback(root, peer, rows, user, run, feedback):
    """Reconstruct each P1 direction from the 15 actually executed frames, including withheld signals."""
    goals = {user:fixture_goal(entry.ports.UNIT)}
    evaluator = entry.match.ev.feedback_evaluator.ControlledEvaluator(goals,program="P1")
    signals = []
    with db(peer/"scores.sqlite") as source, db(root/"preferences.sqlite") as learner:
        require(json.loads(source.execute("SELECT body FROM owner").fetchone()[0])==dict(
            schema_version="executed_evaluation_v1",run_id=run,target_identity=content_hash(dict(targets=goals,program="P1"))),
            "foreign owner score store")
        events = {r["feedback_id"]:checked(r) for r in learner.execute("SELECT * FROM feedback")}
        deliveries = list(source.execute("SELECT * FROM deliveries ORDER BY arrived_at"))
        require(len(events)==8 and len(deliveries)==12 and set(events)==set(feedback),"wrong feedback denominator")
        for frame,row in zip(sorted(entry.frame.ARRIVALS)+[616,676,736,796],deliveries,strict=True):
            start = frame-16
            did = f"episode:{start//300}:frame:{start}"
            window = [r["execution"] for r in rows[start:start+15]]
            generated = evaluator.feedback(user_id=user,decision_id=did,source_snapshot={},
                window_score=evaluator.score(user,window,required_frames=15),observed_at_s=(frame-1)/5,
                query_index=(start%300)//5)
            fid = "P1:"+did
            require(row["feedback_id"]==fid and checked(row)==generated,"P1 source window mismatch")
            if frame<600:
                require(events[fid]==generated and json.loads(row["result"])==
                        dict(status="released_to_adaptation_channel",frame=frame),"incorrect adaptation receipt")
            else:
                require(fid not in events and json.loads(row["result"])==dict(status="withheld_frozen_owner_only"),
                        "frozen feedback was not withheld")
            signals.append(dict(frame=frame,dimension=generated["dimension"],direction=generated["direction"]))
    return signals


def report(batch):
    status = record(batch/"batch-status.json")
    plan = record(batch/"development-plan.json")
    slots = plan["slots"]
    ids = entry.supervisor.isolated_slots(scope)
    rows = status["runs"]
    require(status["research_slots"]==status["external_requests"]==0 and len(rows)==len(slots)==10 and
            [r["slot_id"] for r in rows]==[s["slot_id"] for s in slots] and tuple(r["slot_id"] for r in rows[:5])==ids and
            [r["status"] for r in rows]==["COMPLETED"]*5+["NOT_STARTED_OUT_OF_SCOPE"]*5 and
            all(r.get("local_workload")=="isolated_study" for r in rows[:5]),"not five completed isolated studies")
    results,matched = [],set()
    for slot in slots[:5]:
        sid,arm = slot["slot_id"],slot["arm"]
        root = batch/"runs"/sid
        evidence,_ = pair.inspect(root,workload=scope)
        cap,cfg,study = [record(root/f) for f in ("freeze-capsule.json","config.json","study.json")]
        run = evidence["run_id"]
        peer = entry.private_folder(root,run)
        require(study["arm"]==arm and sid==entry.ports.UNIT+"__"+arm and cfg["g6_binding"]["binding"]==plan["binding"]
                and cfg["g6_binding"]["slot_id"]==sid and cap["owned_identity_hash"]==record(root/"evaluator-opening.json")["run_identity"],
                "mismatched method or execution identity")
        matched.add(content_hash([evidence["comparable_input"],{k:v for k,v in cfg.items()
            if k not in ("g6_binding","reasoning_mode","update_rule")},{k:v for k,v in study.items() if k!="arm"}]))
        policy = policy_evidence(root,arm,cap,owner_scores=peer/"scores.sqlite")
        with gzip.open(root/"trajectory.jsonl.gz","rt") as f:
            trace = [json.loads(line) for line in f]
        signals = verify_feedback(root,peer,trace,cfg["users"][0],run,evidence["feedback"])
        if arm=="full_history_direct":
            for tick,line in enumerate((root/"disclosed-fast-port.jsonl").read_text().splitlines()):
                sent = json.loads(line)
                expected = [fid for fid,v in sorted(evidence["feedback"].items(),key=lambda p:p[1]["arrival"])
                            if v["arrival"]<=tick]
                require(sent["time"]==tick and sent["ids"]==expected,"history missing or from the future")
        if arm=="respond_pattern_plus_transparent":
            with db(root/"execution.sqlite") as con:
                decisions = []
                for r in con.execute("SELECT * FROM phases WHERE phase='after_reactive' ORDER BY frame_id"):
                    body = unpack_body(r["body"])
                    d = body["payload"]["decision"]
                    require(content_hash(body)==r["body_hash"] and r["frame_id"]==5*len(decisions) and
                            d["control_proposal"]==trace[r["frame_id"]]["execution"]["raw_candidate_proposal"],
                            "unmatched pattern decision")
                    decisions.append(d)
                policy["pattern_proposals"] = pattern_actions(decisions)
        with db(root/"requests.sqlite") as con:
            requests = dict(con.execute("SELECT context,count(*) FROM attempts GROUP BY context"))
        score = record(peer/"frozen.json")["body"]["score"]  # signature and frozen replay checked in pair.inspect
        results.append(dict(arm=arm,run_id=run,policy=policy,updates=evidence["updates"],signals=signals,
            requests=requests,window_losses=[w["preference_loss"] for w in score["windows"]],
            status=score["status"],frozen_loss=score["preference_loss"],safety=score["safety"]))
    require(len(matched)==1 and len({r["run_id"] for r in results})==5,"unmatched settings or repeated run")
    return dict(workload=scope,source_frames=4500,matched_settings=matched.pop(),external_requests=0,research_slots=0,
                new_qualified_pairs=0,scientific_support="NOT_EVALUATED",rows=results)


if __name__=="__main__":
    print(json.dumps(report(Path(sys.argv[1]).resolve()),sort_keys=True,indent=2,allow_nan=False))
