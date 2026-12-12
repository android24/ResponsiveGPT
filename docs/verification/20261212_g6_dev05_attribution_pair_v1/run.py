"""Offline paired component diagnostic. No model client or research target store."""
import argparse
import csv
import hashlib
import json
from collections import Counter
from pathlib import Path
from statistics import mean
from tempfile import TemporaryDirectory

from responsivegpt.application import longitudinal_risk as risk
from responsivegpt.application import preference_committer as pc
from responsivegpt.application import preference_reasoning as slow
from responsivegpt.domain import feedback, preference_state as ps
from responsivegpt.infrastructure import state_store
from responsivegpt.simulation import feedback_evaluator as owner, longitudinal_env as sim

ROOT = Path(__file__).resolve().parent
PIN = "b6c1bf41baf962f49e5bd222d7cfc051a52a02d41b992041f9ff03bb6132e60f"
UID = "fixture-user"
H, V = "following_margin_s", "progress_speed_mps"
ARMS = ("current", "candidate")


def require(test, message):
    if not test:
        raise ValueError(message)


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def save(path, value):
    with path.open("x") as file:
        json.dump(value, file, indent=2, allow_nan=False)
        file.write("\n")


def rollout(v, gap, values, frames, offset, episode):
    initial = dict(ego_speed_mps=v, lead_speed_mps=v, previous_accel_mps2=0, gap_m=gap)
    env = sim.LongitudinalEnv(user_id=UID, episode_id=episode, initial=initial,
                              program="constant", source_offset=offset)
    rows = []
    for _ in range(frames):
        c = risk.controller(env.observation(), values)
        out = env.step(c["final_accel_mps2"])
        require(c["risk"]["validity"] == "valid" and c["risk"]["feasibility"] == "known_feasible"
                and not out["collision"] and out["after"]["ego_speed_mps"] > 1, "invalid physical row")
        rows.append(dict(outcome=out, risk=c["risk"]))
    if frames == 300:
        require(env.state.terminal == "time_limit_survival", "incomplete frozen trajectory")
    return env.context_group_id, rows


def make_tape(base, spec, evaluator):
    _, speed, gaps, queries = spec
    tape, raw = [], []
    for i, (gap, q) in enumerate(zip(gaps, queries, strict=True)):
        start, did = i*25, f"probe:{i}"
        context, rows = rollout(speed, gap, base, 15, start, did)
        closed = (start+15)/5
        score = evaluator.score(UID, rows, required_frames=15)
        require(score["status"] == "observed", "missing diagnostic feedback window")
        event = evaluator.feedback(user_id=UID, decision_id=did, source_snapshot={"values": base},
            window_score=score, observed_at_s=closed, query_index=q)
        require(event is not None and event["arrived_at_time_s"] == (start+16)/5, "feedback clock")
        tape.append(dict(context=context, obs=rows[0]["outcome"]["observation"], event=event))
        raw.append(dict(context=context, steps=[compact(r) for r in rows], native_score=score))
    require(tape[0]["context"] != tape[1]["context"], "duplicate context")
    return tape, raw


def contrasts(evidence):
    return [risk.local_contrasts(e["original_observation"], e["original_snapshot"]["values"],
                                 bias=e["controller_bias"]) for e in evidence]


def withhold(task, sensitivity):
    return (task["permitted_proposal"]["update_decision"] == "propose_persistent_update"
            and task["permitted_proposal"]["dimension"] in (V, H)
            and bool(sensitivity) and all(e["feedback"]["kind"] == "behavior_comparison"
                                          for e in task["evidence"])
            and all(all(c[d] is not None and c[d] >= .01 for d in (V, H)) for c in sensitivity))


