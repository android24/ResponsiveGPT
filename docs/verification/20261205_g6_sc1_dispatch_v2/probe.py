"""Single nonregistered real handoff; inject a stop before constructing a second study."""
import argparse
import json
from pathlib import Path
from unittest.mock import patch

from scripts import run_g6_sc1_registered_v2 as driver
from scripts.check_g6_sc1_v2_fixture import CONFIG, TARGET
from responsivegpt.application.g6_sc1 import HEADWAY, SPEED
from responsivegpt.application.execution_runner import source_identity
from responsivegpt.evaluation.g6_sc1_batch import verify_slot

ROOT = driver.ROOT
RAW = Path("runs/g6_fixture_20261205_sc1_ordered_handoff_v2")
TRIP = "injected probe stop before constructing study 2"


def exercise():
    slots=[]
    for d in (HEADWAY,SPEED):
        for s in (-1,1):
            for a in "ABC":
                slots.append(dict(coordinate=d,expected_sign=s,arm=a,workspace=str(RAW/f"probe-{len(slots):02}")))
    slots[0].update(public_config=CONFIG,evaluator_target=TARGET)
    plan=dict(batch_root=str(RAW),slots=slots,source_tree_sha256=driver.old.identity(source_identity()),
              scope="one nonregistered mechanical handoff only",total_caps=dict(physical_jobs=1,cloud_tokens=0))
    digest=driver.old.identity(plan)
    release=driver.approval(plan,digest,"local engineering harness only; not a registered release")
    original=driver.run_and_review
    def first_only(path,entry,source):
        if path==ROOT/RAW/"probe-00":
            return original(path,entry,source)
        state=driver.old.read(ROOT/RAW/"batch.json")["slots"]
        driver.require(path==ROOT/RAW/"probe-01" and state[0]["status"]=="VERIFIED" and
                       state[1]["status"]=="STARTED" and not path.exists(),"incorrect handoff order")
        raise ValueError(TRIP)
    try:
        with patch.object(driver,"run_and_review",side_effect=first_only):
            driver.sequence(plan,digest,release,ROOT/RAW)
    except ValueError as error:
        if str(error)!=TRIP:
            raise
    else:
        raise ValueError("probe unexpectedly continued")


def check():
    batch=driver.old.read(ROOT/RAW/"batch.json")
    slots=batch["slots"]
    driver.require(batch["status"]=="STOPPED" and batch["error"]=="ValueError: "+TRIP and
                   [s["status"] for s in slots]==["VERIFIED","ENGINEERING_FAILURE"]+["NOT_STARTED"]*10,
                   "incorrect stop evidence")
    actual=sorted(p.name for p in (ROOT/RAW).iterdir() if p.is_dir())
    driver.require(actual==["probe-00"],"unexpected extra study")
    path=ROOT/RAW/actual[0]
    raw=driver.old.read(path/"raw-sha256.json")
    driver.require(set(raw)=={str(p.relative_to(path)) for p in path.rglob("*") if p.is_file() and p!=path/"raw-sha256.json"},
                   "raw inventory changed")
    for name,digest in raw.items():
        driver.old.check_member(path,name,digest)
    report=verify_slot(path,config=CONFIG,target=TARGET,coordinate=HEADWAY,arm="A")
    driver.require(slots[0]["report"]==dict(report,raw_inventory_sha256=driver.old.sha(path/"raw-sha256.json")),
                   "review did not reproduce")
    return dict(scope="nonregistered engineering only",status=batch["status"],expected_failure=batch["error"],
                real_studies=len(actual),source_frames=report["source_frames"],registered_jobs=0,cloud_requests=0,
                untouched_after_stop=10,raw_files=len(raw),raw_inventory_sha256=slots[0]["report"]["raw_inventory_sha256"])


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command",choices=("exercise","check"))
    if parser.parse_args().command=="exercise":
        exercise()
    print(json.dumps(check(),indent=2))
