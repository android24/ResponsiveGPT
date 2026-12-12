"""Post-hoc, read-only control decomposition. Never instantiate a runner or environment."""
import argparse
import csv
import io
import json
import math
from pathlib import Path
from statistics import fmean

from scripts import run_g6_question_coordinate as launch
from responsivegpt.application.longitudinal_risk import DT, controller
from responsivegpt.domain.preference_state import content_hash
from responsivegpt.evaluation.g6_sc1_batch import body, rows
from responsivegpt.evaluation.preference_fixed_windows import WINDOWS
from responsivegpt.simulation.longitudinal_env import bounded_travel, lead_acceleration

HERE = Path(__file__).resolve().parent
PARENT = HERE.parent/"20261205_g6_question_coordinate_registered_v1"
PIN = "22e8cf4f683d48f9f68162b6edb91fe2aaa8eda4290d515dc4feec76b0f3883a"
SPEED = "progress_speed_mps"
TOL = 1e-9  # Numeric replay tolerance, not a scientific margin.
require, read, sha = launch.require, launch.read, launch.sha


def close(a, b, msg):
    require(math.isclose(a,b,rel_tol=0,abs_tol=TOL), msg)


def window(t):
    for lo,hi in WINDOWS:
        if lo <= t < hi:
            return f"{lo:g}-{hi:g}"
    return "context"


def frame_row(f, ex, state, other_speed, program):
    ob, out, snap = ex["observation"],ex["outcome"],ex["effective_snapshot"]
    a,b = out["before"],out["after"]
    user = state["user_id"]
    require(out["episode_id"]=="episode:2" and out["user_id"]==ob["user_id"]==snap["user_id"]==user and
            ob==out["observation"] and ob["source_frame"]==f and ob["source_time_s"]==f/5 and
            a["local_frame"]==f-600 and b["local_frame"]==f-599 and
            out["episode_time_s"]==(f-599)/5 and out["outcome_time_s"]==(f+1)/5, "owner/clock")
    base=ex["sc1"]["base_snapshot"]
    require(ex["sc1"]["offset"]==0 and all(s["values"]==state["values"] and
            s["profile_hash"]==state["content_hash"] and s["profile_version"]==state["version"]
            for s in (snap,base)), "frozen control did not read sealed values")
    v,lead,prev = (a[k] for k in ("ego_speed_mps","lead_speed_mps","previous_accel_mps2"))
    gap=a["lead_x_m"]-a["ego_x_m"]
    for k,x in (("ego_speed_mps",v),("lead_speed_mps",lead),("gap_m",gap),("previous_accel_mps2",prev)):
        close(ob[k],x,"pre-state input "+k)
    vals=state["values"]; bias=ex["bias_mps2"]
    ctrl=ex["controller"]
    require(ctrl==controller(ob,vals,bias=bias) and ctrl["risk"]==ex["risk"],"native replay mismatch")
    close(bias,ex["bias_origin"]["proposal"]["longitudinal_bias_mps2"],"model bias")
    speed=.4*(vals[SPEED]-v)
    margin=.2*min(0,gap-2-v*vals["following_margin_s"])
    raw=speed+margin; proposed=raw+bias
    clipped=max(-3.,min(2.,proposed))
    j=vals["comfort_jerk_mps3"]*DT
    candidate=max(prev-j,min(prev+j,clipped))
    risk=ctrl["risk"]
    require(risk["validity"]=="valid" and risk["feasibility"]=="known_feasible","inapplicable feasibility branch")
    lo,hi=risk["feasible_accel_interval"]; final=max(lo,min(hi,candidate))
    for x,key in ((raw,"a_policy_mps2"),(candidate,"candidate_accel_mps2"),(final,"final_accel_mps2")):
        close(x,ctrl[key],"control stage "+key)
    projected=abs(final-candidate)>1e-12
    require(projected==("common_constraint_projection" in ctrl["intervention_reasons"]),"projection flag")
    close(final,out["executed_accel_mps2"],"executed action")
    dx,v_next=bounded_travel(v,final)
    dl,vl_next=bounded_travel(lead,lead_acceleration(program,a["local_frame"]))
    actual=(v_next-v)/DT; jerk=(actual-prev)/DT
    for expected,logged in ((v_next,b["ego_speed_mps"]),(vl_next,b["lead_speed_mps"]),(a["ego_x_m"]+dx,b["ego_x_m"]),
            (a["lead_x_m"]+dl,b["lead_x_m"]),(actual,out["actual_accel_mps2"]),(round(actual,12),b["previous_accel_mps2"]),
            (jerk,out["actual_jerk_mps3"]),((vl_next-lead)/DT,out["lead_actual_accel_mps2"])):
        close(expected,logged,"executed kinematics")
    require(out["state_hash"]==content_hash(b),"post-state hash")
    # Same observation, previous acceleration and bias. Neither action is rolled forward.
    low,high=sorted((other_speed,vals[SPEED]))
    alt=[controller(ob,{**vals,SPEED:x},bias=bias) for x in (low,high)]
    close(alt[1]["a_policy_mps2"]-alt[0]["a_policy_mps2"],.4*(high-low),"single-step sensitivity")
    return dict(frame=f,t=out["episode_time_s"],window=window(out["episode_time_s"]),
            setting=vals[SPEED],time_headway_setting=vals["following_margin_s"],comfort_jerk_setting=vals["comfort_jerk_mps3"],
            ego_pre=v,ego_after=v_next,lead_pre=lead,lead_after=vl_next,gap_pre=gap,gap_after=b["lead_x_m"]-b["ego_x_m"],
            speed_term=speed,gap_term=margin,raw=raw,bias=bias,proposed=proposed,clipped=clipped,previous_accel=prev,
            candidate=candidate,feasible_low=lo,feasible_high=hi,final=final,actual=actual,actual_jerk=jerk,
            clip_active=int(abs(clipped-proposed)>1e-12),comfort_active=int(abs(candidate-clipped)>1e-12),
            projection=int(projected),speed_bound=int(abs(actual-final)>TOL),
            swap_candidate_hi_minus_lo=alt[1]["candidate_accel_mps2"]-alt[0]["candidate_accel_mps2"],
            swap_final_hi_minus_lo=alt[1]["final_accel_mps2"]-alt[0]["final_accel_mps2"])