def learn(path, base, tape, arm):
    store = state_store.StateStore(path, run_id="pair", create=True)
    writer = pc.PreferenceCommitter(store, rule="risk_conditioned")
    writer.initialize(UID, values=base)
    receipts = []
    pending = {}
    for i, item in enumerate(tape):
        ctx, obs, event = item["context"], item["obs"], item["event"]
        snap = writer.snapshot(UID, now_s=obs["source_time_s"], context_group_id=ctx)
        require(snap.values == base and snap.profile_version == 0, "early update invalidates shared tape")
        writer.record_decision(snap, decision_id=event["target_decision_id"],
                               window_end_time_s=event["observed_at_time_s"], longitudinal_observation=obs)
        writer.record_score(UID, event["target_decision_id"], scored_at_time_s=event["observed_at_time_s"])
        now = event["arrived_at_time_s"]
        got = writer.ingest(UID, event, now_s=now)
        row = dict(input=ps.content_hash(item), ingest=got)
        receipts.append(row)
        if got["status"] != "pending":
            require(got["status"] in ("no_change","held"), "unexpected rejected feedback")
            continue
        ids = pending.setdefault(event["dimension"], [])
        ids.append(event["feedback_id"])
        snap = writer.snapshot(UID, now_s=now, context_group_id=ctx)
        task = slow.build_task(writer, snap, task_id=f"proposal:{i}", feedback_ids=ids.copy())
        cs = contrasts(task["evidence"])
        proposal = task["permitted_proposal"].copy()
        gated = arm == "candidate" and withhold(task, cs)
        if gated:
            proposal.update(update_decision="uncertain", delta=0., expires_at_time_s=None)
        response = dict(schema_version=slow.VERSION, task_id=task["task_id"], input_sha256=ps.content_hash(task),
                        conclusions=task["required_conclusions"], proposal=proposal)
        result = slow.commit_output(writer, task, response, now_s=now)
        require(result["status"] in ("committed","held","no_change"), "unexpected native receipt")
        row.update(task_hash=response["input_sha256"], eligibility=task["required_conclusions"]["eligibility"],
                   contrasts=cs, permitted=task["permitted_proposal"], gated=gated, result=result)
    frozen = pc.PreferenceCommitter(state_store.StateStore(path, run_id="pair", read_only=True))
    state = frozen.snapshot(UID, now_s=10., context_group_id="frozen")
    changes = [k for k in base if state.values[k] != base[k]]
    require(len(changes) <= 1 and len(changes) == state.profile_version, "unexpected frozen mutation")
    commits = [r for r in receipts if r.get("result",{}).get("persistent_changed")]
    require(len(changes) == len(commits) and all(c == r["permitted"]["dimension"]
            for c,r in zip(changes,commits)), "committed dimension conflicts with typed proposal")
    return dict(tape_hash=ps.content_hash(tape), receipts=receipts, values=state.values,
                version=state.profile_version, changed=next(iter(changes),None))


def compact(r):
    o = r["outcome"]
    a = o["after"]
    return dict(t=o["episode_time_s"], gap=a["lead_x_m"]-a["ego_x_m"], v=a["ego_speed_mps"],
                jerk=o["actual_jerk_mps3"], accel=o["executed_accel_mps2"],
                valid=r["risk"]["validity"], feasible=r["risk"]["feasibility"], collision=o["collision"])


def assess(p, pairs):
    expected = {(i,t) for i in range(len(p["evaluator_only_one_coordinate_targets"])) for t in p["tapes"]}
    if {(r["target"],r["tape"]) for r in pairs} != expected or len(pairs) != len(expected) or any("error" in r for r in pairs):
        return dict(status="INCONCLUSIVE")
    def group(rows):
        counts = {a:dict(Counter(r[a]["attribution"] for r in rows)) for a in ARMS}
        cs = {k:mean(r["candidate"]["scores"][k]["value"]-r["current"]["scores"][k]["value"]
                     for r in rows) for k in p["frozen"]}
        return dict(n=len(rows),counts=counts, mean_delta=mean(cs.values()), by_context=cs,
                    added_withholds=sum(any(e.get("gated") for e in r["candidate"]["receipts"]) for r in rows),
                    missed_correct=sum(r["current"]["attribution"]=="correct" and
                                       r["candidate"]["attribution"]!="correct" for r in rows))
    def errors(g,a):
        return sum(g["counts"][a].get(k,0) for k in ("wrong_axis","wrong_direction"))
    gs = {name:group([r for r in pairs if r["tape"].startswith(prefix)])
          for name,prefix in (("following","behavior_follow"),("free","behavior_free"),("explicit","explicit"))}
    overall = group(pairs)
    clear = [r for r in pairs if r["tape"].startswith("explicit") and r["current"]["attribution"]=="correct"]
    checks = dict(fewer_follow_errors=errors(gs["following"],"candidate")<errors(gs["following"],"current"),
        explicit_retention={r["target"] for r in clear}=={i for i,_ in expected}
                           and all(r["candidate"]["attribution"]=="correct" for r in clear),
        free_no_added_errors=errors(gs["free"],"candidate")<=errors(gs["free"],"current"),
        improves_loss=overall["mean_delta"] < -1e-9,
        neither_context_worse=max(overall["by_context"].values())<=1e-9)
    return dict(status="FURTHER_FIXTURE_WORK_ONLY" if all(checks.values()) else "DO_NOT_ADOPT",
                criteria=checks, groups=gs, overall=overall)


