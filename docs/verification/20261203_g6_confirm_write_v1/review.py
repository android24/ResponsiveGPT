"""Read-only reconstruction of the eight frozen CW1/R4 diagnostics."""
from collections import Counter
from contextlib import ExitStack, closing
import json
from pathlib import Path
import sqlite3
import sys
from experiment import HERE, IDENTITY, PLAN, RAW, identity, inputs, need, read, sha
from write_gate import SLOTS
from responsivegpt.domain.preference_state import PARAMETERS, content_hash
from responsivegpt.infrastructure.execution_store import unpack_body
from responsivegpt.simulation.feedback_evaluator import ControlledEvaluator
from responsivegpt.evaluation.staged_preference import score_frozen_phase


def db(stack,path):
    wal=Path(str(path)+"-wal")
    need(path.is_file() and not (wal.exists() and wal.stat().st_size),"database missing or pending WAL")
    con=stack.enter_context(closing(sqlite3.connect(path.as_uri()+"?immutable=1&mode=ro",uri=True)))
    con.row_factory=sqlite3.Row
    return con


def body(r):
    o=json.loads(r["body"]);need(content_hash(o)==r["body_hash"],"stored record hash")
    return o


def job(p,c,arm):
    f=RAW/(c["name"]+"__"+arm);cfg,targets,initial=inputs(p,c);user,=cfg["users"]
    config=read(f/"config.json");study=read(f/"study.json");summary=read(f/"summary.json")
    freeze=read(f/"freeze-capsule.json");policy=read(f/"write-policy.json");rid=summary["run_id"]
    req,ans=policy["request"],policy["answer"]
    need(all(config[k]==v for k,v in cfg.items()) and study["evaluation_initial"]==initial and
         read(f/"evaluation/targets.json")["targets"]==targets,"case mismatch")
    need(policy["arm"]==arm and policy["identity_sha256"]==sha(IDENTITY) and
         rid==policy["run_id"]==freeze["run_id"] and read(f/"candidate-binding.json")["method_hash"]==p["method"],"policy identity")
    models=Counter(json.loads(l)["request"]["model"] for l in (f/"provider_calls.jsonl").read_text().splitlines())
    need(set(models)=={"contract-local-v1","contract-embedding-v1"} and sum(models.values())==summary["cost"]["attempts"]
         and summary["technical_complete"] and summary["source_frames"]==900 and not summary["cost"]["unresolved_requests"]
         and summary["frozen_store_unchanged"] and summary["frozen_state_checks"]==300 and freeze["writer_token_revoked"]
         and sha(f/"preferences.sqlite")==freeze["preference_store_sha256"],"engineering or budget")
    events=[];withheld=[];commits=[];gates=[]
    with ExitStack() as stack:
        pref,ex,sc,slow=(db(stack,f/name) for name in ("preferences.sqlite","execution.sqlite","evaluation/scores.sqlite","slow.sqlite"))
        ledger={r["feedback_id"]:r for r in pref.execute("select * from feedback where user_id=?",(user,))}
        versions={r["version"]:json.loads(r["body"]) for r in pref.execute("select * from versions where user_id=?",(user,))}
        final=freeze["state"]
        need(versions[0]==cfg["initial_preferences"][user] and versions[max(versions)]==final["values"] and
             max(versions)==final["version"] and final["user_id"]==user,"persistent versions")
        rows=[]
        for r in ex.execute("select * from phases where phase='outcome' order by frame_id"):
            o=unpack_body(r["body"]);s=o["execution"]["effective_snapshot"]
            need(content_hash(o)==r["body_hash"] and len(rows)==o["execution"]["observation"]["source_frame"]==r["frame_id"]
                 and s["values"]==versions[s["profile_version"]] and (r["frame_id"]<600 or s["profile_version"]==final["version"]),
                 "frame or state identity")
            rows.append(dict(source_frame=r["frame_id"],**o))
        need(len(rows)==900,"frame denominator")
        evaluators={k:ControlledEvaluator(targets,program=k) for k in ("P1","P2")}
        for d in sc.execute("select * from deliveries order by arrived_at"):
            e=body(d);fid=e["feedback_id"];kind=fid.split(":")[0];did=e["target_decision_id"]
            start=int(did.rsplit(":",1)[1]);es=[r["execution"] for r in rows[start:start+15]];snap=es[0]["effective_snapshot"]
            score=evaluators[kind].score(user,es,required_frames=15)
            receipt=body(sc.execute("select * from receipts where decision_id=?",(did,)).fetchone())
            need(score==receipt["score"] and receipt["source_snapshot_hash"]==snap["effective_hash"],"source window")
            if kind=="P2":
                need(arm=="cw1" and req and ans and req["user"]==user and req["run_id"]==rid and
                     req["slot"]==next((v for v in SLOTS if v/5>req["at_s"]),None)==start==ans["slot"] and
                     req["profile_hash"]==snap["profile_hash"] and req["version"]==snap["profile_version"] and
                     req["dimension"]==e["dimension"] and fid==ans["id"] and content_hash(e)==ans["digest"] and
                     e["direction"]==ans["sign"],"clarification mismatch")
                idx=sorted(PARAMETERS).index(req["dimension"])
            else: idx=(start%300)//5
            need(e==evaluators[kind].feedback(user_id=user,decision_id=did,source_snapshot=snap,window_score=score,
                                               observed_at_s=(start+15)/5,query_index=idx),"signed response mismatch")
            if start>=600:
                need(fid not in ledger and kind=="P1" and json.loads(d["result"])["status"]=="withheld_frozen_evaluation","freeze leak")
                withheld.append(start);continue
            lr=ledger[fid];need(body(lr)==e,"changed delivered event")
            events.append(dict(id=fid,frame=start,kind=kind,dim=e["dimension"],sign=e["direction"],source_version=snap["profile_version"],
                               context=snap["context_group_id"],observed=score["observed"],status=lr["status"],reason=lr["reason"]))
        need([e["frame"] for e in events]==list(SLOTS) and withheld==[600,660,720,780] and
             {e["id"] for e in events}==set(ledger)==set(freeze["feedback_ids"]),"feedback denominator")
        for r in slow.execute("select * from tasks where kind='preference'"):
            t=body(r)["payload"];facts=t["required_conclusions"]
            if facts["eligibility"]=="long_term_setting_not_confirmed":
                gates.append(facts["feedback_ids"])
        if req:
            byid={e["id"]:e for e in events};support=[byid[k] for k in req["evidence"]]
            quals=read(f/"candidate-windows.json")["qualifications"]
            need(any(set(req["evidence"])==set(ids) for ids in gates) and len({e["context"] for e in support})>=2 and
                 all(e["kind"]=="P1" and e["dim"]==req["dimension"] and e["source_version"]==req["version"]
                     and (e["frame"]+16)/5<=req["at_s"] and quals[e["id"]]["result"]["status"]=="informative"
                     for e in support) and req["sign"]*sum(e["sign"] for e in support)/len(support)>=.5,
                 "unverified P1 trigger")
        for r in pref.execute("select body from audits where action='proposal_committed' order by sequence"):
            record=json.loads(r["body"]);pr=record["proposal"];v=record["result"]["profile_version"]
            need(versions[v]=={**versions[v-1],pr["dimension"]:versions[v-1][pr["dimension"]]+pr["delta"]} and
                 all(ledger[k]["consumed_version"]==v for k in pr["evidence_ids"]),"orphan commit")
            if arm=="cw1":
                need(req and ans and pr["evidence_ids"]==[ans["id"]] and req["dimension"]==pr["dimension"] and
                     pr["source_profile_version"]==req["version"] and req["sign"]==ans["sign"] and pr["delta"]*ans["sign"]>0,
                     "unconfirmed persistent write")
            commits.append(dict(version=v,dim=pr["dimension"],delta=pr["delta"],ids=pr["evidence_ids"]))
    n2=sum(e["kind"]=="P2" for e in events)
    need(n2==int(bool(ans)) and len(commits)==max(versions) and (len(commits)<=1 if arm=="cw1" else not(req or ans)),
         "question/commit bound")
    frozen_score=score_frozen_phase(user,rows[600:],targets=targets,initial_gap_m=initial["gap_m"])
    return dict(run_id=rid,final=final["values"],version=final["version"],events=events,request=req,answer=ans,
                commits=commits,question_count=n2,p1_count=8-n2,withheld=len(withheld),models=dict(models),
                frozen_loss=frozen_score["value"],frozen_score_status=frozen_score["status"],safety=frozen_score["safety"])