def summarize(trace,label):
    w=[r for r in trace if r["window"]==label]
    means=("setting","ego_pre","ego_after","lead_after","gap_pre","speed_term","gap_term","raw","bias","clipped",
           "candidate","feasible_low","feasible_high","final","actual","swap_candidate_hi_minus_lo","swap_final_hi_minus_lo")
    return dict(window=label,n=len(w),**{k:fmean(r[k] for r in w) for k in means},
                **{k:sum(r[k] for r in w) for k in ("clip_active","comfort_active","projection","speed_bound")},
                rms_jerk=math.sqrt(fmean(r["actual_jerk"]**2 for r in w)),
                mean_time_headway_after=fmean(r["gap_after"]/r["ego_after"] for r in w),
                max_abs_raw=max(abs(r["raw"]) for r in w),max_abs_actual_minus_final=max(abs(r["actual"]-r["final"]) for r in w))


def csv_text(data):
    buf=io.StringIO()
    writer=csv.DictWriter(buf,fieldnames=list(data[0]),lineterminator="\n")
    writer.writeheader();writer.writerows(data)
    return buf.getvalue()


def build():
    require(sha(PARENT/"SHA256SUMS")==PIN,"parent seal changed")
    for line in (PARENT/"SHA256SUMS").read_text().splitlines():
        h,p=line.split(None,1)
        launch.plan.audit.check_member(launch.ROOT,p,h)
    parent=read(PARENT/"result.json")
    require(parent["status"]=="COMPLETED" and parent["joint"]["status"]=="PREDICTION_NOT_MET","wrong batch")
    m=launch.manifest()
    traces={}; summaries=[]; status={}
    for e in m["slots"]:
        slot=e["slot"]; root=launch.REGISTERED/slot
        saved=read(launch.REGISTERED/(slot+"-review.json")); info=parent["slots"][slot]
        for p in ("execution.sqlite","freeze-capsule.json","run_identity.json","study.json","config.json"):
            launch.plan.audit.check_member(root,p,saved["raw"][p])
        owner=read(root/"run_identity.json")
        state=read(root/"freeze-capsule.json")["state"]
        require(owner["run_id"]==info["run_id"] and state["values"]==info["versions"]["1"],"foreign freeze")
        for p in ("src/responsivegpt/application/longitudinal_risk.py","src/responsivegpt/simulation/longitudinal_env.py"):
            launch.plan.audit.check_member(launch.ROOT,p,owner["identity"]["source"][p])
        study=read(root/"study.json"); cfg=read(root/"config.json")
        other=parent["slots"]["s04" if info["cell"]=="c01" else "s01"]["versions"]["1"]
        require(all(other[k]==v for k,v in state["values"].items() if k!=SPEED),"swap differs on another coordinate")
        raw=rows(root/"execution.sqlite","SELECT * FROM phases WHERE phase='outcome' AND frame_id>=600 ORDER BY frame_id")
        require([r["frame_id"] for r in raw]==list(range(600,900)),"frame gap")
        trace=[]; previous=None
        for row in raw:
            data=body(row); ex=data["execution"]; o=ex["outcome"]
            require(data["episode_id"]=="episode:2" and (previous is None or previous==o["before"]),"episode discontinuity")
            if previous is None:
                require(all(ex["observation"][k]==v for k,v in study["evaluation_initial"].items()),"wrong initial state")
            previous=o["after"]
            trace.append(frame_row(row["frame_id"],ex,state,other[SPEED],cfg["programs"][2]))
        for (lo,hi),record in zip(WINDOWS,info["windows"],strict=True):
            s=summarize(trace,f"{lo:g}-{hi:g}")
            require(s["n"]==round((hi-lo)/DT)==record["score"]["valid_count"] and record["window_s"]==[lo,hi],
                    "window count or clock")
            for k,d in (("ego_after",SPEED),("mean_time_headway_after","following_margin_s"),("rms_jerk","comfort_jerk_mps3")):
                close(s[k],record["score"]["observed"][d],"original window observations")
            summaries.append(dict(slot=slot,cell=info["cell"],arm=info["question_arm"],**s))
        status[slot]=dict(run_id=info["run_id"],source_sha256=saved["raw"]["execution.sqlite"],frames=len(trace),
                          scored_frames=sum(r["window"]!="context" for r in trace),
                          full_episode_flags={k:sum(r[k] for r in trace) for k in
                                             ("clip_active","comfort_active","projection","speed_bound")})
        traces[slot]=trace
    require(traces["s01"]==traces["s02"] and traces["s03"]==traces["s04"],"same-target A/B traces differ")
    for a,b in zip(traces["s01"],traces["s04"],strict=True):
        require(all(a[k]==b[k] for k in ("frame","lead_pre","lead_after","bias","time_headway_setting","comfort_jerk_setting")),
                "different exogenous history or extra preference dimension")
    status=dict(scope="post-hoc descriptive replay; no rollout, inference or changes to registered outcomes",
                parent_sha256=PIN,slots=status,tolerance=TOL,windows=WINDOWS)
    return {"summary.csv":csv_text(summaries),
            "frames.csv":csv_text([dict(slot=s,**r) for s,trace in traces.items() for r in trace]),
            "audit.json":json.dumps(status,indent=2,sort_keys=True,allow_nan=False)+"\n"}


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode",choices=["record","check"])
    args=parser.parse_args()
    for name,data in build().items():
        path=HERE/name
        if args.mode=="check":
            require(path.read_bytes()==data.encode(),"report drift: "+name)
        else:
            with path.open("xb") as f:
                f.write(data.encode())
    print("Verified 4 x 300 frozen frames, 4 x (45 + 75) scored frames, both A/B pairs and registered window observations.")
