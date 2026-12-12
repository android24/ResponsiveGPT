"""Disconnected, read-only five-method comparison. Four new controls; never run full here."""
import gzip
import json
from pathlib import Path
import sys
import tarfile
from tempfile import TemporaryDirectory

from responsivegpt.application.execution_config import execution_config
from responsivegpt.domain.preference_state import content_hash
from responsivegpt.infrastructure.execution_store import unpack_body
from scripts.audit_g6_dev04_criteria import require
from scripts.audit_g6_dev05_feedback_opportunities import ARMS, db, read, checked
from scripts.g6_dev05_frame_evaluation import ARRIVALS, ev, owner, permit
from scripts.g6_dev05_isolated_loop import guard, reconcile
from scripts.report_g6_dev05_disclosed_five_arm import pattern_actions
from scripts.report_g6_frozen_preference import report_phase
from tests.g6_disclosed_five_arm import HISTORY
from tests.test_g6_dev05_research_evaluator import fixture_goal

BASE = Path(__file__).resolve().parents[1]/"docs/verification"
OLD = BASE/"20261206_g6_dev05_isolated_loop_v1"
NEW = BASE/"20261206_g6_dev05_isolated_controls_v1"
UNIT = "dev05-offline-20261206-01"


def check_old():
    manifest = (OLD/"SHA256SUMS").read_bytes()
    require(owner.digest(manifest)=="537ffc01fae813ef2f57d70b4118d79d8f27dbc56a7f58bf6f119b11758e126c","full manifest changed")
    for line in manifest.decode().splitlines():
        digest, path = line.split("  ",1)
        if "/raw/full/" in path or "/raw/evaluator/" in path:
            require(owner.digest((BASE.parents[1]/path).read_bytes())==digest,"sealed full member changed")


def signed_run(root, peer, slot, terminal):
    arm, sid = slot["arm"], slot["slot_id"]
    claim = read(root,ev.CLAIM)
    proof = read(root,"frame-endorsement.json")
    body, key = claim["body"], bytes.fromhex(claim["evaluator_key"])
    authority, msg = bytes.fromhex(proof["authority_key"]), bytes.fromhex(proof["delegation_message"])
    prefix = ev.DOMAIN+b"delegate\x00"
    require(msg.startswith(prefix) and body["delegation"]==owner.digest(msg) and
            json.loads(msg[len(prefix):])["evaluator_key"]==key.hex(),"foreign delegation")
    owner.check_signature(authority,msg,bytes.fromhex(claim["delegation_signature"]))
    owner.check_signature(key,ev._message(body),bytes.fromhex(claim["signature"]))
    owner.check_signature(authority,permit(body),bytes.fromhex(proof["endorsement"]))
    require(body["arm"]==arm and body["unit"]==UNIT and body["slot"]==sid and
            body["public_slot_sha256"]==owner.digest(owner.encode(slot)) and terminal["slot"]==sid and
            terminal["run_id"]==body["run_id"] and terminal["status"]=="COMPLETED","foreign arm or incomplete slot")
    summary = reconcile(root,peer,body,key)
    require(terminal["export_digest"]==summary["export_digest"],"foreign batch disposition")
    return body, summary


