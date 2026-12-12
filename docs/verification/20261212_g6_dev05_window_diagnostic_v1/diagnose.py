"""Post-exit diagnostic. Use signed window losses; never open hidden targets."""
import argparse
import csv
import gzip
import hashlib
import json
import math
from pathlib import Path
from runpy import run_path
from statistics import mean

from responsivegpt.application.longitudinal_risk import controller
from responsivegpt.evaluation.preference_fixed_windows import WINDOWS
from responsivegpt.simulation.longitudinal_env import LongitudinalEnv

BASE = Path(__file__).resolve().parent
ARMS = ("full", "fixed_profile", "transparent_update")
LABELS = ("Full", "Fixed", "Transparent")
COLORS = ("#007b83", "#59606c", "#bb4b24")
H, J, V = "following_margin_s", "comfort_jerk_mps3", "progress_speed_mps"
EPS = 1e-9


def read(path):
    return json.loads(path.read_bytes())


def check(a, b):
    if not math.isclose(a, b, abs_tol=EPS, rel_tol=0):
        raise ValueError(f"Factual replay mismatch: {a} vs {b}")


def save_csv(path, rows):
    with path.open("x", newline="") as out:
        writer = csv.DictWriter(out, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def simulate(study, cfg, rows, values, *, factual=False):
    env = LongitudinalEnv(user_id=cfg["users"][0], episode_id="episode:2",
                          program=cfg["programs"][2], initial=study["evaluation_initial"], source_offset=600)
    result = []
    for r in rows:
        obs = env.observation()
        control = controller(obs, values, bias=r["bias"])
        out = env.step(control["final_accel_mps2"])
        s = out["after"]
        speed = s["ego_speed_mps"]
        if speed <= 1 or out["collision"]:
            raise ValueError("Unqualified replay headway or incomplete replay")
        h = (s["lead_x_m"]-s["ego_x_m"])/speed
        if factual:
            check(out["episode_time_s"], r["outcome_s"])
            check(control["candidate_accel_mps2"], r["candidate"])
            check(control["final_accel_mps2"], r["executed"])
            check(speed, r["speed"])
            check(h, r["headway"])
            check(s["lead_speed_mps"], r["lead"])
        result.append(dict(t=out["episode_time_s"], speed=speed, headway=h))
    return {label: {k:mean(x[k] for x in result if lo<=x["t"]<hi) for k in ("speed","headway")}
            for label,(lo,hi) in zip(("early","late"),WINDOWS,strict=True)}


def inspect(batch, slot, rid, unit, arm):
    root = batch/"runs"/slot
    signed = read(batch/"evaluator-private"/rid/"frozen.json")["body"]["score"]
    path = root/"trajectory.jsonl.gz"
    with gzip.open(path,"rt") as stream:
        trajectory = list(map(json.loads,stream))
    initial = trajectory[0]["execution"]["effective_snapshot"]["values"]
    values = trajectory[600]["execution"]["effective_snapshot"]["values"]
    rows = []
    for i, item in enumerate(trajectory[600:]):
        ex = item["execution"]
        obs, out = ex["observation"],ex["outcome"]
        assert ex["effective_snapshot"]["values"] == values
        assert item["source_frame"] == obs["source_frame"] == 600+i
        check(out["episode_time_s"],(i+1)/5)
        check(obs["source_time_s"],(i+600)/5)
        c = controller(obs,values,bias=ex["bias_mps2"])
        prior = controller(obs,initial,bias=ex["bias_mps2"])
        for k in ("a_policy_mps2","candidate_accel_mps2","final_accel_mps2"):
            check(c[k],ex["controller"][k])
        check(c["final_accel_mps2"],out["executed_accel_mps2"])
        after = out["after"]
        speed = after["ego_speed_mps"]
        assert speed>1
        rows.append(dict(unit=unit, arm=arm, source_frame=600+i, command_s=i/5,
                         outcome_s=(i+1)/5, lead=after["lead_speed_mps"], speed=speed,
                         gap=after["lead_x_m"]-after["ego_x_m"], headway=(after["lead_x_m"]-after["ego_x_m"])/speed,
                         desired_speed=values[V], desired_headway=values[H], jerk=out["actual_jerk_mps3"],
                         bias=ex["bias_mps2"], policy=c["a_policy_mps2"], candidate=c["candidate_accel_mps2"],
                         executed=c["final_accel_mps2"], projected="common_constraint_projection" in c["intervention_reasons"],
                         same_state_delta_policy=c["a_policy_mps2"]-prior["a_policy_mps2"],
                         same_state_delta_candidate=c["candidate_accel_mps2"]-prior["candidate_accel_mps2"],
                         same_state_delta_executed=c["final_accel_mps2"]-prior["final_accel_mps2"]))
    windows = []
    for (lo,hi), w in zip(WINDOWS,signed["windows"],strict=True):
        selected = [r for r in rows if lo<=r["outcome_s"]<hi]
        assert w["window_s"] == [lo,hi] and len(selected) == w["eligible_frames"] == (hi-lo)*5
        obs = {H:mean(r["headway"] for r in selected), V:mean(r["speed"] for r in selected),
               J:math.sqrt(mean(r["jerk"]**2 for r in selected))}
        for k,v in obs.items():
            check(v,w["raw_behavior"]["observed"][k])
        losses = w["raw_behavior"]["losses"]
        check(mean(losses.values()),w["preference_loss"])
        windows.append(dict(unit=unit,arm=arm,window=f"[{lo:g},{hi:g})",n=len(selected),**obs,
                            loss_headway=losses[H],loss_speed=losses[V],loss_comfort=losses[J],
                            loss=w["preference_loss"],mean_bias=mean(r["bias"] for r in selected),
                            projection_frames=sum(r["projected"] for r in selected)))
    cfg,study = read(root/"config.json"),read(root/"study.json")
    simulate(study,cfg,rows,values,factual=True)
    return rows, windows, values, initial, study, cfg, hashlib.sha256(path.read_bytes()).hexdigest()


def chart(path, data):
    import matplotlib
    matplotlib.use("Agg")
    from matplotlib import pyplot as plt
    from matplotlib.lines import Line2D
    from matplotlib.patches import Patch
    fig, axes = plt.subplots(5,2,figsize=(13,11),sharex=True,sharey="row")
    fig.subplots_adjust(top=.85,bottom=.08,left=.11,right=.98,wspace=.10,hspace=.16)
    for col,(unit,arms) in enumerate(data.items()):
        axcol = axes[:,col]
        for ax in axcol:
            for lo,hi in WINDOWS:
                ax.axvspan(lo,hi,color="#d2ebe5",alpha=.6,lw=0)
            ax.axvspan(15,23,color="#ece7df",alpha=.7,lw=0)
            ax.grid(axis="y",color="#dddddd",lw=.6)
            ax.spines[["top","right"]].set_visible(False)
            ax.set_xlim(0,60)
        axcol[0].set_title(f"Target {unit}",weight="bold",loc="left")
        for arm,color,style in zip(ARMS,COLORS,("-","--","-."),strict=True):
            rows = arms[arm]
            for i,k in enumerate(("speed","headway","candidate","executed")):
                clock = "outcome_s" if i<2 else "command_s"
                axcol[i].plot([r[clock] for r in rows],[r[k] for r in rows],color=color,ls=style,lw=1.6)
        full = arms["full"]
        axcol[0].plot([r["outcome_s"] for r in full],[r["lead"] for r in full],color="#202124",ls=":",lw=1.8)
        axcol[4].axhline(0,color="#444",lw=.7)
        axcol[4].plot([r["command_s"] for r in full],[r["same_state_delta_policy"] for r in full],ls=":",
                      color="#6972a0",lw=1.7)
        axcol[4].plot([r["command_s"] for r in full],[r["same_state_delta_executed"] for r in full],
                      color=COLORS[0],lw=1.6)
        axcol[-1].set_xlabel("Frozen episode time (s)")
        axcol[-1].set_xticks(range(0,61,5))
    for ax,label in zip(axes[:,0],("Speed (m/s)","Actual headway (s)","Candidate accel.\n(m/s²)",
                                    "Executed accel.\n(m/s²)","Full − initial profile\nsame-state Δa (m/s²)"),strict=True):
        ax.set_ylabel(label)
    handles = [Line2D([],[],color=c,ls=s,label=l) for c,s,l in zip(COLORS,("-","--","-."),LABELS,strict=True)]
    handles += [Line2D([],[],color="#202124",ls=":",label="Lead vehicle"),
                Patch(color="#d2ebe5",label="Scored windows"),Patch(color="#ece7df",label="Lead pulse")]
    fig.suptitle("Frozen-episode longitudinal response",fontsize=19,weight="bold",y=.988)
    fig.legend(handles=handles,loc="upper center",bbox_to_anchor=(.5,.955),ncol=6,frameon=False)
    for idx,(_,arms) in enumerate(data.items()):
        profile = "    ".join(f"{label}: {arms[a][0]['desired_speed']:g} / {arms[a][0]['desired_headway']:g}"
                              for a,label in zip(ARMS,LABELS,strict=True))
        fig.text(.315+.45*idx,.902,profile,ha="center",fontsize=10)
    fig.text(.5,.876,"Frozen profile labels above: desired speed (m/s) / desired headway (s)",ha="center",fontsize=9)
    fig.text(.11,.022,"Bottom: dotted = raw policy difference; solid = executed difference, holding observation and bias fixed. "
             "Target 01 Fixed is post hoc.",fontsize=9)
    fig.savefig(path,dpi=150)
    plt.close(fig)


def main(dest):
    joint = run_path(str(BASE.parent/"20261212_g6_dev05_joint_results_v1/analyze.py"))
    audited = joint["analyze"]()["complete_records"]
    data, windows, diagnostics = {}, [], {}
    for uid, arms in sorted(audited.items()):
        unit = uid[-2:]
        data[unit], profiles, hashes = {}, {}, {}
        for arm in ARMS:
            rec = arms[arm]
            batch = joint["one"] if rec["kind"]=="posthoc" else joint["nine"]
            rows,w,profiles[arm],p0,study,cfg,hashes[arm] = inspect(batch,uid+"__"+arm,rec["run_id"],unit,arm)
            if arm == "full":
                setup = study,cfg,p0
            data[unit][arm] = rows
            windows.extend(w)
        f = data[unit]["full"]
        assert all(r["lead"]==s["lead"] for a in ARMS[1:] for r,s in zip(f,data[unit][a],strict=True))
        study,cfg,p0 = setup
        pf,pt = profiles["full"],profiles["transparent_update"]
        alternatives = dict(full=pf, initial=p0, transparent=pt, transparent_speed_only={**pf,V:pt[V]},
                            transparent_headway_only={**pf,H:pt[H]})
        lock = {k:simulate(study,cfg,f,v) for k,v in alternatives.items()}
        ds = [r["same_state_delta_executed"] for r in f]
        diagnostics[unit] = dict(trajectory_sha256=hashes, profiles=profiles, full_bias_locked=lock,
            full_delta_command=dict(less=sum(d < -EPS for d in ds),greater=sum(d>EPS for d in ds),
                                    unchanged=sum(abs(d)<=EPS for d in ds),mean_mps2=mean(ds)),
            projected={a:sum(r["projected"] for r in rr) for a,rr in data[unit].items()},
            first_distinct_outcome_s={a:next((r["outcome_s"] for r,s in zip(f,data[unit][a],strict=True)
                                              if abs(r["headway"]-s["headway"])>EPS),None) for a in ARMS[1:]})
    dest.mkdir(parents=True,exist_ok=True)
    if any(dest.iterdir()):
        raise FileExistsError("Choose an empty output directory.")
    save_csv(dest/"timeline.csv",[r for arms in data.values() for rows in arms.values() for r in rows])
    save_csv(dest/"window-breakdown.csv",windows)
    (dest/"diagnostics.json").write_text(json.dumps(diagnostics,indent=2,allow_nan=False)+"\n")
    chart(dest/"timeline.png",data)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out",type=Path,required=True)
    main(parser.parse_args().out)
