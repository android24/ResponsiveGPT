"""Read-only as-of audit of the two completed DEV-05 Full slots. No evaluator or model calls."""
import argparse
from collections import Counter
from contextlib import closing
import csv
import gzip
import hashlib
import json
from math import isclose
from pathlib import Path
import sqlite3

from responsivegpt.application.preference_reasoning import validate_output
from responsivegpt.domain.preference_state import PARAMETERS, content_hash

ROOT = Path(__file__).resolve().parents[3]
BATCH = ROOT / "runs/g6_dev05_fb4efeb1_01_untouched_nine_v1"
PRIOR = Path(__file__).resolve().parents[1] / "20261212_g6_dev05_window_diagnostic_v1/output"
TERMINAL = "6f36c6720bf041e85dea1b67fe87ae542db2bea01b5bca687256e944e8311678"
WINDOWS = "914cfb1eb0e62cbcbd21b07999e0942c19c555eb97ef19e40a63289563b7b232"
TRACES = "7aa30127ce42c35bbd2ad74a35fb9dd5cb1f6951c236b65bab094c94d90b9b0c"


def check(test, why):
    if not test:
        raise ValueError("Evidence incomplete or inconsistent: "+why)


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read(path):
    return json.loads(path.read_bytes())


def db(path):
    wal = path.with_name(path.name+"-wal")
    check(not wal.exists() or wal.stat().st_size==0,"active WAL")
    conn = sqlite3.connect(path.resolve(strict=True).as_uri()+"?mode=ro&immutable=1",uri=True)
    conn.row_factory = sqlite3.Row
    return closing(conn)


def classify(allowed, reply, committed):
    if allowed is None or reply is None or committed is None:
        return "unknown"
    if allowed=="propose_persistent_update":
        if reply in ("hold","uncertain") and committed=="held":
            return "model_withheld"
        if reply==allowed and committed=="committed":
            return "allowed_and_committed"
    if allowed in ("hold","uncertain") and reply in ("hold","uncertain") and committed=="held":
        return "rule_no_permission"
    return "unknown"


def wire_records(root):
    wire = {}
    with db(root/"requests.sqlite") as con:
        counts = dict(con.execute("SELECT context,count(*) FROM attempts GROUP BY context"))
        for r in con.execute("SELECT * FROM attempts WHERE context='preference'"):
            check(r["state"]=="parsed" and r["response"] is not None and
                  hashlib.sha256(r["response"].encode()).hexdigest()==r["response_sha256"],"wire response hash")
            msg, = [json.loads(m["content"]) for m in json.loads(r["request"])["messages"] if m["role"]=="user"]
            task = msg["task"]
            answer = json.loads(json.loads(r["response"])["provider_response"]["choices"][0]["message"]["content"])
            validate_output(task,answer)
            check(msg["input_sha256"]==content_hash(task) and task["task_id"] not in wire,"wire task identity")
            wire[task["task_id"]] = (task, answer, r["attempt_id"], r["response_sha256"], r["model"])
    return wire, counts


