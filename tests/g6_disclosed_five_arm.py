"""Disconnected first-unit workload. Record actual treatment use separately from outcome."""
from contextlib import closing, contextmanager
import gzip
import json
from unittest.mock import patch

import httpx

from responsivegpt.application.g6_window_candidate import METHOD
from responsivegpt.domain.preference_state import content_hash
from responsivegpt.infrastructure.atomic_io import append_json_record, atomic_json
from responsivegpt.infrastructure.execution_store import unpack_body
from scripts.g6_dev05_sdk_supervisor import connection, owner
from scripts.report_g6_frozen_preference import slot_report
from tests.g6_disclosed_full_runner import fixture_clients, public_goal, read, verify_result

require = owner.require
HISTORY = "\n[Complete Controlled Feedback History; no truncation]\n"


@contextmanager
def observe_fast_history(root):
    # Observe the final request to the disconnected peer; do not change its body or reply.
    send = httpx.HTTPTransport.handle_request
    def inspect(transport, request):
        text = json.loads(request.content)["messages"][-1]["content"]
        if "\nRead-only request identity:\n" in text:
            row = dict(history=False)
            if HISTORY in text:
                history, _ = json.JSONDecoder().raw_decode(text.split(HISTORY,1)[1])
                ids = [item["feedback"]["feedback_id"] for item in history["items"]]
                require(history["truncated"] is False and history["item_count"] == len(set(ids)) == len(ids),
                        "incomplete direct history at fast port")
                row = dict(history=True,time=history["source_time_s"],ids=ids)
            append_json_record(root/"disclosed-fast-port.jsonl",row)
        return send(transport,request)
    with patch.object(httpx.HTTPTransport,"handle_request",inspect):
        yield


def verify_study(root,run,identity,slot):
    arm = slot["arm"]
    cfg,entry,cap,summary = (read(root,p) for p in (
        "config.json","candidate-entry.json","freeze-capsule.json","summary.json"))
    score = slot_report(root)
    require(root.name == cfg["g6_binding"]["slot_id"] == slot["slot_id"] and
            entry["effective_method"] == (METHOD if arm=="full" else arm) and
            identity == entry["execution_identity"] == cap["owned_identity_hash"] and
            run == entry["run_id"] == cap["run_id"] == summary["run_id"] == score["run_id"] and
            read(root,"disclosed-score.json") == score and summary["study_graph"]["arm"] == arm,
            "foreign arm, score or execution identity")
    require(summary["technical_complete"] and summary["source_frames"] == 900 and
            cap["source_frame"] == 600 and cap["writer_token_revoked"] and
            summary["frozen_state_checks"] == 300 and summary["frozen_store_unchanged"] and
            owner.digest((root/"preferences.sqlite").read_bytes()) == cap["preference_store_sha256"] and
            summary["formal_result_eligibility"] == "ENGINEERING_ONLY" and not score["integrity_errors"],
            "incomplete or invalid disclosed study")
    if arm == "full":
        verify_result(root,run,identity)
    else:
        require(not (root/"candidate-windows.json").exists(), "full-specific mechanism in control")
    with connection(root/"execution.sqlite") as db, gzip.open(root/"trajectory.jsonl.gz","rt") as trace:
        sql_owner, = db.execute("SELECT body FROM owner").fetchone()
        require(json.loads(sql_owner)["identity_hash"] == identity and json.loads(sql_owner)["run_id"] == run,
                "foreign execution store")
        logged = db.execute("SELECT frame_id,body,body_hash FROM phases WHERE phase='outcome' ORDER BY frame_id")
        n=0
        for n,((frame,body,digest),line) in enumerate(zip(logged,trace,strict=True),1):
            outcome=unpack_body(body)
            require(frame==n-1 and content_hash(outcome)==digest and json.loads(line)==dict(outcome,source_frame=frame),
                    "foreign trajectory row")
        require(n==900,"missing trajectory frames")
    measured = policy_evidence(root,arm,cap)
    require(measured == read(root,"disclosed-policy.json"),"treatment evidence changed")
    return score


