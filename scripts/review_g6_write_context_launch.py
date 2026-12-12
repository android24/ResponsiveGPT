"""Read-only evidence checks for either arm order; no hypothesis-based stop."""
import json

from scripts import run_g6_commit_permission as old, review_g6_write_context as wire
from scripts.g6_write_context_evidence import VERSION, verify_link
from responsivegpt.domain.preference_state import content_hash

read, require = old.read, old.require


def review(path, entry, cfg, initial, goal, source):
    report = old.reviewer.review(path, entry, cfg, initial, goal, source)
    owner = report["run_id"], read(path/"run_identity.json")["identity_hash"]
    require(read(path/"write-context-adapter.json") == dict(schema=VERSION, run_id=owner[0],
            identity_hash=owner[1], source_sha256=old.sha(old.ROOT/"scripts/g6_write_context_evidence.py"),
            r4_method=old.r4.METHOD), "adapter binding")
    q, cap = read(path/"candidate-windows.json"), read(path/"freeze-capsule.json")
    tasks, withheld = {}, set()
    queued = {t["task_id"]:t for t in cap["known_pending_tasks_withheld"] if t["status"]=="queued"}
    for row in wire.rows(path/"slow.sqlite", "SELECT * FROM tasks WHERE kind='preference'"):
        task = wire.old.body(row)["payload"]
        tid = task["task_id"]
        verify_link(task, read(path/"private-window-links"/(tid+".json")), q["inputs"], q["qualifications"], owner)
        tasks[tid] = task
        if tid in queued:
            require(row["status"]=="stale" and row["body_hash"]==queued[tid]["body_hash"] and
                    json.loads(row["result"])["reason"]=="withheld_at_frozen_phase_boundary" and
                    row["response_hash"] is None, "unattested withheld task")
            withheld.add(tid)
    require({p.stem for p in (path/"private-window-links").glob("*.json")}==set(tasks), "extra private links")
    seq = wire.requests(path)
    sent = []
    for ctx, _, req in seq:
        if ctx=="preference":
            envelope = json.loads(req["messages"][1]["content"])
            tid = envelope["task"]["task_id"]
            require(envelope==dict(input_sha256=content_hash(tasks[tid]),task=tasks[tid]), "wire task mismatch")
            sent.append(tid)
    require(len(sent)==len(set(sent)) and set(sent)==set(tasks)-withheld, "unaccounted slow task")
    return dict(report=report, wire_count=len(seq), wire_sha256=content_hash(seq), private_links=len(tasks),
                withheld=len(withheld), history_sha256=content_hash(wire.observations(path,initial)),
                capsule_sha256=content_hash([cap[k] for k in
                    ("state","complete_feedback_history","production_private_memory","feedback_ids")]))


def prefix(path, proposal):
    events = []
    for line in (path/"provider_calls.jsonl").read_text().splitlines():
        event = json.loads(line)["request"]
        events.append(event)
        if proposal:
            for msg in event.get("messages", []):
                if msg["role"] != "user":
                    continue
                try:
                    payload = json.loads(msg["content"])
                except ValueError:
                    continue
                if isinstance(payload,dict) and (payload.get("task",{}).get("permitted_proposal") or {}).get(
                        "proposal_id")==proposal["proposal_id"]:
                    return events
    require(proposal is None,"first proposal not found on transport")
    return events


def partners(e, prior):
    result = {}
    for p in prior:
        if e["evaluator_cell"]!=p["evaluator_cell"]:
            continue
        if e["permission"]==p["permission"] and e["regime"]!=p["regime"]:
            result["context"]=p
        if e["regime"]==p["regime"] and e["permission"]!=p["permission"]:
            result["permission"]=p
    return result


def comparison(kind, root, prev, here, sign):
    a,b = (root/r["slot"] for r in (prev,here))
    if kind=="context":
        comp = wire.compare_requests(wire.requests(a),wire.requests(b))
        require(comp["status"]=="MATCH" and all(prev[k]==here[k] for k in
                ("wire_count","wire_sha256","history_sha256","capsule_sha256")), "cross-context input or history mismatch")
        return dict(partner=prev["slot"], adaptation_frames=600, **comp)
    require(kind=="permission","unknown comparison")
    pair=old.reviewer.pair({r["permission"]:r["report"] for r in (prev,here)},sign)
    left,right=(prefix(p,r["report"]["first_proposal"]) for p,r in ((a,prev),(b,here)))
    require(left==right,"permission prefix transport mismatch")
    return dict(partner=prev["slot"],common_requests=len(left),prefix_sha256=content_hash(left),pair=pair)
