"""Post-hoc accounting on the eight closed runs. No policy, simulator, or provider invocation."""
import argparse
import hashlib
import json
import math
from pathlib import Path
from statistics import mean

from responsivegpt.domain.preference_state import content_hash
from responsivegpt.evaluation.g6_sc1_batch import body, read, require, rows

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[2]
PARENT=HERE.parent/"20261205_g6_write_context_registered_v1"
PIN="01370c474f19e31b7c5bd5dccdb4df0d29324a03847a7881a7dd433d6256e08f"
SOURCE=("src/responsivegpt/application/longitudinal_risk.py","src/responsivegpt/simulation/feedback_evaluator.py",
        "src/responsivegpt/infrastructure/contract_transport.py","src/responsivegpt/application/preference_reasoning.py")
GATE="docs/verification/20261203_g6_confirm_write_v1/write_gate.py"
V,H,J="progress_speed_mps","following_margin_s","comfort_jerk_mps3"
TERMS=(V,H,J)


def pinned(path,digest):
    require(path.resolve()==path and path.is_file(),"missing or indirect evidence: "+str(path))
    with path.open("rb") as f:
        require(hashlib.file_digest(f,"sha256").hexdigest()==digest,"evidence drift: "+str(path))
    return path


def near(a,b):
    require(math.isclose(a,b,rel_tol=0,abs_tol=1e-10),"numeric evidence mismatch")


def frame(ex):
    obs,ctl,out=ex["observation"],ex["controller"],ex["outcome"]
    values=ex["effective_snapshot"]["values"]
    slack=obs["gap_m"]-2-obs["ego_speed_mps"]*values[H]
    av=.4*(values[V]-obs["ego_speed_mps"])
    ah=.2*min(0.,slack)
    near(av+ah,ctl["a_policy_mps2"])
    near(ctl["bias_mps2"],ex["bias_mps2"])
    after=out["after"]; gap=after["lead_x_m"]-after["ego_x_m"]; v=after["ego_speed_mps"]
    require(ex["risk"]["validity"]=="valid" and v>1,"unexpected unscorable frame in this closed batch")
    return dict(frame=obs["source_frame"],t=out["episode_time_s"],speed=v,gap=gap,headway=gap/v,
                lead=after["lead_speed_mps"],jerk=out["actual_jerk_mps3"],slack=slack,av=av,ah=ah,
                bias=ex["bias_mps2"],offset=ex["sc1"]["offset"],
                projected="common_constraint_projection" in ctl["intervention_reasons"],
                infeasible=ex["risk"]["feasibility"]=="known_infeasible")


def summarize(fs):
    return dict(n=len(fs),gap_term_negative=sum(f["ah"]<0 for f in fs),
                surplus_gap=sum(f["slack"]>0 for f in fs),
                opposing_terms=sum(f["av"]>0 and f["ah"]<0 for f in fs),
                nonzero_fast_bias=sum(f["bias"]!=0 for f in fs),sc1_nonzero=sum(f["offset"]!=0 for f in fs),
                projected=sum(f["projected"] for f in fs),infeasible=sum(f["infeasible"] for f in fs))


def window(fs,raw,target):
    lo,hi=raw["window_s"]
    chunk=[f for f in fs if lo<=f["t"]<hi]
    s=raw["score"]
    require(s["status"]=="observed" and len(chunk)==s["total_count"]==s["valid_count"]==round((hi-lo)*5),
            "incomplete native window")
    obs={V:mean(f["speed"] for f in chunk),H:mean(f["headway"] for f in chunk),
         J:math.sqrt(mean(f["jerk"]**2 for f in chunk))}
    loss={V:abs(obs[V]-target[V])/20,H:abs(obs[H]-target[H])/2.5,J:max(0.,obs[J]-target[J])/2.5}
    for k in TERMS:
        near(obs[k],s["observed"][k]); near(loss[k],s["losses"][k])
    near(mean(loss.values()),s["value"])
    return dict(window_s=[lo,hi],**summarize(chunk),observed=obs,loss=loss,
                lead_speed_range=[min(f["lead"] for f in chunk),max(f["lead"] for f in chunk)],
                mean_gap_m=mean(f["gap"] for f in chunk),mean_speed_term_mps2=mean(f["av"] for f in chunk),
                mean_gap_term_mps2=mean(f["ah"] for f in chunk))


def wire(path,proposal):
    count=matched=0
    for line in path.read_text().splitlines():
        event=json.loads(line)
        if event["kind"]!="chat":
            continue
        text=event["request"]["messages"][-1]["content"]
        try:
            obj=json.loads(text)
        except ValueError:
            continue
        task=obj.get("task") if isinstance(obj,dict) else None
        if not isinstance(task,dict) or task.get("schema_version")!="preference_reasoning_v1":
            continue
        answer=json.loads(event["response"]["choices"][0]["message"]["content"])
        require(answer["task_id"]==task["task_id"] and answer["input_sha256"]==obj["input_sha256"]==content_hash(task)
                and answer["proposal"]==task["permitted_proposal"] and answer["conclusions"]==task["required_conclusions"],
                "preference transport was not a bound contract echo")
        count+=1
        matched+=answer["proposal"]==proposal
    require(count and matched==1,"missing or ambiguous actual proposal")
    return dict(preference_responses=count,matching_first_proposal=matched)


