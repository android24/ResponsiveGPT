"""Reconcile existing G6 evidence only. No runner, scorer, simulator or provider imports."""
import argparse
from collections import Counter, defaultdict
import hashlib
import json
import math
from pathlib import Path
from statistics import mean
import subprocess

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
V = Path("docs/verification")
SC = V/"20261205_g6_sc1_registered_results_v2"
PLAN = Path("docs/plans/20261205_g6_sc1_dispatch_v2/manifest.json")
ARCHIVE = Path(json.loads((ROOT/PLAN).read_bytes())["archive_root"])
WINDOWS = [[3.,12.],[42.,57.]]


def require(ok, why):
    if not ok:
        raise ValueError(why)


def sha(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f,"sha256").hexdigest()


def read(path):
    return json.loads(path.read_bytes())


def key(values):
    return tuple(sorted((k,float(v)) for k,v in values.items()))


def near(a,b):
    require(math.isclose(a,b,rel_tol=0,abs_tol=1e-12),f"inconsistent scores: {a}, {b}")


def window_table(windows):
    require([w["window_s"] for w in windows]==WINDOWS,"changed frozen windows")
    rows=[]
    for w,n in zip(windows,(45,75),strict=True):
        score=w["score"] if "score" in w else w["raw_behavior"]
        require(score["status"]=="observed" and score["valid_count"]==score["total_count"]==n,"unobserved window")
        rows.append(dict(window_s=w["window_s"],loss=score["value"],jerk_rms_mps3=score["observed"]["comfort_jerk_mps3"]))
    return rows


class Evidence:
    def __init__(self):
        self.sources={}

    def path(self,name,want=None):
        p=ROOT/name
        if not p.exists() and not p.is_symlink():
            p=ARCHIVE/name
            require(want is not None,"unsealed archive fallback")
        require(p.resolve()==p and p.is_file(),f"missing or indirect file: {p}")
        digest=sha(p)
        require(want is None or digest==want,f"digest mismatch: {p}")
        self.sources[str(name)]=dict(sha256=digest,location="worktree" if p.is_relative_to(ROOT) else "archive")
        return p

    def member(self,folder,name,raw=False):
        parent=V/folder
        m=read(self.path(parent/"manifest.json"))
        return read(self.path(Path(name) if raw else parent/name,m["raw" if raw else "files"][name]))


def historical(e):
    data=e.member("20261125_g6_decision_v1","analysis.json")
    units=defaultdict(dict)
    for r in data["outcomes"]:
        require(r["arm"] not in units[r["unit_id"]],"duplicate historical owner")
        units[r["unit_id"]][r["arm"]]=r
    require(len(units)==7 and len(data["outcomes"])==35,"wrong cohort")
    contrasts={}
    for arm,c in data["comparisons"].items():
        pairs={}
        for u,arms in units.items():
            a,b=arms["full"],arms[arm]
            delta=a["frozen_loss"]-b["frozen_loss"] if a["observed"] and b["observed"] else None
            pairs[u]=dict(delta=delta,full=a["slot_id"],control=b["slot_id"],status=[a["batch_status"],b["batch_status"]])
        complete=[r["delta"] for r in pairs.values() if r["delta"] is not None]
        require(len(complete)==c["observed_pairs"],"wrong pair denominator")
        near(mean(complete),c["mean"])
        contrasts[arm]=dict(enrolled=len(pairs),complete=len(complete),mean_complete=mean(complete),
                            identification_not_ci=c["full_cohort_identification_interval"],units=pairs)
    return dict(statuses=data["cohort_statuses"],comparisons=contrasts)


def transfer(e):
    name="20261129_g6_profile_transfer_v1"
    d=e.member(name,"runs/g6_profile_transfer_v1/results.json",True)
    trajectory=e.path("runs/g6_profile_transfer_v1/frames.jsonl.gz",d["frames_sha256"])
    require(trajectory.is_file(),"missing original transfer trajectories")
    out=[]
    for unit in d["units"]:
        row={k:unit[k] for k in ("slot","status","source_frames","feedback_count")}
        if "arms" not in unit:
            row["reason"]=unit["reason"]
            out.append(row)
            continue
        require(unit["frozen_context"] not in unit["adaptation_contexts"],"context repeated across phases")
        arms={}
        for arm,r in unit["arms"].items():
            w=window_table(r["score"]["windows"])
            loss=mean(x["loss"] for x in w)
            near(loss,r["score"]["value"])
            arms[arm]=dict(loss=loss,windows=w,safety=r["safety"],profile=r["values"])
        row.update(arms=arms, adaptation_contexts=unit["adaptation_contexts"],frozen_context=unit["frozen_context"])
        for control in ("initial","uniform_step"):
            row["minus_"+control]=arms["adapted"]["loss"]-arms[control]["loss"]
            near(row["minus_"+control],unit["comparisons"]["adapted_minus_"+control]["delta"])
        out.append(row)
    means={k:mean(r[k] for r in out if k in r) for k in ("minus_initial","minus_uniform_step")}
    for k,v in means.items():
        near(v,d["summaries"]["adapted_"+k]["mean_complete_pair_delta"])
    return dict(units=out,mean_complete=means,enrolled=len(out),observed=sum("arms" in u for u in out))


