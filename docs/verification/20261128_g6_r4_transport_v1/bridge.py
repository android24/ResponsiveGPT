"""Replay a disclosed mechanical unit through the normal cloud slot dispatch with local transports."""
import argparse
from contextlib import closing
from copy import deepcopy
import gzip
import json
import os
from pathlib import Path
import shutil
import socket
import sqlite3
import sys
import tempfile
import traceback
from unittest.mock import patch

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[2]
sys.path[:0]=[str(ROOT/"src"),str(ROOT)]
from capture_frozen import capture
from tests.test_g6_cloud_development import mocked_clients, FixtureSlowProcess, environment
from responsivegpt.application import g6_cloud_contract as contract, g6_window_candidate as candidate
from responsivegpt.application.g6_cloud_runner import CloudDevelopmentRunner
from responsivegpt.interface import g6_cloud_development as cli
from responsivegpt.domain.preference_state import content_hash
from scripts.prepare_g6_holdout import target_fingerprint, environment_fingerprint


def read(path):
    return json.loads(path.read_bytes())


def write(path,body):
    with path.open("x") as stream:
        json.dump(body,stream,ensure_ascii=False,indent=2,allow_nan=False)
        stream.write("\n")


def fixture_inputs():
    initial=dict(ego_speed_mps=20.,lead_speed_mps=20.,gap_m=85.,previous_accel_mps2=0.)
    target=dict(progress_speed_mps=29.,following_margin_s=3.5,comfort_jerk_mps3=1.5)
    groups=[environment_fingerprint(p,initial) for p in ("constant","brake_recover","pulse")]
    unit=dict(simulated_target=target,adaptation_initial=initial,evaluation_initial=initial,
              target_fingerprint=target_fingerprint(target),context_fingerprints=groups)
    prior=ROOT/"docs/verification/20261109_g6_cloud_entry_v1/offline-final/fixtures/g6_cloud_raw/full_history_direct/declared-inputs/exposure-index.json"
    return unit,read(prior),read(cli.POOL/"pool.json")


def refusal(call):
    try:
        call()
    except (PermissionError,ValueError) as error:
        return str(error)
    raise AssertionError("unexpectedly accepted negative control")


def reject_drift(plan_path):
    plan=read(plan_path)
    negatives={}
    for label in ("absent","wrong_method","wrong_arm","legacy_scope"):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/"development-plan.json"
            altered=deepcopy(plan)
            altered["execution_path"]=str(p.resolve())
            if label=="absent":
                del altered["candidate"]
            if label=="wrong_method":
                altered["candidate"]["method_hash"]="0"*64
            if label=="wrong_arm":
                altered["candidate"]["arm"]="transparent_update"
            if label=="legacy_scope":
                altered.pop("candidate")
                altered["scope"]="PUBLIC_SIMULATED_G6_DEVELOPMENT_NOT_G7"
            for field in ("targets","split","exposure_index"):
                shutil.copyfile(plan_path.parent/plan[field],p.parent/plan[field])
            write(p,altered)
            negatives[label]=refusal(lambda:contract.validate_plan(p))
    return negatives


def copy_db(source,dest,tmp):
    with closing(sqlite3.connect(source.resolve().as_uri()+"?mode=ro",uri=True)) as db:
        with closing(sqlite3.connect(tmp)) as snap:
            db.backup(snap)
            snap.execute("PRAGMA journal_mode=DELETE")
    with tmp.open("rb") as src, dest.open("xb") as dst, gzip.GzipFile(fileobj=dst,mode="wb",mtime=0) as archive:
        shutil.copyfileobj(src,archive)
    tmp.unlink()


def export(root,out):
    if (root/"freeze-capsule.json").is_file() and not (out/"preferences.frozen.sqlite.gz").exists():
        capture(root,out)
    for name in ("config.json","run_identity.json","study.json","g6-development-result.json","summary.json","freeze-capsule.json",
                 "execution.owner.json","candidate-entry.json","worker_state.json","worker_lifecycle.jsonl","trajectory.jsonl.gz","candidate-binding.json","candidate-windows.json","g6-connection-fast.jsonl","g6-connection-slow.jsonl"):
        if (root/name).is_file():
            shutil.copyfile(root/name,out/name)
    for name in ("requests.sqlite","slow.sqlite","preferences.sqlite","evaluation/scores.sqlite"):
        source=root/name
        if source.is_file():
            copy_db(source,out/(source.name+".gz"),root/"export.pending")


