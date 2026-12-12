"""Review current offline native plan, legacy bridge, independent split and real stop evidence."""
import argparse
from contextlib import closing
import gzip
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
PLAN = ROOT / "docs/plans/20261129_g6_r4_unit2_admission_v1/development-plan.json"
BRIDGE = ROOT / "runs/g6_r4_unit2_admission_v1/legacy-bridge-b"
OLD = Path("docs/verification/20261128_g6_r4_transport_v1")
LIVE = Path("docs/verification/20261128_g6_r4_cloud_live_v2")


def check(condition, message):
    if not condition:
        raise ValueError(message)


def read(path):
    return json.loads(path.read_bytes())


def verified(path, expected):
    data = path.read_bytes()
    check(sha256(data).hexdigest() == expected, str(path))
    return data


def review(archive):
    from responsivegpt.application import g6_cloud_contract as contract
    from scripts.prepare_g6_holdout import target_fingerprint, environment_fingerprint

    plan = contract.validate_plan(PLAN)
    split = read(PLAN.with_name(plan["split"]))["units"][0]
    index = read(PLAN.with_name(plan["exposure_index"]))
    target = read(PLAN.with_name(plan["targets"]))["targets_by_unit"][split["unit_id"]][split["user_id"]]
    t = target_fingerprint(target)
    c = [environment_fingerprint(k,split[phase+"_initial"]) for k,phase in
         (("constant","adaptation"),("brake_recover","adaptation"),("pulse","evaluation"))]
    check(t == split["target_fingerprint"] and c == split["context_fingerprints"] and
          t not in index["target_fingerprints"]+index["holdout_target_fingerprints"] and
          set(c).isdisjoint(index["context_fingerprints"]+index["holdout_context_fingerprints"]), "unit not fresh")
    check(not any(PLAN.with_name(n).exists() for n in ("authorization.json","batch-started.json","runs")), "unexpected launch")
    seal=json.loads(verified(archive/OLD/"manifest.json","71e778bb573a0b3d7e6c357a4a10d64907c7029283c08e4fda0c4e20f130bd99"))
    arms={}
    for s in plan["slots"]:
        arm=s["arm"]
        new=BRIDGE/arm
        def earlier(name):
            rel="final-bridge/"+arm+"/"+name
            return verified(archive/OLD/rel,seal["files"][rel])
        def projection(data):
            for line in gzip.decompress(data).splitlines():
                r=json.loads(line)
                e=r["execution"]
                yield [r["source_frame"],r["episode_id"],e["risk"],e["outcome"],e["bias_mps2"]]
        rows=list(projection((new/"trajectory.jsonl.gz").read_bytes()))
        check(len(rows)==900 and rows==list(projection(earlier("trajectory.jsonl.gz"))), "physical/decision drift: "+arm)
        result=read(new/"g6-development-result.json")
        check(result["frozen_evaluation"]==json.loads(earlier("g6-development-result.json"))["frozen_evaluation"],
              "frozen evaluator drift: "+arm)
        summary=read(new/"summary.json")
        check(summary["technical_complete"] and summary["frozen_store_unchanged"] and summary["frozen_state_checks"]==300
              and summary["cost"]==json.loads(earlier("summary.json"))["cost"], "freeze or cost: "+arm)
        ids={}
        for role in ("fast","slow"):
            events=list(map(json.loads,(new/f"g6-connection-{role}.jsonl").read_text().splitlines()))
            for ev in events[1:]:
                check(ev["phase"]=="sdk_send" and ev["event"]=="started" and ev["attempt_id"] not in ids, "duplicate send")
                ids[ev["attempt_id"]]=role
        with TemporaryDirectory() as tmp:
            path=Path(tmp)/"ledger.sqlite"
            path.write_bytes(gzip.decompress((new/"requests.sqlite.gz").read_bytes()))
            with closing(sqlite3.connect(path.resolve().as_uri()+"?immutable=1",uri=True)) as db:
                ledger=db.execute("SELECT attempt_id,model,context,state FROM attempts").fetchall()
        check(ids=={aid:("fast" if ctx=="reactive" else "slow") for aid,m,ctx,_ in ledger if m=="gpt-5.2"}
              and all(state=="parsed" for _,_,_,state in ledger),"ledger mismatch")
        arms[arm]=dict(physical_rows=len(rows),frozen_checks=300,cloud_fixture=len(ids),local_fixture=len(ledger)-len(ids))
    real_seal = json.loads(verified(archive/LIVE/"manifest.json","f81f32779ebf770b40e893c5593f3dae330d29622ba51cdb8ff91fe94c6fe410"))
    live = json.loads(verified(archive/LIVE/"live-content-review.json",real_seal["files"]["live-content-review.json"]))
    totals=live["totals"]
    check(totals["executed_frames"]==725 and live["statuses"]=={"FAILED":1,"NOT_STARTED_BATCH_STOP":4} and
          totals["unresolved_requests"]==1 and totals["reserved_tokens"]-totals["local_embedding_reserved_tokens"]==19629,
          "real failure history mismatch")
    return dict(plan_sha256=contract.sha(PLAN),review="OFFLINE_ADMISSION_ONLY",arms=arms,
                old_real_frames=725,old_real_unresolved_tokens=19629,new_unit_executed=False,new_external_calls=0)


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--archive",type=Path,required=True)
    p.add_argument("--output",type=Path,required=True)
    a=p.parse_args()
    data=review(a.archive)
    with a.output.open("x") as f:
        json.dump(data,f,indent=2)
        f.write("\n")