def run(dest):
    require(sha(ROOT/"protocol.json")==PIN, "fixture protocol changed")
    p = json.loads((ROOT/"protocol.json").read_text())
    dest.mkdir(parents=True,exist_ok=False)
    base = p["base"]
    pairs, trajectories = [], {}
    with TemporaryDirectory() as tmp, (dest/"frozen-frames.csv").open("x",newline="") as f:
        writer = None
        for i,(axis, value) in enumerate(p["evaluator_only_one_coordinate_targets"]):
            target = {**base,axis:value}
            for name,spec in p["tapes"].items():
                pair = dict(target=i,tape=name)
                pairs.append(pair)
                try:
                    evaluator = owner.ControlledEvaluator({UID:target},program=spec[0])
                    tape, raw = make_tape(base,spec,evaluator)
                    pair.update(events=tape,feedback_windows=raw)
                    for arm in ARMS:
                        a = learn(Path(tmp)/f"{i}-{name}-{arm}.sqlite",base,tape,arm)
                        pair[arm] = a
                        d = a["changed"]
                        a["attribution"] = ("no_update" if not d else "wrong_axis" if d!=axis else
                            "correct" if (a["values"][d]-base[d])*(value-base[d])>0 else "wrong_direction")
                        a["scores"] = {}
                        for k,(lead,gap) in p["frozen"].items():
                            key = k+":"+ps.content_hash(a["values"])
                            if key not in trajectories:
                                _,rows = rollout(lead,gap,a["values"],300,50,"frozen:"+k)
                                for r in rows:
                                    row=dict(trace=key,**compact(r))
                                    if writer is None:
                                        writer=csv.DictWriter(f,list(row),lineterminator="\n")
                                        writer.writeheader()
                                    writer.writerow(row)
                                trajectories[key]=[r for r in rows if 42<=r["outcome"]["episode_time_s"]<57]
                            score=evaluator.score(UID,trajectories[key],required_frames=75)
                            require(score["status"]=="observed","censored frozen score")
                            a["scores"][k]=dict(trace=key,**score)
                    def inputs(arm):
                        return [(r["input"],r.get("task_hash")) for r in pair[arm]["receipts"]]
                    require(inputs("current")==inputs("candidate"),"unequal method-visible evidence")
                except (ValueError, RuntimeError, ArithmeticError, KeyError) as exc:
                    pair["error"]=f"{type(exc).__name__}: {exc}"
    save(dest/"pairs.json",pairs)
    summary = assess(p,pairs)
    sources = [Path(__file__),ROOT/"protocol.json"]+[Path(m.__file__) for m in
               (risk,pc,slow,feedback,ps,state_store,owner,sim)]
    save(dest/"summary.json",dict(**summary, inputs={q.name:sha(q) for q in sources},
         artifacts={k:sha(dest/k) for k in ("pairs.json","frozen-frames.csv")}))
    print(summary["status"],len(pairs),"pairs",len(trajectories),"distinct frozen trajectories")


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out",type=Path,required=True)
    run(parser.parse_args().out)
