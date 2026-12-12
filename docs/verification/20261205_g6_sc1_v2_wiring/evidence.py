"""Create once, or reproduce without writes. Never instantiate or resume a study."""
import argparse
from pathlib import Path
import json
import platform

from scripts.check_g6_sc1_v2_fixture import ROOT as RAW, main as headway
from responsivegpt.application import g6_window_candidate as r4
from responsivegpt.application.g6_sc1 import SPEED
from responsivegpt.evaluation.g6_sc1_batch import match, read, require, verify_slot

HERE = Path(__file__).resolve().parent
OLD = r4.ROOT/"docs/verification/20261204_g6_sc1_runner_v1"


def evidence():
    require(r4.digest(OLD/"raw-SHA256SUMS")=="2cc32181ec3b47842672c6103fc631dfe694d5c81d390e4f021712cfe1991c73","legacy inventory drift")
    for line in (OLD/"raw-SHA256SUMS").read_text().splitlines():
        digest, name=line.split(None,1)
        require(r4.digest(r4.ROOT/name)==digest,"legacy raw drift")
    prior=[]
    for arm in "ABC":
        path=r4.ROOT/"runs/g6_fixture_20261204_sc1_runner_v1_take2"/arm
        cfg=read(path/"config.json")
        r=verify_slot(path,arm=arm,coordinate=SPEED,config=cfg,legacy_fixture=True,
                      target=read(path/"evaluation/targets.json")["targets"][cfg["users"][0]])
        match(prior,r,-1)
        prior.append((-1,r))
    reports=dict(python=platform.python_version(),registered_slots_started=0,cloud_requests=0,
                 headway_v2=headway(False),speed_v1_readonly=[r for _,r in prior])
    return {"review.json":json.dumps(reports,indent=2,sort_keys=True,allow_nan=False)+"\n",
            "raw-SHA256SUMS":"".join(f"{r4.digest(p)}  {p.relative_to(r4.ROOT)}\n"
                                     for p in sorted(RAW.rglob("*")) if p.is_file())}


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode",choices=["record","check"])
    record=parser.parse_args().mode=="record"
    for name,value in evidence().items():
        if record:
            with (HERE/name).open("x") as out:
                out.write(value)
        else:
            require((HERE/name).read_text()==value,"evidence drift: "+name)
    print("Verified: new H fixture; archived V raw replay; zero registered starts.")
