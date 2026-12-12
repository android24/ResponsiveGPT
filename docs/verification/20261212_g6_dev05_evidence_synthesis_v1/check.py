"""Reconcile published G6 development evidence without entering an evaluator, learner or simulator."""
import argparse
from collections import Counter, defaultdict
import csv
import hashlib
import io
import json
from math import isclose
from pathlib import Path
from statistics import mean

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
PREFIX = "docs/verification/20261212_g6_dev05_"
BATCH = "runs/g6_dev05_fb4efeb1_01"
PINS = {
    "joint_results_v1/README.md":"52dd9f5c0bafb26d2dc529a3a24b245fc060d5ca15abc64de073bc5efecd68ed",
    "full_feedback_audit_v1/output/audit.json":"c1cc9e428cd81a341136d48a2d090eda65818b96a5a75c8e300de4fad0af0b4d",
    "speed_regime_pair_v1/output/result.json":"cfd7171b6ced31b2042db828a855e02aca77eae3e22b3473ce77c79226222789",
    "attribution_pair_v1/output/summary.json":"bf383be8cf2aa0e2cf4a0191a6078ffd8e774a797f6b5fb43c451ef71a6a438d",
    "schedule_pair_v1/output/summary.json":"cd8b7bb8dd8cacd829cf36e634346bc6b21c011f3f8bfb0e72a355d88894c9da",
    "single_query_v1/output/summary.json":"40cfe14be9104b2a2f6ff0959b0f1e4843175159007f2c577f6091460a49b965",
    "frozen_factorial_v1/output/summary.json":"033851b475adacdc82d7f168f9e978ba43110f1f94f7553079544b03f0501cbf",
}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def same(x,y):
    require(isclose(x,y,abs_tol=1e-9,rel_tol=0),"published estimates disagree")


