"""Read sealed evidence. Reconcile every request and compare the two independently owned executions."""
from contextlib import contextmanager, closing
import gzip
import hashlib
import json
from pathlib import Path
import shutil
import sqlite3
import sys
import tempfile

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[2]
OLD=HERE.parent/"20261126_g6_window_writer_shadow_v1"
sys.path[:0]=[str(ROOT/"src"),str(ROOT),str(OLD)]
from ledger_snapshot import reconcile
from window_writer import replay_window, require, content_hash
from responsivegpt.application.effective_snapshot import EffectiveSnapshot
from responsivegpt.application.preference_reasoning import validate_output
from responsivegpt.application import g6_cloud_contract as contract, g6_window_candidate as candidate
from responsivegpt.interface.g6_cloud_development import ledger_cost

def read(path):
    return json.loads(path.read_bytes())


@contextmanager
def database(source):
    with tempfile.TemporaryDirectory() as tmp:
        path=Path(tmp)/"snapshot.sqlite"
        with gzip.open(source,"rb") as src, path.open("wb") as dest:
            shutil.copyfileobj(src,dest)
        with closing(sqlite3.connect(path.as_uri()+"?immutable=1",uri=True)) as db:
            db.row_factory=sqlite3.Row
            require(db.execute("PRAGMA quick_check").fetchone()[0]=="ok","snapshot integrity")
            yield db,path


def trace(arm,folder,user):
    archive=OLD/"five-arms-verified"/arm
    count=0
    with gzip.open(archive/"trajectory.jsonl.gz","rt") as old,gzip.open(folder/"trajectory.jsonl.gz","rt") as new:
        for i,(prior,row) in enumerate(zip(map(json.loads,old),map(json.loads,new),strict=True)):
            require(row["source_frame"]==prior["source_frame"]==i and row["episode_id"]==prior["episode_id"],"frame identity")
            x=row["execution"]
            y=prior["execution"]
            # Independently validate each snapshot's owner-specific hash. The two fixture IDs differ.
            for record,owner in ((x,user),(y,"owned-clock-fixture")):
                snap=EffectiveSnapshot.from_dict(record["effective_snapshot"])
                require(snap.user_id==owner and record["outcome"]["observation"]["user_id"]==owner
                        and record["controller"]["risk"]["user_id"]==record["outcome"]["user_id"]==owner,"owner mismatch")
            for r in (x,y):
                r["controller"]["risk"].pop("user_id")
                r["outcome"].pop("user_id")
                r["outcome"]["observation"].pop("user_id")
            require(all(x[k]==y[k] for k in ("controller","outcome","bias_mps2","normal_success")),f"{arm} physical drift at {i}")
            owner_fields={"user_id","profile_hash","effective_hash","snapshot_id"}
            require({k:v for k,v in x["effective_snapshot"].items() if k not in owner_fields}==
                    {k:v for k,v in y["effective_snapshot"].items() if k not in owner_fields},"effective preference drift")
            if arm=="full" and "clock_cut" in y:
                require(x["clock_cut"]["candidate"]==candidate.METHOD and x["clock_cut"]["frame"]==i,"clock missing")
            if arm!="full":
                require("clock_cut" not in x,"control acquired candidate evidence")
            count+=1
    require(count==900,"short trace")
    return count


