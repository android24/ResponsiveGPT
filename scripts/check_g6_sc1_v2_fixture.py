"""Offline, single-use H wiring fixture, or read-only verification. No registered launcher."""
import argparse
import json
from pathlib import Path
import socket

from responsivegpt.application import g6_window_candidate as r4
from responsivegpt.application.execution_config import execution_config
from responsivegpt.application.g6_sc1 import HEADWAY, SPEED
from responsivegpt.application.g6_sc1_runner_v2 import SC1StudyV2
from responsivegpt.evaluation.g6_sc1_batch import match, verify_slot
from responsivegpt.infrastructure.atomic_io import atomic_json

ROOT = r4.ROOT/"runs/g6_fixture_20261205_sc1_headway_v2"
UID = "engineering-subject"
INITIAL = dict(ego_speed_mps=16., lead_speed_mps=16., gap_m=41.5, previous_accel_mps2=0.)
PROFILE = {HEADWAY:2.3, SPEED:16., "comfort_jerk_mps3":1.5}
TARGET = {**PROFILE, HEADWAY:2.15}
CONFIG = execution_config(users=[UID],initial=INITIAL,initial_preferences={UID:PROFILE},max_frames=900,
                          run_limits=dict(max_attempts=1200,max_tokens=3000000,stop_on_unresolved=True))


def main(execute):
    def prohibit(*args,**kwargs):
        raise PermissionError("offline engineering only")
    socket.create_connection=socket.socket.connect=socket.socket.connect_ex=prohibit
    state = dict(scope="nonregistered wiring only",registered_slots_started=0, jobs=dict.fromkeys("ABC","NOT_STARTED"),
                 fixture_sha256=r4.digest(Path(__file__)))
    if execute:
        ROOT.mkdir(exist_ok=False)
        atomic_json(ROOT/"batch.json",state)
    prior = []
    for arm in "ABC":
        path=ROOT/arm
        try:
            if execute:
                state["jobs"][arm]="STARTED"
                atomic_json(ROOT/"batch.json",state)
                study=SC1StudyV2(path,CONFIG,{UID:TARGET},compensation_arm=arm,coordinate=HEADWAY,evaluation_initial=INITIAL)
                try:
                    study.run()
                    r4.save_receipts(study)
                    atomic_json(path/"cw1.json",dict(request=study.confirmation.request,answer=study.confirmation.answer))
                finally:
                    study.close()
            result=verify_slot(path,config=CONFIG,target=TARGET,coordinate=HEADWAY,arm=arm)
            match(prior,result,-1)
            prior.append((-1,result))
            state["jobs"][arm]="VERIFIED"
        except BaseException as error:
            if execute:
                state["jobs"][arm]="FAILED"
                state["error"]=repr(error)
                atomic_json(ROOT/"batch.json",state)
            raise
        if execute:
            atomic_json(ROOT/"batch.json",state)
    return dict(scope=state["scope"], reports=[r for _,r in prior])


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    modes=p.add_mutually_exclusive_group(required=True)
    modes.add_argument("--new-fixture",action="store_true")
    modes.add_argument("--verify",action="store_true")
    args=p.parse_args()
    print(json.dumps(main(args.new_fixture),sort_keys=True,allow_nan=False,indent=2))