def treatment(root, arm, cap, trace):
    direct = arm=="full_history_direct"
    local = arm in ("transparent_update","respond_pattern_plus_transparent")
    history_at = []
    fast = 0
    with (root/"provider_calls.jsonl").open() as stream:
        for line in stream:
            row = json.loads(line)
            if row["kind"]!="chat":
                continue
            text = row["request"]["messages"][-1]["content"]
            if "\n[Control Output Contract]\n" not in text:
                continue
            fast += 1
            require((HISTORY in text)==direct,"wrong fast history treatment")
            if direct:
                value,_ = json.JSONDecoder().raw_decode(text.split(HISTORY,1)[1].lstrip())
                items = value["items"]
                ids = [v["feedback"]["feedback_id"] for v in items]
                require(not value["truncated"] and len(set(ids))==len(ids)==value["item_count"]
                        and value["source_time_s"]==fast-1 and
                        all(v["feedback"]["arrived_at_time_s"]<=value["source_time_s"] for v in items),"invalid fast history")
                history_at.append(ids)
    require(fast==180,"missing native fast requests")
    with db(root/"slow.sqlite") as con:
        tasks = list(con.execute("SELECT * FROM tasks WHERE kind='preference'"))
    for task in tasks:
        payload = checked(task)["payload"]
        checked(task,"response","response_hash")
        require(task["status"]=="collected" and ("complete_feedback_history" in payload)==direct,"wrong slow treatment")
        if direct:
            hist = payload["complete_feedback_history"]
            require(not hist["truncated"] and hist["item_count"]==len(hist["items"])
                    and hist["source_time_s"]==payload["snapshot"]["source_time_s"],"invalid slow history")
    if direct:
        final = [v["feedback"]["feedback_id"] for v in cap["complete_feedback_history"]["items"]]
        require(tasks and final and all(ids==final for ids in history_at[120:]),"incomplete frozen history")
    approvals = root/"g6-local-approvals.jsonl"
    require(approvals.exists()==local,"wrong local approval path")
    if local:
        records = [json.loads(line) for line in approvals.read_text().splitlines()]
        expected = {t["task_id"]:t["response_hash"] for t in tasks}
        require(tasks and len(records)==len(tasks) and {r["task_id"]:r["response_sha256"] for r in records}==expected
                and all(r["source"]=="deterministic_transparent_approval_not_LLM" for r in records),"unmatched local approvals")
    if arm=="fixed_profile":
        require(not tasks and cap["table_counts"]["proposals"]==0 and cap["state"]["version"]==0,"fixed profile changed")
    result = dict(fast_requests=fast, fast_with_full_history=len(history_at), preference_tasks=len(tasks),
                  local_approvals=len(tasks) if local else 0)
    if arm=="respond_pattern_plus_transparent":
        decisions = []
        with db(root/"execution.sqlite") as con:
            require(json.loads(con.execute("SELECT body FROM owner").fetchone()[0])["run_id"]==cap["run_id"],"foreign pattern DB")
            for r in con.execute("SELECT * FROM phases WHERE phase='after_reactive' ORDER BY frame_id"):
                value = unpack_body(r["body"])
                d = value["payload"]["decision"]
                require(r["frame_id"]==5*len(decisions) and content_hash(value)==r["body_hash"] and
                        content_hash(d["pattern_memory"])==d["pattern_policy_sha256"] and
                        d["control_proposal"]==trace[r["frame_id"]]["execution"]["raw_candidate_proposal"],"pattern not linked to trajectory")
                decisions.append(d)
        require(len(decisions)==fast,"missing pattern decisions")
        result["pattern"]=pattern_actions(decisions)
    return result