def verify_arm(arm):
    folder=HERE/"final-bridge"/arm
    s=read(folder/"summary.json")
    cfg=read(folder/"config.json")
    owner=read(folder/"run_identity.json")
    rid=owner["run_id"]
    study=read(folder/"study.json")
    freeze=read(folder/"freeze-capsule.json")
    user=cfg["users"][0]
    expected=candidate.METHOD if arm=="full" else arm
    entry=read(folder/"candidate-entry.json")
    require(entry["comparison"]==candidate.method_contract()==cfg["g6_binding"]["study_method"] and entry["effective_method"]==expected
            and entry==s["candidate_entry"] and entry["execution_identity"]==owner["identity_hash"] and entry["run_id"]==rid
            and entry["plan_sha256"]==cfg["g6_binding"]["plan_sha256"] and entry["study_sha256"]==contract.sha(folder/"study.json") and
            owner["identity"]["study"]==study and s["study_graph"]==study and owner["identity"]["config"]==cfg,"run method")
    require(read(folder/"g6-development-result.json")["summary"]==s and s["technical_complete"] and s["frozen_state_checks"]==300 and s["frozen_store_unchanged"],"caller result")
    frames=trace(arm,folder,user)
    usage=reconcile(folder/"requests.sqlite.gz",rid,owner["identity_hash"])
    require(usage==s["cost"] and not usage["unresolved_requests"] and not usage["protocol_failures"],"request totals")
    with database(folder/"requests.sqlite.gz") as (db,path):
        cost=ledger_cost(path,embedding_model=cfg["g6_binding"]["binding"]["embedding_model"])
        require(cost["unknown_usage_requests"]==cost["unresolved_requests"]==0 and cost["local_embedding_unmetered"]==usage["unknown_requests"]
                and cost["local_embedding_reserved_tokens"]==usage["reserved_tokens"],"reserved usage")
        require(usage["attempts"]<=cfg["run_limits"]["max_attempts"] and usage["known_tokens"]+usage["reserved_tokens"]<=cfg["run_limits"]["max_tokens"],"slot budget")
    with database(folder/"preferences.frozen.sqlite.gz") as (db,path):
        require(contract.sha(path)==freeze["preference_store_sha256"] and freeze["run_id"]==rid,"frozen DB bytes")
        require(not db.execute("SELECT 1 FROM feedback WHERE feedback_id LIKE 'P1:episode:2:%'").fetchone(),"frozen vote")
        votes=[dict(r) for r in db.execute("SELECT feedback_id,status,consumed_version FROM feedback ORDER BY rowid")]
        versions=db.execute("SELECT COUNT(*) FROM versions").fetchone()[0]
        require(versions-1==freeze["state"]["version"] and all(db.execute("SELECT count(*) FROM "+table).fetchone()[0]==count for table,count in freeze["table_counts"].items()),"frozen contents")
    with database(folder/"scores.sqlite.gz") as (db,path):
        delivered=[dict(r) for r in db.execute("SELECT * FROM deliveries ORDER BY arrived_at")]
        require(len(delivered)==12 and all(r["feedback_id"]==f'P1:episode:{i//4}:frame:{300*(i//4)+60*(i%4)}'
                and r["arrived_at"]==(300*(i//4)+60*(i%4)+16)/5 for i,r in enumerate(delivered)),"opportunities")
        require(all(json.loads(r["result"])["status"]=="withheld_frozen_evaluation" for r in delivered[8:]),"frozen delivery")
    w=read(folder/"worker_state.json")
    events=list(map(json.loads,(folder/"worker_lifecycle.jsonl").read_text().splitlines()))
    require(w["status"]=="stopped" and w["run_id"]==rid and w["pid"]!=w["parent_pid"] and events[-1]["exit_code"]==0,"slow worker cleanup")
    out=dict(arm=arm,run_id=rid,frames=frames,frozen_checks=300,evaluation_deliveries_withheld=4,
             persistent_updates=versions-1,attempts=usage["attempts"],known_tokens=usage["known_tokens"],embedding_reservation=usage["reserved_tokens"],
             unmetered_embeddings=usage["unknown_requests"],unresolved=0,worker_clean=True)
    if arm!="full":
        require(not (folder/"candidate-binding.json").exists() and not (folder/"candidate-windows.json").exists(),"candidate applied to control")
        return out
    b=read(folder/"candidate-binding.json")
    packet=read(folder/"candidate-windows.json")
    qs=packet["qualifications"]
    require(b["method_hash"]==content_hash(b["identity"])==s["candidate_evidence"]["method_hash"]==candidate.METHOD and
            b["run_id"]==packet["run_id"]==rid and b["execution_identity"]==owner["identity_hash"] and
            content_hash(packet)==s["candidate_evidence"]["receipt_sha256"],"candidate receipt binding")
    require(len(qs)==len(packet["inputs"])==8 and freeze["state"]["values"]["progress_speed_mps"]==20.5,"Full positive control")
    for fid,data in packet["inputs"].items():
        result=replay_window(data["capsule"],data["window"],data["feedback"],data["owner"])
        q=qs[fid]
        require(q["input_hash"]==content_hash(data) and q["result"]==result and q["result_hash"]==content_hash(result)
                and q["method_hash"]==candidate.METHOD and data["owner"]["run_id"]==rid,"window replay")
    with database(folder/"slow.sqlite.gz") as (db,path):
        tasks=[]
        for row in db.execute("SELECT * FROM tasks WHERE kind='preference' ORDER BY rowid"):
            body=json.loads(row["body"])
            response=json.loads(row["response"])
            task=body["payload"]
            require(row["body_hash"]==content_hash(body) and row["response_hash"]==content_hash(response) and
                    body["cache_context"]["candidate_method_hash"]==candidate.METHOD,"slow scope")
            prop=validate_output(task,response)
            ids=prop["feedback_ids"]
            require(all(c["selectability"]=="window_informative" and c["window_result_hash"]==qs[k]["result_hash"]
                        for k,c in zip(ids,task["required_conclusions"]["constraints"],strict=True)),"slow receipt")
            tasks.append([len(ids),json.loads(row["result"])["status"]])
        require(tasks==[[1,"held"],[2,"held"],[3,"held"],[4,"held"],[5,"committed"],[1,"held"],[2,"held"],[3,"held"]],"slow transitions")
    require(sum(v["consumed_version"]==1 for v in votes)==5 and sum(v["status"]=="pending" for v in votes)==3,"consumption")
    out.update(window_count=len(qs),window_validations=packet["validations"],slow_tasks=tasks,consumed=5,pending=3)
    return out


if __name__=="__main__":
    reports=[verify_arm(arm) for arm in contract.ARMS]
    declared=read(HERE/"final-bridge/declared.json")
    require(declared["source"]==contract.source_hashes(),"source drift since bridge")
    print(json.dumps(dict(arms=reports,physical_frames=sum(r["frames"] for r in reports),
                          frozen_checks=sum(r["frozen_checks"] for r in reports),local_attempts=sum(r["attempts"] for r in reports),
                          known_fixture_tokens=sum(r["known_tokens"] for r in reports),embedding_reservations=sum(r["embedding_reservation"] for r in reports),
                          external_requests=0),indent=2))