def decision(jobs):
    def get(c,a,k): return jobs[c+"__"+a]["final"][k]
    h,s="following_margin_s","progress_speed_mps";tol=1e-9
    drift={a:get("slow_lead",a,h)-get("reference",a,h) for a in ("r4","cw1")}
    bidir={a:get("low_goal",a,s)<21-tol and get("high_goal",a,s)>21+tol for a in ("r4","cw1")}
    neutral=all(abs(get(c,"cw1",h)-2)<=tol and abs(get(c,"cw1",s)-21)<=tol for c in ("reference","slow_lead"))
    env="NOT_EXERCISED" if abs(drift["r4"])<=tol else "PASS" if neutral and abs(drift["cw1"])<=tol else "FAIL"
    target="PASS" if all(bidir.values()) else "FAIL"
    joint="FAIL" if target=="FAIL" or env=="FAIL" else "INCONCLUSIVE" if env=="NOT_EXERCISED" else "PASS"
    return dict(headway_slow_minus_reference=drift,cw1_environment_neutral=neutral,environment=env,
                bidirectional=bidir,target=target,joint=joint)


def analyze():
    need(identity()==read(IDENTITY),"identity drift")
    p=read(PLAN);b=read(RAW/"batch.json")
    need(b["identity_sha256"]==sha(IDENTITY) and b["status"]=="COMPLETED" and
         b["jobs"]=={c["name"]+"__"+a:"COMPLETED" for c in p["cases"] for a in p["arms"]},"incomplete batch")
    jobs={c["name"]+"__"+a:job(p,c,a) for c in p["cases"] for a in p["arms"]}
    need(len({j["run_id"] for j in jobs.values()})==8,"reused store")
    return dict(identity_sha256=sha(IDENTITY),jobs=jobs,primary=decision(jobs),scope="offline development diagnostics only")


if __name__=="__main__":
    output=HERE/"review.json";data=analyze();encoded=(json.dumps(data,indent=2,allow_nan=False)+"\n").encode()
    if sys.argv[1:]==["--emit"]:
        with output.open("xb") as f: f.write(encoded)
    elif not sys.argv[1:]: need(output.read_bytes()==encoded,"nonreproducible diagnostic")
    else: raise SystemExit("use --emit once or no arguments for verification")
    print(data["primary"])