def build():
    inventory=pinned(PARENT/"SHA256SUMS",PIN)
    for line in inventory.read_text().splitlines():
        digest,name=line.split(None,1)
        pinned(ROOT/name,digest)
    previous=read(PARENT/"result.json")
    require(previous["status"]=="COMPLETED" and len(previous["slots"])==8,"not the closed batch")
    manifest=read(pinned(ROOT/"docs/plans/20261205_g6_write_context_manifest_v1/frozen/manifest.json",previous["design"]))
    pinned(ROOT/GATE,manifest["cw1_sha256"])
    slots,arms,component_pairs={},{},{}
    for e in manifest["slots"]:
        s=e["slot"]; r=previous["slots"][s]
        root=ROOT/previous["raw_root"]
        detail=read(pinned(root/(s+"-review.json"),r["review_sha256"]))
        def native(name):
            return pinned(root/s/name,detail["raw"][name])
        owner=read(native("run_identity.json"))
        require(owner["run_id"]==r["run_id"]==detail["report"]["run_id"] and
                content_hash(owner["identity"])==owner["identity_hash"],"foreign run")
        for name in SOURCE:
            pinned(ROOT/name,owner["identity"]["source"][name])
        cfg=read(native("config.json")); uid,=cfg["users"]
        target=read(native("evaluation/targets.json"))["targets"][uid]
        cw=read(native("cw1.json")); prop=r["first_proposal"]
        require(cw["request"]["dimension"]==prop["dimension"]==V and cw["answer"]["id"] in prop["feedback_ids"]
                and cw["request"]["sign"]==cw["answer"]["sign"] and prop["delta"]*cw["answer"]["sign"]>0,
                "unbound or non-speed proposal")
        initial=cfg["initial_preferences"][uid]; frozen=r["frozen_state"]["values"]
        require(initial[H]==frozen[H]==target[H] and initial[J]==frozen[J]==target[J],"unexpected second coordinate")
        near(frozen[V]-initial[V],prop["delta"] if e["permission"]=="allow" else 0.)
        attested=wire(native("provider_calls.jsonl"),prop)
        db=native("execution.sqlite")
        outcomes=rows(db,"SELECT * FROM phases WHERE phase='outcome' AND frame_id>=600 ORDER BY frame_id")
        require([x["frame_id"] for x in outcomes]==list(range(600,900)),"frozen frame gap")
        fs=[]
        for x in outcomes:
            ex=body(x)["execution"]
            require(ex["outcome"]["episode_id"]=="episode:2" and ex["observation"]["source_frame"]==x["frame_id"]
                    and ex["effective_snapshot"]["values"]==frozen,"frozen context mismatch")
            fs.append(frame(ex))
        wins=[window(fs,w,target) for w in r["frozen_windows"]]
        require([w["window_s"] for w in wins]==[[3.,12.],[42.,57.]],"window drift")
        slots[s]=dict(run_id=r["run_id"],goal=e["evaluator_cell"],regime=e["regime"],permission=e["permission"],
                      target=target,initial=initial,frozen=frozen,proposal_delta=prop["delta"],
                      clarification_evidence=cw["request"]["evidence"],wire=attested,all_frozen=summarize(fs),windows=wins)
        key=e["evaluator_cell"]+":"+e["regime"]
        arms.setdefault(key,{})[e["permission"]]=s
    for key,by_perm in arms.items():
        a,b=[slots[by_perm[p]]["windows"] for p in ("allow","block")]
        ds=[{k:x["loss"][k]-y["loss"][k] for k in TERMS} for x,y in zip(a,b,strict=True)]
        signed={k:mean(w[k] for w in ds)/3 for k in TERMS}
        for computed,saved in zip(ds,previous["window_contrasts"][key],strict=True):
            for k in TERMS:
                near(computed[k],saved["component_deltas"][k])
        d=previous["cells"][key]["delta"]
        near(sum(signed.values()),d)
        component_pairs[key]=dict(slots=by_perm,window_loss_deltas=ds,contributions_to_D=signed,D=d)
    return dict(scope="post-hoc description, same frozen endpoint; no new run",parent_sha256=PIN,
                source_sha256={**{k:owner["identity"]["source"][k] for k in SOURCE},GATE:manifest["cw1_sha256"]},
                slots=slots,pairs=component_pairs,registered_joint=previous["summary"]["joint"])


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("mode",choices=("record","check"))
    args=cli.parse_args()
    result=build()
    path=HERE/"result.json"
    if args.mode=="record":
        with path.open("x") as f:
            json.dump(result,f,indent=2,sort_keys=True,allow_nan=False)
            f.write("\n")
    else:
        require(read(path)==result,"audit result changed")
    print(result["registered_joint"],len(result["slots"]),"slots;",len(result["pairs"]),"pairs; no dispatch")