def collect():
    manifest = {}

    def checked(path,pin):
        raw=(ROOT/path).read_bytes()
        digest=hashlib.sha256(raw).hexdigest()
        require(digest==pin,"changed input: "+path)
        manifest[path]=digest
        return raw

    results={}
    for rel,pin in PINS.items():
        raw=checked(PREFIX+rel,pin)
        if rel.endswith(".json"):
            s=json.loads(raw)
            results[rel.split("_v1/")[0]]=s
            for name,digest in s.get("outputs",s.get("artifacts",{})).items():
                checked(PREFIX+rel.rsplit("/",1)[0]+"/"+name,digest)
    policy=json.loads(checked("docs/plans/20261205_g6_dev04_policy_v1/criteria.json",
                       "f3956768919ffab9740ab1f256d07294af57b3edb348e9f545a494f8b10b20e8"))
    live=results["full_feedback_audit"]
    last=json.loads(checked(BATCH+"_posthoc_first_fixed_v1/batch-status.json",
        "14f7382b0815aad21ac238c34c17107e1f3876548ea242455032c4550a76b15e"))
    tail=json.loads(checked(BATCH+"_untouched_nine_v1/batch-status.json",live["batch_sha256"]))
    original=json.loads(checked(BATCH+"/batch-status.json",last["followup"]["source_terminal_sha256"]))
    require(original["status"]=="STOPPED" and tail["status"]==last["status"]=="COMPLETED" and
            last["followup"]["replaces_original"] is False and
            last["followup"]["completed_terminal_sha256"]==live["batch_sha256"],"wrong batch lineage")
    declared=original["runs"]
    completed=tail["runs"]+last["runs"]
    require(len(declared)==10 and [r["slot_id"] for r in completed]==[r["slot_id"] for r in declared[1:]+declared[:1]]
            and len(tail["runs"])==9 and len(last["runs"])==1 and
            all(r["status"]=="COMPLETED" and (r["source_frames"],r["frozen_checks"])==(900,300) for r in completed),
            "slot reconciliation")
    windows=list(csv.DictReader(io.StringIO(checked(PREFIX+"window_diagnostic_v1/output/window-breakdown.csv",
                                                    live["published_windows_sha256"]).decode())))
    require(len(windows)==12,"window roster")
    records=[]
    counts=Counter()
    for u in live["units"]:
        unit=u["unit"]
        require(sum(r["run_id"]==u["run"] and r["slot_id"]==u["slot"] for r in tail["runs"])==1,"Full identity")
        by_arm={}
        for arm in ("full","fixed_profile","transparent_update"):
            w=[r for r in windows if r["unit"]==unit and r["arm"]==arm]
            require([(r["window"],r["n"]) for r in w]==[("[3,12)","45"),("[42,57)","75")],"window clocks")
            by_arm[arm]=mean(float(r["loss"]) for r in w)
            if arm=="full":
                require(w==u["published_windows"],"incorrect Full windows")
        dispositions=Counter(t["classification"] for t in u["tasks"])
        require(dispositions==u["classified"],"disposition mismatch")
        counts.update(dispositions)
        records.append(dict(target=unit,full_run=u["run"],mean_loss=by_arm,
            full_minus_fixed=by_arm["full"]-by_arm["fixed_profile"],fixed_is_posthoc=unit=="01",
            full_minus_transparent=by_arm["full"]-by_arm["transparent_update"],accepted_from_frame=u["first_executed_frame"]["1"],
            unique_feedback=len(u["feedback"]),tasks=len(u["tasks"]),dispositions=dict(dispositions)))
    require([r["target"] for r in records]==["01","02"],"target roster")
    tokens=Counter()
    for r in completed:
        tokens[r["slot_id"].split("__")[1]]+=r["cost"]["cloud_known_tokens"]
    arms_by_target=defaultdict(set)
    for r in tail["runs"]:
        target,arm=r["slot_id"].split("__")
        arms_by_target[target].add(arm)
    available_pairs=sum(len(arms & set(policy["controls"])) for arms in arms_by_target.values() if "full" in arms)

    a,sch,q,f=(results[k] for k in ("attribution_pair","schedule_pair","single_query","frozen_factorial"))
    sp=results["speed_regime_pair"]
    stamps=[(r["unit"],r["start"]) for r in sch["pairs"]]
    require(set(stamps)=={(u,s) for u in range(4) for s in "AB"} and len(stamps)==8,"schedule roster")
    same(mean(r["delta"] for r in sch["pairs"]),sch["mean_delta"])
    require(sum(r["new_second"] for r in sch["pairs"])==sch["new_opportunities"],"opportunities")
    require(Counter((r["unit"],r["order"]) for r in q["conditions"])==
            Counter((u,o) for u in range(4) for o in ("ABAB","BABA")) and q["r4_method"]==sch["method"],"question roster")
    same(mean(r["mean_delta"] for r in q["conditions"]),q["overall"])
    for r in q["conditions"]:
        if r["unit"]==0:
            same(r["mean_delta"],f["overall"]["joint"])
    same(f["overall"]["speed_share"]+f["overall"]["headway_share"],f["overall"]["joint"])
    return dict(scope="G6 development synthesis only; no new targets or experiments",
        original_terminal=dict(Counter(r["status"] for r in declared)), planned_pairs_available_before_posthoc=available_pairs,
        posthoc_fixed_slots=len(last["runs"]), live_full=records, slow_dispositions=dict(counts),
        known_cloud_tokens_completed_slots=dict(tokens), locked_rules={"delta":policy["preference"]["delta"],
        "safety_margin":policy["safety"]["margin"],"endpoint_alpha":policy["family"]["endpoint_alpha"]},
        controller=dict(status=sp["status"],cases=len(sp["cases"]),frames=sum(r["frames"] for r in sp["cases"])),
        abstention=dict(n=a["overall"]["n"],decision=a["status"],loss_delta=a["overall"]["mean_delta"]),
        schedule=dict(pairs=len(stamps),new_second=sch["new_opportunities"],loss_delta=sch["mean_delta"]),
        question=dict(condition_pairs=len(q["conditions"]),loss_delta=q["overall"],by_environment=q["by_frozen"],
                      checks=q["checks"],matched_cells=sum(r["own_minus_swapped"] < -1e-9 for r in q["discrimination"]),
                      cells=len(q["discrimination"])),
        factorial={k:f["overall"][k] for k in ("joint","interaction","speed_share","headway_share")},
        inputs=manifest)


if __name__=="__main__":
    args=argparse.ArgumentParser(description=__doc__)
    args.add_argument("--out",type=Path,help="Create a new snapshot; otherwise verify the published one")
    out=args.parse_args().out
    data=collect()
    if out is None:
        require(json.loads((HERE/"evidence.json").read_bytes())==data,"synthesis snapshot mismatch")
    else:
        with out.open("x") as f:
            json.dump(data,f,ensure_ascii=False,indent=2,allow_nan=False)
            f.write("\n")
    print("PASS:",len(data["inputs"]),"input identities; 2 live development targets; no experiment executed")