def r4_cloud(e):
    n="20261201_g6_pair_0002_live_v1"
    term=e.member(n,"terminal-review.json")
    p="docs/plans/20261201_g6_presend_real_pair_0002/"
    plan=read(e.path(p+"development-plan.json",term["plan_sha256"]))
    e.path(p+plan["split"],plan["split_sha256"])
    targets=read(e.path(p+plan["targets"],plan["targets_sha256"]))
    left,right=plan["slots"]
    require(left["unit_id"]==right["unit_id"] and left["evaluation_initial"]==right["evaluation_initial"],"unmatched unit")
    configs=[r["public_execution"] for r in (left,right)]
    uid,=configs[0]["users"]
    require(uid in targets["targets_by_unit"][left["unit_id"]],"no independent target")
    differences=sorted(k for k in configs[0].keys()|configs[1].keys() if configs[0].get(k)!=configs[1].get(k))
    require(set(differences)=={"reasoning_mode","update_rule"},"changed full/fixed treatment")
    w=e.member("20261202_g6_pair_0002_window_audit_v1","analysis.json")
    rows=[]
    for item in w["windows"]:
        full,fixed=(item["arms"][a] for a in ("full","fixed_profile"))
        delta=full["value"]-fixed["value"]
        near(delta,-item["fixed_minus_full"])
        rows.append(dict(window=item["window_s"],full=full["value"],fixed=fixed["value"],full_minus_fixed=delta,
                         jerk_full_fixed=[r["observed"]["comfort_jerk_mps3"] for r in (full,fixed)],
                         mean_bias_full_fixed=[r["means"]["bias"] for r in (full,fixed)]))
    near(mean(r["full_minus_fixed"] for r in rows),-term["descriptive_loss_fixed_minus_full"])
    prev=e.member("20261129_g6_presend_real_pair_live_v1","terminal-review.json")
    return dict(unit=left["unit_id"],windows=rows,full_minus_fixed=-term["descriptive_loss_fixed_minus_full"],
                config_differences=differences,arms=[{k:a[k] for k in ("arm","frames","status","frozen_value","safety")}
                                                     for a in term["arms"]],prior_unpaired=[
                    dict(arm=a["arm"],frames=a["frames"],status=a["status"],frozen_value=a.get("frozen_value")) for a in prev["arms"]])


def current(e):
    sealed={name:digest for digest,name in (line.split(None,1) for line in e.path(SC/"SHA256SUMS").read_text().splitlines())}
    res=read(e.path(SC/"results.json",sealed[str(SC/"results.json")]))
    plan=read(e.path(PLAN,res["manifest_sha256"]))
    cells=defaultdict(list)
    for entry,r in zip(plan["slots"],res["slots"],strict=True):
        require(entry["slot"]==r["slot"],"wrong slot")
        path=Path(entry["workspace"])
        inv=read(e.path(path/"raw-sha256.json",r["raw_inventory_sha256"]))
        cap=read(e.path(path/"freeze-capsule.json",inv["freeze-capsule.json"]))
        goals=read(e.path(path/"evaluation/targets.json",inv["evaluation/targets.json"]))["targets"]
        cfg=read(e.path(path/"config.json",inv["config.json"]))
        state=cap["state"]
        require(cfg==entry["public_config"] and goals=={state["user_id"]:entry["evaluator_target"]} and
                cap["run_id"]==r["run_id"] and cap["writer_token_revoked"],"unbound freeze")
        w=window_table(r["frozen_windows"])
        cells[entry["slot"].rsplit("_",1)[0]].append(dict(arm=r["arm"],owner=r["run_id"],profile=state["values"],
              profile_hash=state["content_hash"],version=state["version"],writes=r["persistent_writes"],
              frozen_windows=w,frozen_loss=mean(x["loss"] for x in w),short_window_jerk=r["metrics"]["jerk_rms_mps3"],
              safety_full_horizon=r["safety"]))
    for arms in cells.values():
        require([r["arm"] for r in arms]==list("ABC") and len({r["profile_hash"] for r in arms})==1
                and all(r["frozen_windows"]==arms[0]["frozen_windows"] for r in arms),"within-cell equality changed")
    return plan,dict(cells=cells,verdicts=res["verdicts"])