def audit_unit(unit, slot, windows, prior):
    root = BATCH/"runs"/slot["slot_id"]
    capsule = read(root/"freeze-capsule.json")
    study = read(root/"study.json")
    user = capsule["state"]["user_id"]
    files = ["preferences.sqlite","requests.sqlite","slow.sqlite","trajectory.jsonl.gz","study.json","freeze-capsule.json"]
    hashes = {k:sha(root/k) for k in files}
    check(slot["status"]=="COMPLETED" and slot["source_frames"]==900 and slot["frozen_checks"]==300 and
          capsule["source_frame"]==600 and capsule["writer_token_revoked"] and capsule["run_id"]==slot["run_id"]
          and hashes["preferences.sqlite"]==capsule["preference_store_sha256"] and
          hashes["study.json"]==capsule["study_sha256"] and hashes["trajectory.jsonl.gz"]==prior["trajectory_sha256"]["full"],
          "wrong terminal, freeze or trajectory")
    with db(root/"preferences.sqlite") as con:
        decisions = {r["decision_id"]:r for r in con.execute("SELECT * FROM decisions WHERE user_id=?",(user,))}
        events = list(con.execute("SELECT * FROM feedback WHERE user_id=? ORDER BY json_extract(body,'$.arrived_at_time_s')",(user,)))
        audits = [(s,a,json.loads(b)) for s,a,b in con.execute("SELECT sequence,action,body FROM audits WHERE user_id=? ORDER BY sequence",(user,))]
        versions = {v:json.loads(b) for v,b in con.execute("SELECT version,body FROM versions WHERE user_id=?",(user,))}
        proposals = {i:(h,json.loads(b)) for i,h,b in con.execute("SELECT proposal_id,body_hash,result FROM proposals WHERE user_id=?",(user,))}
    arrival = {b["feedback_id"]:(s,a,b) for s,a,b in audits if a.startswith("feedback_")}
    check(len(arrival)==len(events)==sum(a.startswith("feedback_") for _,a,_ in audits),"ingress coverage")
    seqs = {(a,b["decision_id"]):s for s,a,b in audits if a in ("decision_recorded","score_recorded")}
    terminal_audits = {b["proposal"]["proposal_id"]:(s,a,b) for s,a,b in audits if a.startswith("proposal_")}
    by_id = {}
    schedule = {f"P1:episode:{episode}:frame:{episode*300+5*q}" for episode in range(2) for q in study["feedback_query_indices"]}
    for r in events:
        fid, e = r["feedback_id"], json.loads(r["body"])
        seq, action, log = arrival[fid]
        did = e["target_decision_id"]
        d = json.loads(decisions[did]["body"])
        snap = d["snapshot"]
        frame = int(did.rsplit(":",1)[1])
        check(seqs["decision_recorded",did]<seqs["score_recorded",did]<seq and content_hash(e)==r["body_hash"]
              and d["run_id"]==slot["run_id"] and content_hash(d)==decisions[did]["body_hash"]
              and e["user_id"]==snap["user_id"]==user and e["feedback_id"]==fid and
              (e["kind"],e["source"],e["scope"])==("behavior_comparison","controlled_simulation","persistent")
              and e["observed_at_time_s"]==d["window_end_time_s"]==(frame+15)/5
              and d["score_recorded_at_s"]<=e["arrived_at_time_s"]==(frame+16)/5<120,"source order/owner")
        by_id[fid] = dict(id=fid,source_frame=frame,arrival_s=e["arrived_at_time_s"],dimension=e["dimension"],
            direction=e["direction"],context=snap["context_group_id"],version=snap["profile_version"],
            ingress=action.removeprefix("feedback_"),ingress_reason=log["reason"],ingress_seq=seq,
            freeze_status=r["status"],freeze_reason=r["reason"],consumed_version=r["consumed_version"],
            body_hash=r["body_hash"],tasks=[])
    check(set(by_id)==schedule==set(capsule["feedback_ids"]),"unmatched feedback opportunity")
    wire, counts = wire_records(root)
    tasks = []
    with db(root/"slow.sqlite") as con:
        for r in con.execute("SELECT * FROM tasks WHERE kind='preference' ORDER BY json_extract(body,'$.snapshot.source_time_s')"):
            tid = r["task_id"]
            t,out,aid,out_hash,model = wire.pop(tid)
            b, result = json.loads(r["body"]), json.loads(r["result"])
            check(b["payload"]==t and b["snapshot"]==t["snapshot"] and r["user_id"]==user==t["snapshot"]["user_id"]
                  and r["status"]=="collected" and json.loads(r["response"])==out and
                  content_hash(b)==r["body_hash"] and content_hash(out)==r["response_hash"],"slow/wire disagreement")
            permit, reply = t["permitted_proposal"], out["proposal"]
            pid = reply["proposal_id"]
            seq, action, saved = terminal_audits.pop(pid)
            digest, final = proposals.pop(pid)
            check(digest==content_hash(reply) and saved["proposal"]==reply and final==result and
                  ((action=="proposal_held" and saved["input_sha256"]==content_hash(t)) or
                   (action=="proposal_committed" and saved["result"]==result)), "commit or hold receipt")
            now,version = t["snapshot"]["source_time_s"], t["snapshot"]["profile_version"]
            evidence = t["evidence"]
            ids = [e["feedback"]["feedback_id"] for e in evidence]
            dim = permit["dimension"]
            visible = [f for f in by_id.values() if f["arrival_s"]<=now and f["version"]==version
                       and f["ingress"]=="pending" and f["dimension"]==dim]
            check(ids==[e["id"] for e in visible]==permit["feedback_ids"] and len(set(ids))==len(ids) and ids
                  and all(f["ingress_seq"]<seq for f in visible),"as-of evidence mismatch")
            for e,c in zip(evidence,t["required_conclusions"]["constraints"],strict=True):
                f = by_id[e["feedback"]["feedback_id"]]
                check(e["feedback_hash"]==f["body_hash"] and e["original_snapshot"]["context_group_id"]==f["context"]
                      and e["original_snapshot"]["profile_version"]==version and e["feedback"]["direction"]==f["direction"]
                      and c["selectability"]=="window_informative" and
                      c["window_result_hash"]==e["window_qualification"]["result_hash"],"window evidence mismatch")
                f["tasks"].append(tid)
            nc = len({f["context"] for f in visible})
            g = sum(f["direction"] for f in visible)/len(visible)
            eligibility = "insufficient_independent_contexts" if nc<2 else "uncertain_consensus" if abs(g)<.5 else "permitted"
            check(eligibility==t["required_conclusions"]["eligibility"] and
                  (permit["update_decision"]=="propose_persistent_update")== (eligibility=="permitted") and
                  isclose(permit["delta"],PARAMETERS[dim][3]*g if eligibility=="permitted" else 0),"reconstructed permission")
            label = classify(permit["update_decision"],reply["update_decision"],result["status"])
            tasks.append(dict(task=tid,attempt=aid,model=model,task_time_s=now,version=version,
                dimension=dim,evidence=ids,context_count=nc,direction_mean=g,rule=eligibility,
                permitted=permit["update_decision"],reply=reply["update_decision"],final=result["status"],
                delta=reply["delta"],classification=label,audit_sequence=seq,input_hash=content_hash(t),response_sha256=out_hash))
    check(not wire and not proposals and not terminal_audits and len(tasks)==counts["preference"],"unmatched task or receipt")
    used = [fid for t in tasks if t["final"]=="committed" for fid in t["evidence"]]
    check(len(used)==len(set(used)) and set(used)=={f for f,v in by_id.items() if v["freeze_status"]=="committed"},
          "unmatched consumed evidence")
    with gzip.open(root/"trajectory.jsonl.gz","rt") as stream:
        trace = [(r["source_frame"],r["execution"]["effective_snapshot"]) for r in map(json.loads,stream)]
    committed = [t for t in tasks if t["final"]=="committed"]
    check(sorted(versions)==list(range(1+len(committed))) and capsule["state"]["values"]==versions[max(versions)]==
          prior["profiles"]["full"] and len(trace)==900,"version chain")
    for t in committed:
        before = versions[t["version"]]
        check(versions[t["version"]+1]=={**before,t["dimension"]:before[t["dimension"]]+t["delta"]},"wrong persisted delta")
    vseq = [s["profile_version"] for _,s in trace]
    check(all(i==j and s["user_id"]==user and s["values"]==versions[s["profile_version"]]
              for j,(i,s) in enumerate(trace)) and vseq==sorted(vseq) and set(vseq)==set(versions) and
          all(v==capsule["state"]["version"] for v in vseq[600:]),"profile not executed/frozen")
    first = {v:vseq.index(v) for v in versions}
    for f in by_id.values():
        if f["freeze_reason"]=="held_stale_evidence":
            check(f["version"]<max(versions) and f["ingress"]=="pending","stale vote without version change")
        if f["freeze_status"]=="pending":
            check(f["version"]==max(versions) and f["tasks"],"pending vote not presented")
    scores = [w for w in windows if w["unit"]==unit and w["arm"]=="full"]
    check([int(w["n"]) for w in scores]==[45,75] and all(isclose(float(w["loss"]),
          sum(float(w[k]) for k in ("loss_headway","loss_speed","loss_comfort"))/3) for w in scores),"frozen score join")
    return dict(unit=unit,slot=slot["slot_id"],run=slot["run_id"],inputs=hashes,attempt_counts=counts,versions=versions,
        first_executed_frame=first,feedback=list(by_id.values()),tasks=tasks,classified=dict(Counter(t["classification"] for t in tasks)),
        freeze_feedback=dict(Counter(f["freeze_reason"] for f in by_id.values())),published_windows=scores)


