"""Verify complete historical pairs from raw archived configurations and frozen windows."""
import argparse
from collections import defaultdict
import hashlib
import json
from pathlib import Path
from statistics import mean

from audit import Evidence, HERE, near, require, window_table


def digest(obj):
    return hashlib.sha256(json.dumps(obj,sort_keys=True,separators=(",",":")).encode()).hexdigest()


def measure(load, row):
    config,study,goal,owner,summary=(load(p) for p in (
        "config.json","study.json","evaluation/targets.json","run_identity.json","summary.json"))
    uid,=config["users"]
    require(owner["identity"]["config"]==config and owner["identity"]["study"]==study and
            owner["run_id"]==summary["run_id"] and study["arm"]==row["arm"] and
            summary["technical_complete"] and summary["frozen_store_unchanged"] and summary["frozen_state_checks"]==300,
            "owner, arm or frozen phase mismatch")
    windows=window_table([w for w in summary["declared_preference_windows"] if w["episode_id"]=="episode:2"])
    loss=mean(w["loss"] for w in windows)
    near(loss,row["frozen_loss"])
    contract={k:config[k] for k in ("users","programs","initial","initial_preferences","max_frames","feedback_program",
                                     "fixture_bias","protocol","inference_mode","run_limits")}
    contract.update(target=goal["targets"][uid],evaluation_initial=study["evaluation_initial"],
                    slots=study["feedback_query_indices"],adaptation_limit=study["adaptation_feedback_limit"],
                    phases=study["phases"],backend=config["g6_binding"]["binding"],
                    controller=owner["identity"]["source"]["src/responsivegpt/application/longitudinal_risk.py"],
                    simulator=owner["identity"]["source"]["src/responsivegpt/simulation/longitudinal_env.py"])
    return dict(run_id=owner["run_id"],contract_sha256=digest(contract),contract=contract,windows=windows,loss=loss,
                reasoning=config["reasoning_mode"],writer=config["update_rule"])


def run():
    e=Evidence()
    old=e.member("20261125_g6_decision_v1","analysis.json")
    units=defaultdict(dict)
    for row in old["outcomes"]:
        path=Path(row["raw_run"])
        folder=path.parts[2]
        def load(filename):
            return e.member(folder,str(Path(*path.parts[3:])/filename))
        units[row["unit_id"]][row["arm"]]=(measure(load,row) if row["observed"] else
                                             dict(loss=None,status=row["batch_status"],frames=row["frames"]))
    name="20261201_g6_pair_0002_live_v1"
    for row in e.member(name,"terminal-review.json")["arms"]:
        path="docs/plans/20261201_g6_presend_real_pair_0002/runs/dev-cloud-r4-presend-pair-0002__"+row["arm"]+"/"
        def load(filename):
            return e.member(name,path+filename,raw=True)
        units["presend-0002"][row["arm"]]=measure(load,dict(arm=row["arm"],frozen_loss=row["frozen_value"]))
    comparisons=[]
    for uid,arms in sorted(units.items()):
        for candidate,control in (("full","fixed_profile"),("full","transparent_update"),("transparent_update","fixed_profile"),
                                  ("full","full_history_direct"),("full","respond_pattern_plus_transparent")):
            if candidate not in arms or control not in arms:
                continue
            a,b=arms[candidate],arms[control]
            delta=None
            differences=None
            if a["loss"] is not None and b["loss"] is not None:
                differences=[k for k in a["contract"] if a["contract"][k]!=b["contract"][k]]
                delta=a["loss"]-b["loss"]
            comparisons.append(dict(unit=uid,candidate=candidate,control=control,delta=delta,
                                    common_contract_mismatches=differences))
    return dict(units=units,comparisons=comparisons,input_evidence=e.sources)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode",choices=["record","check"])
    args=parser.parse_args()
    results=run()
    path=HERE/"online-contracts.json"
    if args.mode=="record":
        with path.open("x") as f:
            json.dump(results,f,sort_keys=True,indent=2,allow_nan=False)
            f.write("\n")
    else:
        require(json.loads(path.read_bytes())==results,"online contracts changed")
    print("Observed pairs with different common fields:",[r for r in results["comparisons"] if r["common_contract_mismatches"]])
