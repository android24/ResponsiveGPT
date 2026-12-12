"""Run the declared mechanical G6 pre-send plan once. Never use account credentials."""
import argparse
from collections import Counter
import gzip
import json
import os
from pathlib import Path
import sqlite3
import sys
from contextlib import closing

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/"src"),str(ROOT)]
from responsivegpt.application import g6_cloud_contract as contract, g6_presend_plan as presend
from responsivegpt.application.g6_window_cloud_runner import WindowCloudDevelopmentRunner
from responsivegpt.evaluation.staged_preference import score_frozen_phase
from responsivegpt.interface import g6_cloud_development as cli
from tests.g6_presend_wire import FixtureWorker, deny_network, fixture


class InMemoryRunner(WindowCloudDevelopmentRunner):
    worker_type=FixtureWorker


def read(path):
    return json.loads(path.read_bytes())


def lines(path):
    return [json.loads(v) for v in path.read_text().splitlines()]


def trajectory(path):
    with gzip.open(path) as f:
        for row in map(json.loads,f):
            e=row["execution"]
            yield row["source_frame"],row["episode_id"],e["outcome"],e["risk"],e["bias_mps2"]


def require(value, message):
    if not value:
        raise ValueError(message)


def compare(root,arm,score,seal):
    ref=ROOT/presend.REFERENCE/arm
    for name in ("trajectory.jsonl.gz","summary.json","g6-development-result.json"):
        require(contract.sha(ref/name)==seal[str((ref/name).relative_to(ROOT))],"reference changed: "+name)
    a=list(trajectory(root/"trajectory.jsonl.gz"))
    require(len(a)==900 and a==list(trajectory(ref/"trajectory.jsonl.gz")),"trajectory mismatch")
    s=read(root/"summary.json")
    require(s["technical_complete"] and s["frozen_store_unchanged"] and s["frozen_state_checks"]==300,"incomplete freeze")
    require(s["cost"]==read(ref/"summary.json")["cost"],"usage changed")
    require(score==read(ref/"g6-development-result.json")["frozen_evaluation"],"frozen score changed")
    with closing(sqlite3.connect((root/"requests.sqlite").as_uri()+"?mode=ro",uri=True)) as db:
        chat=db.execute("select attempt_id,context,state from attempts where model='gpt-5.2'").fetchall()
        dispatch=Counter(x[0] for x in db.execute("select attempt_id from events where state='dispatch_started'"))
    dials=lines(root/"g6-presend-dials.jsonl")
    counts={}
    for role in ("fast","slow"):
        wire=lines(root/("wire-"+role+".jsonl"))
        ids={i for i,ctx,state in chat if (ctx=="reactive")== (role=="fast")}
        binding=read(root/("transport-"+role+".json"))
        require(ids and Counter(r["attempt_id"] for r in wire)==Counter(ids) and
                all(r["pid"]==binding["pid"] for r in wire),"wire-to-ledger mismatch: "+role)
        require(all(dispatch[i]==1 for i in ids),"logical dispatch repeated")
        trace=[r for r in dials if r["attempt_id"] in ids]
        retries=[r for r in trace if r["event"]=="tcp_timeout_before_stream"]
        require(len(retries)==1 and any(r["attempt_id"]==retries[0]["attempt_id"] and r["event"]=="tcp_connected"
                                        and r["dial"]==2 for r in trace),"missing bounded recovery")
        counts[role]=len(ids)
    require(all(state=="parsed" for _,_,state in chat),"unresolved fixture chat")
    require(read(root/"transport-fast.json")["pid"]!=read(root/"transport-slow.json")["pid"],"worker not separate")
    return dict(arm=arm,matched_frames=900,frozen_checks=300,synthetic_posts=counts,matched_cost=True,
                matched_frozen_score=True,one_injected_recovery_per_role=True)


def main(path):
    deny_network()
    path=path.resolve()
    cli.gate()
    plan=contract.validate_plan(path)
    require(plan["scope"]==presend.SCOPE,"not an offline qualification plan")
    folder=path.parent
    if any((folder/n).exists() for n in ("authorization.json","runs","offline-fixture.json","batch-started.json")):
        raise PermissionError("Fixture already used or owned; preserve results")
    h=contract.sha(path)
    base=ROOT/"docs/verification/20261129_g6_r4_unit2_reconcile_v1/manifest.json"
    require(contract.sha(base)=="64f47263d538682f24de1940a3bb153f2217888b9a764467795a573b49535917","wrong comparison seal")
    reference=read(base)["raw"]
    ticket=folder/"offline-fixture.json"
    cli.claim_once(ticket,dict(plan_sha256=h,cloud_inference_allowed=False))
    deadline=cli.wall_seconds()+plan["budgets"]["max_wall_time_s"]
    cli.claim_once(folder/"batch-started.json",dict(scope=presend.SCOPE,supervisor_pid=os.getpid(),
                                                  deadline_wall_s=deadline,power_guard=None,plan_sha256=h))
    state=dict(plan_sha256=h,status="RUNNING",results=[],cloud_inference_calls=0,scientific_support="NOT_EVALUATED")
    status=folder/"offline-status.json"
    cli.atomic_json(status,state)
    try:
        for slot in plan["slots"]:
            sid=slot["slot_id"]
            state["active"]=sid
            cli.atomic_json(status,state)
            root=folder/"runs"/sid
            cfg=contract.normalize_config(slot["public_execution"],binding=plan["binding"],plan_path=path,plan_sha256=h,
                    authorization_path=ticket,authorization_sha256=contract.sha(ticket),slot_id=sid)
            cli.claim_once(folder/(sid+".started.json"),dict(scope=presend.SCOPE,slot_id=sid,
                deadline_wall_s=min(deadline,cli.wall_seconds()+plan["binding"]["max_wall_time_s"])))
            targets=read(folder/plan["targets"])["targets_by_unit"][slot["unit_id"]]
            with fixture(path,root):
                runner=InMemoryRunner(root,cfg,targets)
                try:
                    summary=runner.run()
                    require(summary["technical_complete"],summary["status"])
                    rows=[dict(source_frame=f,**r) for f,r in runner.store.rows("outcome")]
                    score=score_frozen_phase(cfg["users"][0],rows,targets=targets,initial_gap_m=slot["evaluation_initial"]["gap_m"])
                    cli.atomic_json(root/"offline-frozen-score.json",score)
                finally:
                    runner.close()
            result=compare(root,slot["arm"],score,reference)
            state["results"].append(result)
            cli.atomic_json(status,state)
            print(json.dumps(result),flush=True)
        state.update(status="OFFLINE_QUALIFIED",active=None)
    except BaseException as exc:
        state.update(status="STOPPED",error_type=type(exc).__name__)
        raise
    finally:
        cli.atomic_json(status,state)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plan",required=True,type=Path)
    main(parser.parse_args().plan)
