"""Replay the as-of evidence for the three non-updated historical G6 profiles."""
import argparse
from collections import Counter
from contextlib import closing
import hashlib
import json
from pathlib import Path
import socket
import sqlite3
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parent))
from run_g6_planning_rollout import checked, probe
from responsivegpt.application.effective_snapshot import EffectiveSnapshot
from responsivegpt.application.preference_committer import PreferenceCommitter
from responsivegpt.application.preference_reasoning import build_task, validate_output
from responsivegpt.infrastructure.state_store import StateStore

BUNDLES = {
    "20261123_g6_cloud_live_v10":"d417b5ba2eac00c13fc1d304b09b0555fbf1c898f3950d5a07f1e655966da7a2",
    "20261124_g6_cloud_live_v11":"66ea6c1700add4f19267903101d5c65544f04d08895b24a44a31ff10fc1ff5b3"}
SELECTED = {"0002":"v10","0003":"v10","0007":"v11"}
SPEED = "progress_speed_mps"


def db(path):
    wal = Path(str(path)+"-wal")
    probe.check(not wal.exists() or wal.stat().st_size==0,"cannot ignore active WAL")
    con = sqlite3.connect(path.as_uri()+"?mode=ro&immutable=1",uri=True)
    con.row_factory = sqlite3.Row
    return closing(con)


def as_of(timeline, user, cutoff, dimension=SPEED):
    visible = [e for e in timeline if e["user"]==user and e["arrival_s"]<=cutoff]
    votes = [e for e in visible if e["dimension"]==dimension]
    pending = [e for e in votes if e["status"]=="pending"]
    return dict(visible_ids=[e["id"] for e in visible], directions=[e["direction"] for e in votes],
                pending_ids=[e["id"] for e in pending], positive_contexts=sorted({
                    e["context"] for e in pending if e["direction"]>0}),
                zero_count=sum(e["direction"]==0 for e in votes),
                statuses=dict(Counter(e["status"] for e in visible)))


def wire_tasks(member,user):
    with db(member("requests.sqlite")) as con:
        wire = {}
        for row in con.execute("select * from attempts where context='preference'"):
            req = json.loads(row["request"])
            msg, = (json.loads(m["content"]) for m in req["messages"] if m["role"]=="user")
            t = msg["task"]
            probe.check(set(msg)=={"input_sha256","task"} and probe.content_hash(t)==msg["input_sha256"] and
                        row["state"]=="parsed" and row["response_sha256"]==hashlib.sha256(row["response"].encode()).hexdigest()
                        and t["snapshot"]["user_id"]==user and t["task_id"] not in wire,"wire task identity")
            out = json.loads(json.loads(row["response"])["provider_response"]["choices"][0]["message"]["content"])
            proposal = validate_output(t,out)
            wire[t["task_id"]] = (t,out,proposal,row["attempt_id"])
    by_time = {}
    with db(member("slow.sqlite")) as con:
        for r in con.execute("select * from tasks where kind='preference' and user_id=?",(user,)):
            t,out,proposal,attempt = wire.pop(r["task_id"])
            receipt = json.loads(r["result"])
            probe.check(r["status"]=="collected" and json.loads(r["body"])["payload"]==t and
                        json.loads(r["response"])==out and receipt["status"]=="held" and
                        receipt["persistent_changed"] is False and proposal["delta"]==0, "not a verified hold")
            when = t["snapshot"]["source_time_s"]
            by_time.setdefault(when,[]).append((t,proposal,attempt,receipt))
    probe.check(not wire,"unmatched wire task")
    return by_time


