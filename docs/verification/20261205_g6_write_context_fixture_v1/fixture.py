"""Nonregistered engineering sentinel only. Neither register inputs nor resume a slot."""
import sys
import time
from pathlib import Path

from scripts import run_g6_commit_permission as old
from scripts.run_g6_sc1_registered_v2 import route, verify_inventory

HERE = Path(__file__).resolve().parent
DESIGN = old.ROOT/"docs/plans/20261205_g6_write_context_design_v1/SHA256SUMS"
PIN = "a88395fbf714e8210fd59c2fca90df4080fe88f82185bd1c9db1aa00e9e0c7cb"
RAW = old.ROOT/"runs/g6_fixture_write_context_v1"
OFFSETS = {"limited":-2., "room":2.}
get, require = old.read, old.require


def inputs(label):
    # Only the previously exposed *engineering* write fixture; not a generated study unit.
    cfg, initial, target, _ = old.inputs("fixture", {"evaluator_cell":"c01"})
    base = cfg["initial_preferences"][cfg["users"][0]][old.plan.SPEED]
    initial = {**initial, "lead_speed_mps":base+OFFSETS[label]}
    reserved = get(old.plan.FROZEN/"exposure.json")
    require(old.plan.environment_fingerprint("pulse",initial) not in reserved["reserved_contexts"] and
            old.plan.target_fingerprint(target[cfg["users"][0]]) not in reserved["reserved_targets"], "reserved input")
    return cfg, initial, target


def run_slot(label):
    cfg, initial, target = inputs(label)
    root = RAW/label
    old.fresh(root)
    with old.offline():
        study = old.PersistentWriteStudy(root,cfg,target,permission="allow",evaluation_initial=initial)
        try:
            before = study.session.committer
            result = study.run()
            require(result["technical_complete"] and result["source_frames"]==900, "incomplete fixture")
            for writer in (before,study.session.committer):
                try:
                    writer.commit(cfg["users"][0],{},now_s=180)
                except PermissionError:
                    continue
                raise RuntimeError("retained write authority")
            old.r4.save_receipts(study)
            old.exclusive_json(root/"cw1.json",dict(request=study.confirmation.request,
                               answer=study.confirmation.answer,frozen_denials=2))
        finally:
            study.close()


def main():
    route()
    require(old.sha(DESIGN)==PIN, "different design")
    verify_inventory(DESIGN)
    for label in OFFSETS:
        inputs(label)
    old.fresh(RAW)
    RAW.mkdir()
    states = dict.fromkeys(OFFSETS, "NOT_STARTED")
    def record(status, **other):
        old.atomic_json(RAW/"batch.json",dict(scope="NONREGISTERED_ENGINEERING",design_sha256=PIN,
                        status=status,slots=states,registered_dispatch=False,**other))
    record("STARTED")
    try:
        for label in OFFSETS:
            states[label]="RUNNING"
            record("RUNNING")
            old.supervised([sys.executable,"-B",str(Path(__file__).resolve()),label],
                           time.monotonic()+900,RAW/(label+".log"))
            states[label]="CLOSED"
            record("RUNNING")
        record("CLOSED_PENDING_COMPARISON")
    except BaseException as exc:
        states[label]="INTERRUPTED"
        record("STOPPED",error=str(exc))
        raise


if __name__=="__main__":
    if len(sys.argv)==1:
        main()
    else:
        label, = sys.argv[1:]
        require(label in OFFSETS and get(RAW/"batch.json")["slots"][label]=="RUNNING", "unclaimed fixture")
        run_slot(label)