def run(out):
    terminal=BATCH/"batch-status.json"
    check(sha(terminal)==TERMINAL and sha(PRIOR/"window-breakdown.csv")==WINDOWS and
          sha(PRIOR/"diagnostics.json")==TRACES,"pinned terminal or score artifact")
    traces=read(PRIOR/"diagnostics.json")
    with (PRIOR/"window-breakdown.csv").open(newline="") as f:
        windows=list(csv.DictReader(f))
    slots=[r for r in read(terminal)["runs"] if r["slot_id"].endswith("__full")]
    expected=[f"dev05-offline-20261206-{u}__full" for u in ("01","02")]
    check([s["slot_id"] for s in slots]==expected,"Full roster")
    units=[audit_unit(u,s,windows,traces[u]) for u,s in zip(("01","02"),slots,strict=True)]
    result=dict(batch_sha256=TERMINAL,published_windows_sha256=WINDOWS,prior_diagnostics_sha256=TRACES,
                script_sha256=sha(Path(__file__)),units=units)
    out.mkdir(parents=True,exist_ok=False)
    (out/"audit.json").write_text(json.dumps(result,indent=2,allow_nan=False)+"\n")
    for group in ("feedback","tasks"):
        with (out/(group+".csv")).open("x",newline="") as f:
            writer=csv.DictWriter(f,["unit",*units[0][group][0]],lineterminator="\n")
            writer.writeheader()
            for unit in units:
                for row in unit[group]:
                    writer.writerow(dict(unit=unit["unit"],**{k:json.dumps(v) if isinstance(v,list) else v for k,v in row.items()}))
    print([(u["unit"],len(u["feedback"]),u["classified"]) for u in units])


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out",type=Path,required=True)
    run(parser.parse_args().out)