def main():
    ap=argparse.ArgumentParser()
    ap.add_argument("out",type=Path)
    args=ap.parse_args()
    out=args.out.resolve()
    out.mkdir(parents=True,exist_ok=False)
    def deny(*a,**kw):
        raise RuntimeError("network access prohibited in bridge")
    socket.socket.connect=socket.socket.connect_ex=socket.create_connection=deny
    unit,prior,pool=fixture_inputs()
    with tempfile.TemporaryDirectory() as temp:
        study=Path(temp)/"study"
        with patch.object(contract,"load_private_env",return_value=environment()),patch.object(cli,"collect_exposure",return_value=(prior,pool)),\
             patch("scripts.prepare_g6_holdout.generate_units",return_value=([unit],[])):
            cli.prepare(study,units=1,window_candidate=True)
        path=study/"development-plan.json"
        plan=read(path)
        auth=study/"authorization.json"
        wrong=reject_drift(path)
        cli.authorize(path,approved_sha256=contract.sha(path),approval_text="Temporary local fixture only, no real requests")
        unauthorized=read(auth)
        auth.chmod(0o644)
        cli.atomic_json(auth,dict(unauthorized,plan_sha256="0"*64))
        wrong["other_plan_authorization"]=refusal(lambda:contract.validate_authorization(path,auth))
        cli.atomic_json(auth,unauthorized)
        first=plan["slots"][0]["slot_id"]
        wrong["absent_batch"]=refusal(lambda:cli.execute_slot(path,auth,first))
        full=plan["slots"][-1]
        cfg=cli.slot_config(path,auth,full["slot_id"])
        z=read(study/plan["targets"])["targets_by_unit"][full["unit_id"]]
        where=study/"runs"/full["slot_id"]
        wrong["direct_legacy_constructor"]=refusal(lambda:CloudDevelopmentRunner(where,cfg,z))
        if where.exists() or "candidate cloud entry" not in wrong["direct_legacy_constructor"]:
            raise ValueError("candidate plan can fall back to the legacy constructor")
        write(out/"negative-controls.json",wrong)
        write(out/"declared.json",dict(method=plan["candidate"],budget=plan["budgets"],scope=plan["scope"],plan_sha256=contract.sha(path),
            source=plan["source_sha256"],slots=[s["slot_id"] for s in plan["slots"]],mechanical_inputs=unit,
            environment="synthetic client configuration; historical pre-fixture exposure snapshot; no real authorization retained"))
        marker=dict(plan_sha256=contract.sha(path),authorization_sha256=contract.sha(auth),supervisor_pid=os.getppid())
        deadline=cli.wall_seconds()+plan["budgets"]["max_wall_time_s"]
        write(study/"batch-started.json",dict(**marker,power_guard=None,deadline_wall_s=deadline))
        for slot in plan["slots"]:
            arm=slot["arm"]
            dest=out/arm
            dest.mkdir()
            root=study/"runs"/slot["slot_id"]
            claim=dict(**marker,slot_id=slot["slot_id"],deadline_wall_s=min(deadline,cli.wall_seconds()+plan["binding"]["max_wall_time_s"]))
            write(study/(slot["slot_id"]+".started.json"),claim)
            try:
                with mocked_clients(root),patch.object(CloudDevelopmentRunner,"worker_type",FixtureSlowProcess),\
                     patch.object(cli,"check_readiness",return_value=dict(local_embedding={"transport":"fixture"},cloud_gateway={"transport":"fixture"})),\
                     patch.object(cli,"verify_awake",return_value=None):
                    code=cli.execute_slot(path,auth,slot["slot_id"])
                    if code:
                        raise RuntimeError(f"slot exit {code}")
                print(arm,read(root/"summary.json")["source_frames"],flush=True)
            except BaseException:
                (dest/"failure.txt").write_text(traceback.format_exc())
                raise
            finally:
                if root.exists():
                    export(root,dest)


if __name__=="__main__":
    main()