def replay_unit(member, user, tmp):
    tasks = wire_tasks(member,user)
    with db(member("preferences.sqlite")) as con:
        meta = dict(con.execute("select key,value from meta"))
        initial, = con.execute("select body from versions where user_id=?",(user,)).fetchall()
        events = list(con.execute("select * from feedback where user_id=? order by json_extract(body,'$.arrived_at_time_s'), feedback_id",(user,)))
        decisions = {r["decision_id"]:r for r in con.execute("select * from decisions where user_id=?",(user,))}
        audits = [(r["sequence"],r["action"],json.loads(r["body"])) for r in con.execute(
            "select * from audits where user_id=? order by sequence",(user,))]
    probe.check((meta["update_rule"],meta["learning_protocol"])==("risk_conditioned","online_predict_then_feedback"),"wrong protocol")
    writer = PreferenceCommitter(StateStore(tmp,run_id=meta["run_id"],create=True),rule=meta["update_rule"],protocol=meta["learning_protocol"])
    writer.initialize(user,values=json.loads(initial["body"]))
    timeline, holds = [], []
    by_id = {}
    for r in events:
        e = json.loads(r["body"])
        by_id[e["feedback_id"]] = (e,r)
    decision_sequences = {}
    score_sequences = {}
    feedback_sequences = {}
    issued = {}
    for seq, action, log in audits:
        if action=="decision_recorded":
            decision_sequences[log["decision_id"]] = seq
        elif action=="score_recorded":
            score_sequences[log["decision_id"]] = seq
        elif action.startswith("feedback_"):
            fid = log["feedback_id"]
            e,r = by_id[fid]
            t = e["arrived_at_time_s"]
            did = e["target_decision_id"]
            d = json.loads(decisions[did]["body"])
            snap = EffectiveSnapshot.from_dict(d["snapshot"])
            probe.check(decision_sequences[did]<score_sequences[did]<seq and
                        snap.source_time_s<=d["window_end_time_s"]<=e["observed_at_time_s"]<=t<120 and
                        d["score_recorded_at_s"]<=t and snap.user_id==e["user_id"]==user and
                        (not timeline or timeline[-1]["arrival_s"]<t) and
                        (e["scope"],e["kind"],e["source"])==("persistent","behavior_comparison","controlled_simulation")
                        and fid not in feedback_sequences and r["body_hash"]==probe.content_hash(e) and
                        decisions[did]["body_hash"]==probe.content_hash(d), "feedback time, owner or identity")
            writer.record_decision(snap,decision_id=did,window_end_time_s=d["window_end_time_s"],
                local_contrast_mps2=d["local_contrast_mps2"],decision_output=d["decision_output"],
                longitudinal_observation=d["longitudinal_observation"],controller_bias=d["controller_bias"])
            writer.record_score(user,did,scored_at_time_s=d["score_recorded_at_s"])
            with writer.store.connection() as replay_db:
                rebuilt_hash, = replay_db.execute(
                    "select body_hash from decisions where user_id=? and decision_id=?", (user,did)).fetchone()
            probe.check(rebuilt_hash==decisions[did]["body_hash"], "recomputed original decision differs")
            got = writer.ingest(user,e,now_s=t)
            probe.check(action=="feedback_"+got["status"] and log["reason"]==got["reason"]==r["reason"]
                        and got["status"]==r["status"] and r["consumed_version"] is None, "ingress status differs")
            timeline.append(dict(id=fid,user=user,arrival_s=t,observed_s=e["observed_at_time_s"],decision_id=did,
                context=snap.context_group_id,dimension=e["dimension"],direction=e["direction"],status=got["status"],
                reason=got["reason"],audit_seq=seq,
                local_contrast_mps2=d["local_contrasts_mps2"][e["dimension"]]))
            feedback_sequences[fid] = seq
            for task,proposal,attempt,receipt in tasks.pop(t,[]):
                dim = proposal["dimension"]
                prefix = as_of(timeline,user,t,dim)
                original_snap = task["snapshot"]
                current = writer.snapshot(user,now_s=t,context_group_id=original_snap["context_group_id"])
                rebuilt = build_task(writer,current,task_id=task["task_id"],feedback_ids=prefix["pending_ids"])
                probe.check(probe.content_hash(rebuilt)==probe.content_hash(task) and
                            rebuilt["required_conclusions"]["eligibility"]=="insufficient_independent_contexts",
                            "as-of candidate set or rule differs from wire")
                holds.append(dict(time_s=t,dimension=dim,model_evidence_ids=prefix["pending_ids"],
                    speed_history=as_of(timeline,user,t),visible_ids=prefix["visible_ids"],
                    model_directions=[v["feedback"]["direction"] for v in task["evidence"]],
                    model_contexts=sorted({v["original_snapshot"]["context_group_id"] for v in task["evidence"]}),
                    attempt=attempt,input_hash=probe.content_hash(task),eligibility=task["required_conclusions"]["eligibility"],
                    proposed=proposal["update_decision"],receipt=receipt))
                key=proposal["proposal_id"]
                probe.check(key not in issued, "duplicate model proposal")
                issued[key]=(proposal,holds[-1],seq)
        elif action=="proposal_held":
            proposal,hold,start = issued.pop(log["proposal"]["proposal_id"])
            probe.check(seq>start and log==dict(proposal=proposal,input_sha256=hold["input_hash"]),
                        "terminal audit does not match the original reviewer proposal")
            hold["commit_audit_seq"]=seq
    probe.check(len(timeline)==len(events) and not tasks and not issued and len(holds)==sum(a=="proposal_held" for _,a,_ in audits)
                and writer.store.load(user).version==0,"incomplete causal replay")
    return dict(user=user,timeline=timeline,holds=holds,at_freeze=as_of(timeline,user,120.))