def arm_report(root,peer,slot,terminal):
    body, summary = signed_run(root,peer,slot,terminal)
    arm, user = body["arm"],body["user"]
    study, cap = read(root,"study.json"),read(root,"freeze-capsule.json")
    cfg = execution_config(**slot["public_execution"])
    require(study==ev.public_study(cfg,slot) and cap["study_sha256"]==owner.digest((root/"study.json").read_bytes()) and
            cap["run_id"]==body["run_id"] and cap["writer_token_revoked"] and cap["source_frame"]==600 and
            summary["frozen_checks"]==300 and cap["owned_identity_hash"]==body["run_identity"] and
            cap["preference_store_sha256"]==owner.digest((root/"preferences.sqlite").read_bytes()),"freeze drift")
    if arm!="full":
        require(read(root,"local-component-config.json")==cfg and
                owner.digest((root/"run_identity.json").read_bytes())==body["marker_sha256"],"local config drift")
    with gzip.open(root/"trajectory.jsonl.gz","rt") as stream:
        trace = [json.loads(line) for line in stream]
    goal = {user:fixture_goal(UNIT)}
    target_id = ev.evaluator_identity(UNIT,body["commitment"],unit=UNIT,user=user,targets=goal)
    export = read(peer,"frozen.json")["body"]
    score = report_phase(user,trace,goal,study["evaluation_initial"]["gap_m"])
    require(score==export["score"] and all(w["status"]=="observed" for w in score["windows"]),"frozen score not reproduced")
    with db(root/"preferences.sqlite") as pref, db(peer/"scores.sqlite") as evaluation:
        require(dict(pref.execute("SELECT key,value FROM meta"))["run_id"]==body["run_id"] and
                json.loads(evaluation.execute("SELECT body FROM owner").fetchone()[0])==dict(
                    schema_version="executed_evaluation_v1",run_id=body["run_id"],target_identity=target_id),"foreign feedback store")
        delivered = list(evaluation.execute("SELECT * FROM deliveries ORDER BY arrived_at"))
        events = {r["feedback_id"]:r for r in pref.execute("SELECT * FROM feedback")}
        versions = {r["version"]:json.loads(r["body"]) for r in pref.execute("SELECT * FROM versions")}
        writes = [json.loads(r[0]) for r in pref.execute("SELECT result FROM proposals") if json.loads(r[0])["persistent_changed"]]
    clocks = sorted(ARRIVALS)
    require(len(events)==len(clocks)==8 and len(delivered)==12 and set(events)==set(cap["feedback_ids"])
            and [r["frame"] for r in summary["arrivals"]]==clocks,"feedback denominator drift")
    signals = []
    evaluator = ev.feedback_evaluator.ControlledEvaluator(goal, program="P1")
    for i,row in enumerate(delivered):
        frame = (clocks+[616,676,736,796])[i]
        fid = f"P1:episode:{frame//300}:frame:{frame-16}"
        event, disposition = checked(row),json.loads(row["result"])
        start = frame-16
        window = [r["execution"] for r in trace[start:start+15]]
        regenerated = evaluator.feedback(user_id=user,decision_id=fid[3:],source_snapshot={},
            window_score=evaluator.score(user,window,required_frames=15),
            observed_at_s=(start+15)/5,query_index=(start%300)//5)
        require(event==regenerated,"P1 signal does not reproduce from the signed native trace")
        require(row["feedback_id"]==event["feedback_id"]==fid and event["arrived_at_time_s"]==frame/5 and
                event["observed_at_time_s"]==(frame-1)/5 and event["user_id"]==user,"feedback clock/identity drift")
        if i<8:
            require(disposition==dict(status="released_to_adaptation_channel",frame=frame) and
                    checked(events[fid])==event and summary["arrivals"][i]["feedback_id"]==fid,"learning receipt missing")
            signals.append(dict(frame=frame,dimension=event["dimension"],direction=event["direction"],final_status=events[fid]["status"]))
        else:
            require(disposition==dict(status="withheld_frozen_owner_only") and fid not in events,"frozen feedback leaked")
    require(export["frozen_feedback_withheld"]==4 and sorted(versions)==list(range(len(writes)+1))
            and sorted(r["profile_version"] for r in writes)==list(range(1,len(versions)))
            and versions[len(writes)]==cap["state"]["values"] and cap["state"]["version"]==len(writes),"unreconciled writes")
    for r in trace:
        snap = r["execution"]["effective_snapshot"]
        require(snap["profile_version"] in versions and (r["source_frame"]<600 or snap["profile_version"]==len(writes)),
                "frozen profile version drift")
    for w in writes:
        require(w["feedback_ids"] and all(events[k]["consumed_version"]==w["profile_version"] for k in w["feedback_ids"]),
                "write lacks matching consumed feedback")
    policy = treatment(root,arm,cap,trace) if arm!="full" else None
    matched = content_hash(dict(settings={k:v for k,v in cfg.items() if k not in ("reasoning_mode","update_rule")},
                  study={k:v for k,v in study.items() if k!="arm"},target=target_id))
    return dict(arm=arm,slot=body["slot"],run_id=body["run_id"],origin="sealed_full" if arm=="full" else "new_control",
                matched_settings=matched,frames=len(trace),feedback=signals,frozen_feedback_withheld=4,
                persistent_writes=len(writes),consumed_feedback=sum(len(w["feedback_ids"]) for w in writes),
                policy=policy,window_losses=[w["preference_loss"] for w in score["windows"]],
                frozen_loss=score["preference_loss"],safety=score["safety"],local_calls=summary["cost"]["attempts"])


def report():
    check_old()
    slots = {s["arm"]:s for _,_,s in ev.native.inputs() if s["unit_id"]==UNIT}
    require(tuple(slots)==ARMS,"public roster changed")
    archive = NEW/"four-controls.tar.gz"
    require(owner.digest(archive.read_bytes())=="4694284c5df67d85a84761acb7c7740d8a52e39932fca7a4f304d49b23b8aa98","four-control archive changed")
    with TemporaryDirectory() as tmp, tarfile.open(archive) as tar:
        require(all(m.isfile() for m in tar.getmembers()),"unexpected non-file")
        tar.extractall(tmp,filter="data")
        batch = Path(tmp).resolve()
        status = read(batch,"isolated-status.json")
        require([r["slot"] for r in status["rows"]]==[slots[a]["slot_id"] for a in ARMS[:-1]] and
                status["scope"]=="OFFLINE_SUBSTITUTE_ONLY" and status["research_slots"]==status["external_requests"]==0,"wrong batch")
        rows = [arm_report(batch/"runs"/r["slot"],batch/"evaluator-private"/r["run_id"],slots[a],r)
                for a,r in zip(ARMS[:-1],status["rows"],strict=True)]
    full = OLD/"raw/full"
    rows.append(arm_report(full,OLD/"raw/evaluator",slots["full"],read(full,"isolated-status.json")["rows"][0]))
    require(len({r["run_id"] for r in rows})==5 and len({r["matched_settings"] for r in rows})==1,"not five matched runs")
    return dict(scope="one_disclosed_substitute_only",research_slots=0,new_qualified_pairs=0,external_requests=0,
                scientific_support="NOT_EVALUATED",new_frames=3600,reused_frames=900,rows=rows)


if __name__=="__main__":
    sys.addaudithook(guard)
    print(json.dumps(report(),indent=2,sort_keys=True,allow_nan=False))
