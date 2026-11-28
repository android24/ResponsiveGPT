"""Verify matched public inputs, raw outcomes, score opportunities, resource ledgers and frozen stores."""
import gzip
import hashlib
import json
from pathlib import Path

from run_shadow import HERE, PLAN, sha
from verify_study import database, read
from window_writer import content_hash, require
from ledger_snapshot import reconcile
from responsivegpt.application.g6_staged import ARMS


def main():
    root=HERE/"five-arms-verified"
    binding=read(root/"binding.json")
    require(binding["plan_sha256"]==sha(PLAN.with_name("five-arm-engineering.md")) and binding["adapter_sha256"]==sha(HERE/"five_arm.py")
            and binding["writer_check_sha256"]==sha(HERE/"verified-writer.json") and binding["mechanisms_sha256"]==sha(HERE/"mechanism.json"),"suite registration")
    reports=[]
    common=None
    cost=0
    for arm in ARMS:
        folder=root/arm
        summary=read(folder/"summary.json")
        freeze=read(folder/"freeze-capsule.json")
        study=read(folder/"study.json")
        cfg=read(folder/"config.json")
        data=read(folder/"observations.json")
        require(data["arm"]==study["arm"]==arm and summary["source_frames"]==900 and summary["technical_complete"]
                and summary["frozen_store_unchanged"] and summary["frozen_state_checks"]==300,"incomplete phases")
        require(data["run"]==summary["run_id"]==freeze["run_id"] and sha(folder/"study.json")==freeze["study_sha256"],"study owner")
        raw=gzip.decompress((folder/"preferences.sqlite.gz").read_bytes())
        require(hashlib.sha256(raw).hexdigest()==freeze["preference_store_sha256"],"frozen bytes")
        db=database(folder/"preferences.sqlite.gz")
        try:
            versions=[dict(r) for r in db.execute("SELECT * FROM versions ORDER BY version")]
            counts={k:db.execute("SELECT count(*) FROM "+k).fetchone()[0] for k in freeze["table_counts"]}
            require(counts==freeze["table_counts"],"frozen table counts")
            require(not db.execute("SELECT 1 FROM feedback WHERE feedback_id LIKE 'P1:episode:2:%'").fetchone(),"frozen feedback entered learner")
        finally:
            db.close()
        events=data["deliveries"]
        schedule=[(e["feedback_id"],e["arrived_at"]) for e in events]
        expected=[(f"P1:episode:{ep}:frame:{start}",(start+16)/5)
                  for ep in range(3) for start in (300*ep+i for i in (0,60,120,180))]
        require(schedule==expected and all(json.loads(e["result"])["status"]=="withheld_frozen_evaluation" for e in events[8:]),"feedback opportunity mismatch")
        common_inputs=dict(initial=cfg["initial"],evaluation_initial=study["evaluation_initial"],programs=cfg["programs"],
                           user=cfg["users"],stages=study["phases"],starts=data["starts"],evaluator=data["evaluator_identity"],
                           limits=cfg["run_limits"],opportunities=schedule,transport=cfg["inference_mode"])
        if common is None:
            common=common_inputs
        require(common==common_inputs and cfg["inference_mode"]=="offline_contract","unequal inputs")
        usage=summary["cost"]
        require(reconcile(folder/"requests.sqlite.gz",data["run"],data["execution_identity"])==usage,"independent raw resource mismatch")
        require(usage["attempts"]<=cfg["run_limits"]["max_attempts"] and usage["known_tokens"]<=cfg["run_limits"]["max_tokens"]
                and usage["unresolved_requests"]==usage["reserved_tokens"]==0,"resource boundary")
        cost+=usage["attempts"]
        physical=0
        collisions=0
        trajectory_hash=hashlib.sha256()
        prior=HERE/"five-arms"/arm
        with gzip.open(folder/"trajectory.jsonl.gz","rt") as stream, gzip.open(prior/"trajectory.jsonl.gz","rt") as old:
            for i,(row,previous) in enumerate(zip(map(json.loads,stream),map(json.loads,old),strict=True)):
                ep=i//300
                exe=row["execution"]
                fields=("effective_snapshot","controller","outcome","bias_mps2")
                digest=content_hash([exe[k] for k in fields])
                require(digest==content_hash([previous["execution"][k] for k in fields]),"physical bridge drift")
                trajectory_hash.update(bytes.fromhex(digest))
                require(row["source_frame"]==i and row["episode_id"]==f"episode:{ep}" and exe["outcome"]["before"]["local_frame"]==i%300
                        and exe["outcome"]["observation"]["source_time_s"]==i/5,"physical sequence")
                if i%300==0:
                    require(exe["outcome"]["before"]==data["starts"][ep],"initial state")
                if ep==2:
                    require(exe["effective_snapshot"]["profile_version"]==freeze["state"]["version"] and
                            exe["effective_snapshot"]["profile_hash"]==freeze["state"]["content_hash"],"executed frozen state changed")
                physical+=1
                collisions+=bool(exe["outcome"]["collision"])
        require(physical==900 and collisions==summary["outcomes"]["collision"],"trajectory completeness")
        updates=[v for v in data["committed"] if v["result"]["persistent_changed"]]
        require(len(versions)==len(updates)+1 and versions[-1]["content_hash"]==freeze["state"]["content_hash"],"update audit")
        if arm=="full":
            q=read(folder/"qualifications.json")
            reference=read(HERE/"runs/ledger-verified/qualifications.json")
            require({f:v["result"] for f,v in q.items()}=={f:v["result"] for f,v in reference.items()},"instrumentation affected window branches")
            require(len(updates)==1 and updates[0]["proposal"]["feedback_ids"]==read(HERE/"verified-writer.json")["runs"]["ledger-verified"]["committed_ids"],"Full vote drift")
        if arm=="fixed_profile":
            require(not updates,"fixed arm updated")
        reports.append(dict(arm=arm,run_id=data["run"],factual_frames=physical,attempts=usage["attempts"],fixture_tokens=usage["known_tokens"],
                            persistent_updates=len(updates),frozen_checks=300,withheld=4,collision=collisions,
                            final_values=freeze["state"]["values"],physical_bridge_sha256=trajectory_hash.hexdigest(),
                            reconciled_ledger=True,elapsed_s=summary["wall_elapsed_s"],peak_parent_rss_bytes=summary["rss_parent_bytes"]))
    require(len({r["run_id"] for r in reports})==5,"shared database owner")
    print(json.dumps(dict(common_input_sha256=content_hash(common),physical_frames=sum(r["factual_frames"] for r in reports),
          frozen_checks=sum(r["frozen_checks"] for r in reports),local_attempts=cost,external_requests=0,arms=reports),indent=2))


if __name__=="__main__":
    main()