def blind(archive):
    hashes = {}
    tree = {str(p.relative_to(probe.ROOT)):probe.digest(p) for p in (probe.ROOT/"src/responsivegpt").rglob("*.py")}
    probe.check(probe.content_hash(tree)==probe.SOURCE_SHA,"production gate changed")
    units = {}
    with TemporaryDirectory() as tmp:
        for unit,version in SELECTED.items():
            name, = (n for n in BUNDLES if n.endswith("_"+version))
            root = Path("docs/verification")/name
            manifest = json.loads(checked(archive,root/"manifest.json",BUNDLES[name],hashes).read_bytes())
            slot = f"dev-cloud-v7-{unit}__full__{version}"
            def member(n):
                rel = Path("raw/runs")/slot/n
                return checked(archive,root/rel,manifest["files"][str(rel)],hashes)
            units[unit] = dict(slot=slot,**replay_unit(member,"controlled-dev-cloud-v7-"+unit,Path(tmp)/(unit+".sqlite")))
    return dict(units=units,archive_inputs=hashes,source_tree=probe.SOURCE_SHA,model_calls=0)


def retrospective(archive,record):
    sources = {}
    prev = Path("docs/verification/20261129_g6_profile_transfer_v1/manifest.json")
    manifest = json.loads(checked(probe.ROOT,prev,"9df2dd0378dbcba4f356a06e0d5f2ec51eb7c62d46b698d748e50ffd41e190e8",sources).read_bytes())
    p = Path("runs/g6_profile_transfer_v1/results.json")
    losses = json.loads(checked(probe.ROOT,p,manifest["raw"][str(p)],sources).read_bytes())
    root = Path("docs/verification/20261126_g6_feedback_window_r3_v1")
    wm = json.loads(checked(archive,root/"manifest.json","fcb599d05a5ad684c3aacdb5b5af2b5746d73edfb2edb42764342d2409bcf89f",sources).read_bytes())
    windows = json.loads(checked(archive,root/"historical.json",wm["files"]["historical.json"],sources).read_bytes())["windows"]
    joins = {}
    for unit,rec in record["units"].items():
        scored, = (u for u in losses["units"] if u["slot"]==rec["slot"] and u["user"]==rec["user"])
        window_rows = []
        for e in rec["timeline"]:
            w, = (w for w in windows if (w["slot"],w["feedback_id"])==(rec["slot"],e["id"]))
            probe.check((w["direction"],w["dimension"],w["v1_reason"])==(e["direction"],e["dimension"],e["reason"]),
                        "retrospective window mislinked")
            window_rows.append(dict(id=e["id"],qualification=w["qualification"]))
        joins[unit] = dict(windows=window_rows,uniform_speed_step_minus_initial=scored["comparisons"]["uniform_step_minus_initial"]["delta"])
    return dict(prefix_sha256=probe.content_hash(record),sources=sources,units=joins)


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--archive",required=True,type=Path)
    p.add_argument("--output",required=True,type=Path)
    a=p.parse_args(argv)
    root,out=a.archive.resolve(strict=True),a.output.resolve()
    for protected in (root,probe.ROOT/"docs/verification"):
        if protected in (out,*out.parents):
            p.error("refusing to write in archive")
    out.mkdir(mode=0o700,parents=True,exist_ok=False)
    with patch.object(socket,"socket",side_effect=AssertionError("offline only")) as guard:
        record=blind(root)
        probe.save_new(out/"as-of.json",record)
        probe.save_new(out/"retrospective.json",retrospective(root,record))
        guard.assert_not_called()
    print("Reconciled",sum(len(u["timeline"]) for u in record["units"].values()),"feedback records and",
          sum(len(u["holds"]) for u in record["units"].values()),"archived reviewer calls; no new calls.")


if __name__=="__main__":
    main()