def policy_evidence(root,arm,cap,*,owner_scores=None):
    port = [json.loads(s) for s in (root/"disclosed-fast-port.jsonl").read_text().splitlines()]
    direct = arm=="full_history_direct"
    local = arm in ("transparent_update","respond_pattern_plus_transparent")
    with connection(root/"requests.sqlite") as db:
        requests = dict(db.execute("SELECT context,count(*) FROM attempts GROUP BY context"))
    require(len(port) == requests.get("reactive",0) > 0 and all(p["history"]==direct for p in port),
            "fast requests did not exercise the declared policy")
    with connection(root/"slow.sqlite") as db:
        tasks = {k:json.loads(b)["payload"] for k,b in db.execute(
            "SELECT task_id,body FROM tasks WHERE kind='preference'")}
    if direct:
        frozen_ids = [i["feedback"]["feedback_id"] for i in cap["complete_feedback_history"]["items"]]
        frozen = [p for p in port if p["time"]>=120]
        require(frozen_ids and frozen and all(p["ids"]==frozen_ids for p in frozen) and tasks and
                all("complete_feedback_history" in t and not t["complete_feedback_history"]["truncated"]
                    for t in tasks.values()),"history missing from fast or slow control")
    approvals = root/"g6-local-approvals.jsonl"
    approved = [json.loads(s) for s in approvals.read_text().splitlines()] if approvals.exists() else []
    require((local and tasks and len(approved)==len(tasks) and {r["task_id"] for r in approved}==set(tasks) and
             all(r["source"]=="deterministic_transparent_approval_not_LLM" for r in approved) and
             not requests.get("preference",0)) or (not local and not approved),"wrong update policy")
    if arm=="fixed_profile":
        require(not tasks and cap["table_counts"]["versions"]==1 and cap["table_counts"]["proposals"]==0,
                "fixed profile was updated")
    matched = views = ticks = 0
    with connection(root/"execution.sqlite") as db:
        for raw, in db.execute("SELECT body FROM phases WHERE phase='after_reactive'"):
            ticks += 1
            decision = unpack_body(raw)["payload"]["decision"]
            if "pattern_memory" in decision:
                view = decision["pattern_memory"]
                require(decision["pattern_policy_sha256"]==content_hash(view),"changed pattern selection")
                views+=1
                matched+=int(view["selected"] is not None)
    require(ticks==180 and views==(ticks if arm=="respond_pattern_plus_transparent" else 0),"wrong pattern policy")
    with connection(owner_scores if owner_scores is not None else root/"evaluation/scores.sqlite") as db:
        require(json.loads(db.execute("SELECT body FROM owner").fetchone()[0])["run_id"]==cap["run_id"],
                "foreign feedback store")
        deliveries = [(k,json.loads(v)["status"]) for k,v in db.execute(
            "SELECT decision_id,result FROM deliveries ORDER BY arrived_at")]
    expected = [f"episode:{ep}:frame:{300*ep+i}" for ep in range(3) for i in (0,60,120,180)]
    withheld = "withheld_frozen_owner_only" if owner_scores is not None else "withheld_frozen_evaluation"
    require([k for k,_ in deliveries]==expected and all(v==withheld for _,v in deliveries[8:])
            and (owner_scores is None or all(v=="released_to_adaptation_channel" for _,v in deliveries[:8]))
            and not set(cap["feedback_ids"]).intersection("P1:"+k for k,_ in deliveries[8:]),"feedback boundary drift")
    return dict(arm=arm,run_id=cap["run_id"],fast_requests=len(port),direct_history_requests=sum(p["history"] for p in port),
                slow_preference_tasks=len(tasks),local_approvals=len(approved),pattern_views=views,pattern_matches=matched,
                feedback_delivered=8,frozen_withheld=4,profile_version=cap["state"]["version"])


def exercise_study(root,cfg,stage,slot):
    run=stage.owned
    runner=owner.routing.select(owner.routing.SCOPE,slot).runner_type()
    with fixture_clients(root,cfg), observe_fast_history(root), closing(
            runner(root,cfg,public_goal(cfg["users"][0]),staged_probe=stage)) as study:
        summary=study.run()
        atomic_json(root/"disclosed-study-outcome.json",dict(arm=slot["arm"],run_id=run.run_id,
                    status=summary["status"],technical_complete=summary["technical_complete"],
                    source_frames=summary["source_frames"]))
        # Persist whatever the native scorer can observe even on a stop, then apply the batch stop rule.
        atomic_json(root/"disclosed-score.json",slot_report(root))
        require(summary["technical_complete"],"disclosed study stopped: "+summary["status"])
        atomic_json(root/"disclosed-policy.json",policy_evidence(root,slot["arm"],read(root,"freeze-capsule.json")))
        verify_study(root,run.run_id,run.identity_hash,slot)