def inventory(plan):
    wanted={key(r["evaluator_target"]) for r in plan["slots"]}
    counts=Counter()
    owners=defaultdict(set)
    matches=[]
    for label,root in (("worktree",ROOT),("archive",ARCHIVE)):
        names=subprocess.check_output(["rg","--files","--no-ignore","--hidden","runs","docs/verification","docs/plans",
                                       "-g","targets.json","-g","sc1-cache-v2.json"],cwd=root,text=True).splitlines()
        for name in sorted(names):
            path=root/name
            if path.name=="sc1-cache-v2.json":
                record=read(path)
                owners[record["run_id"]].add(label+":"+name)
                continue
            if path.parent.name!="evaluation":
                continue
            values=read(path)["targets"]
            counts[label]+=1
            if not any(key(v) in wanted for v in values.values()):
                continue
            matches.append(dict(path=label+":"+name,sha256=sha(path)))
    exact={"worktree:"+r["workspace"]+"/evaluation/targets.json" for r in plan["slots"]}
    unexpected=[r for r in matches if r["path"] not in exact]
    return dict(scanned_evaluator_stores=counts,matches=matches,additional_target_matches=unexpected,
                all_v2_owners={k:sorted(v) for k,v in sorted(owners.items())})


def run():
    e=Evidence()
    plan,sc=current(e)
    found=inventory(plan)
    require(len(found["matches"])-len(found["additional_target_matches"])==12,"missing registered evaluator files")
    hist=historical(e)
    frozen=transfer(e)
    pair=r4_cloud(e)
    staged=e.member("20261108_g6_staged_v3","raw-staged-review.json")
    stage_rows=[dict(unit=r["unit_id"],arm=r["arm"],loss=r["frozen_metric"]["value"],status=r["frozen_metric"]["status"],
                     safety=r["frozen_metric"]["safety"],learning_slots=r["learning_feedback"])
                for r in staged["rows"]]
    folder="20261126_g6_window_writer_shadow_v1"
    bridge=e.member(folder,"verified-five-arms.json")
    bridge_rows=[]
    for r in bridge["arms"]:
        s=e.member(folder,f"five-arms-verified/{r['arm']}/summary.json")
        require(s["run_id"]==r["run_id"],"wrong R4 engineering slot")
        w=window_table([v for v in s["declared_preference_windows"] if v["episode_id"]=="episode:2"])
        bridge_rows.append(dict(arm=r["arm"],windows=w,loss=mean(x["loss"] for x in w),writes=r["persistent_updates"]))
    cw=e.member("20261203_g6_confirm_write_v1","review.json")
    regression=e.member("20261203_g6_cw1_known_fault_v1","comparison.json")
    traces=e.member("20261129_g6_trace_review_v1","result.json")
    reviewer=e.member("20261129_g6_reviewer_pair_v1","result-v2.json")
    early=e.member("20261117_g6_formal_readiness_v1","design-assessment.json")["current_development"]
    return dict(scope="Read-only development audit; signs candidate minus comparator unless source field names say otherwise",
                historical_online=hist,profile_substitution=frozen,current_sc1=sc,inventory=found,r4_presend=pair,
                staged_offline=stage_rows,r4_offline_mechanical=bridge_rows,
                early_cloud_mixed_versions=early["paired_loss_diagnostics"],
                same_bias_replay=[dict(slot=u["slot"],status=u["status"],delta=(u.get("frozen_replay") or {}).get("loss_difference"))
                                  for u in traces["units"]],
                reviewer_replay_units=len(reviewer["units"]),
                cw1_vs_r4=dict(primary=cw["primary"],jobs={k:{f:v[f] for f in ("run_id","final","version","frozen_loss","p1_count","question_count","safety")}
                                                          for k,v in cw["jobs"].items()}),
                known_fault=dict(regression=regression["regression"],behavior=regression["behavior"],promote=regression["promote"]),
                input_evidence=e.sources)


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("mode",choices=["record","check"])
    args=p.parse_args()
    output=HERE/"audit.json"
    result=run()
    if args.mode=="record":
        with output.open("x") as f:
            json.dump(result,f,ensure_ascii=False,sort_keys=True,indent=2,allow_nan=False)
            f.write("\n")
    else:
        require(read(output)==result,"audit drift")
    print("Verified sealed scores; profile substitution:",result["profile_substitution"]["mean_complete"],
          "additional registered target matches:",len(result["inventory"]["additional_target_matches"]))
