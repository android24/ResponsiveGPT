"""Offline same-user profile substitution in the archived G6 development freeze."""
import argparse
from collections import Counter
import gzip
import json
from pathlib import Path
import socket
import sys
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from run_g6_planning_rollout import checked, safety, EPS, probe
from responsivegpt.application.effective_snapshot import EffectiveSnapshot, materialize
from responsivegpt.application.execution_service import ExecutionService
from responsivegpt.domain.preference_state import PreferenceState, PARAMETERS
from responsivegpt.evaluation.preference_fixed_windows import paired_interval
from responsivegpt.evaluation.staged_preference import score_frozen_phase
from responsivegpt.simulation.longitudinal_env import LongitudinalEnv

TRACE = Path("docs/verification/20261129_g6_trace_review_v1")
TRACE_SHA = "79bb0af39d0398526b94b95ef21335079ff51b8824220cd26df527f98a653335"
ARMS = ("initial", "adapted", "uniform_step")


def profiles(user, versions):
    last = max(map(int, versions))
    first = PreferenceState.create(user, versions["0"])
    learned = PreferenceState.create(user, versions[str(last)], version=last)
    name = "progress_speed_mps"
    _, high, _, step = PARAMETERS[name]
    uniform = dict(first.values)
    uniform[name] = min(high, uniform[name] + step)
    return dict(initial=first, adapted=learned, uniform_step=PreferenceState.create(user, uniform))


def simulate(state, env_args):
    """Only the environment and the specified persistent profile reach execution."""
    env = LongitudinalEnv(**env_args)
    probe.check(state.user_id == env.user_id, "profile owner mismatch")
    service = ExecutionService()
    rows = []
    while env.state.terminal is None:
        obs = env.observation()
        snap = materialize(state, [], intent_version=0, source_time_s=obs["source_time_s"],
                           context_group_id=env.context_group_id)
        i = obs["source_frame"]
        control = service.check(obs, snap, episode_id=env.episode_id, decision_id=f"{env.episode_id}:frame:{i}",
                                is_decision_tick=False)
        probe.check(control["bias_mps2"] == 0 and control["bias_origin"] is None, "non-neutral control")
        rows.append(dict(source_frame=i, episode_id=env.episode_id, execution=service.execute(env, control)))
    return rows


def compare(a,b):
    left,right = a["score"],b["score"]
    value = None if None in (left["value"],right["value"]) else left["value"] - right["value"]
    return dict(delta=value, interval=paired_interval(left,right),
                direction="unidentified" if value is None else "tie" if abs(value)<=EPS else
                          "better" if value<0 else "worse",
                dimension_delta={k:(None if value is None else sum(x["raw_behavior"]["losses"][k]-
                    y["raw_behavior"]["losses"][k] for x,y in zip(left["windows"],right["windows"],strict=True))/2)
                    for k in PARAMETERS})


def summary(units, comparison):
    ds = [u["comparisons"][comparison] for u in units if u.get("comparisons")]
    points = [v["delta"] for v in ds if v["delta"] is not None]
    return dict(enrolled=len(units), paired=len(ds), observed=len(points),
                unavailable=len(units)-len(ds), directions=dict(Counter(v["direction"] for v in ds)),
                mean_complete_pair_delta=sum(points)/len(points) if points else None,
                paired_mean_interval=([sum(v["interval"][k] for v in ds)/len(ds) for k in (0,1)]
                                      if ds and all(v["interval"] is not None for v in ds) else None))


def calculate(archive, emit):
    hashes = {}
    local = {}
    tree = {str(p.relative_to(probe.ROOT)):probe.digest(p) for p in (probe.ROOT/"src/responsivegpt").rglob("*.py")}
    probe.check(probe.content_hash(tree)==probe.SOURCE_SHA, "frozen runtime differs")
    manifest = json.loads(checked(probe.ROOT,TRACE/"manifest.json",TRACE_SHA,local).read_bytes())
    prior = json.loads(checked(probe.ROOT,TRACE/"result.json",manifest["files"]["result.json"],local).read_bytes())
    units = []
    for item in prior["units"]:
        slot = item["slot"]
        def member(name):
            path, = (p for p in prior["source_sha256"] if p.endswith("/"+slot+"/"+name))
            return checked(archive,Path(path),prior["source_sha256"][path],hashes)
        cfg = json.loads(member("config.json").read_bytes())
        user, = cfg["users"]
        states = profiles(user,item["profiles"])
        with gzip.open(member("trajectory.jsonl.gz"), "rt") as f:
            source = list(map(json.loads,f))
        probe.check([r["source_frame"] for r in source]==list(range(item["frames"])), "missing source frames")
        start = EffectiveSnapshot.from_dict(source[0]["execution"]["effective_snapshot"])
        probe.check(start.user_id == user and start.profile_version == 0 and
                    start.profile_hash == states["initial"].content_hash and start.values==states["initial"].values,
                    "not this user's initial profile")
        unit = dict(slot=slot,user=user,status=item["status"],source_frames=len(source),feedback_count=item["feedback_count"])
        units.append(unit)
        if item["status"] != "COMPLETED":
            probe.check(len(source)<600 and item["frozen_replay"] is None, "unexpected incomplete source")
            unit["reason"] = "no_observed_frozen_episode"
            continue
        probe.check(len(source)==900, "incomplete frozen episode")
        args = dict(user_id=user,episode_id="episode:2",program=cfg["programs"][2],source_offset=600,
                    initial=json.loads(member("study.json").read_bytes())["evaluation_initial"])
        factual = LongitudinalEnv(**args)
        adapt_contexts = {r["execution"]["effective_snapshot"]["context_group_id"] for r in source[:600]}
        probe.check(factual.context_group_id not in adapt_contexts, "evaluation overlaps adaptation context")
        for r in source[600:]:
            x = r["execution"]
            snap = EffectiveSnapshot.from_dict(x["effective_snapshot"])
            expected = materialize(states["adapted"],[],intent_version=0,source_time_s=r["source_frame"]/5,
                                   context_group_id=factual.context_group_id)
            probe.check(r["episode_id"] == args["episode_id"] and snap.to_dict() == expected.to_dict() and
                        factual.step(x["decision_result"]["final_accel_mps2"]) == x["outcome"],
                        "frozen identity, profile or factual trajectory differs")
        traces = {arm:simulate(state,args) for arm,state in states.items()}
        targets = json.loads(member("evaluation/targets.json").read_bytes())["targets"]
        probe.check(set(targets)=={user}, "foreign evaluation target")
        criteria = dict(targets=targets,initial_gap_m=args["initial"]["gap_m"])
        archived_score = json.loads(member("g6-development-result.json").read_bytes())["frozen_evaluation"]
        probe.check(score_frozen_phase(user,source[600:],**criteria)==archived_score, "factual evaluator differs")
        arms = {}
        for arm,trace in traces.items():
            score = score_frozen_phase(user,trace,**criteria)
            probe.check(not score["integrity_errors"] and score["status"]!="invalid", "invalid simulated window")
            path = []
            for row in trace:
                x = row["execution"]
                o = x["outcome"]
                emit(dict(slot=slot,arm=arm,frame=row["source_frame"],observation=x["observation"],outcome=o,
                          bias=x["bias_mps2"],feasibility=x["risk"]["feasibility"],validity=x["risk"]["validity"],
                          compliance=x["decision_result"]["compliance"],interventions=x["controller"]["intervention_reasons"]))
                path.append(o["state_hash"])
            arms[arm] = dict(values=states[arm].values,score=score,safety=safety(trace),path_sha256=probe.content_hash(path))
        for a,b in (("adapted","initial"),("adapted","uniform_step"),("initial","uniform_step")):
            if states[a].values == states[b].values:
                probe.check(arms[a] == arms[b], "physically identical policies diverged")
        unit.update(arms=arms,adaptation_contexts=sorted(adapt_contexts),frozen_context=factual.context_group_id,
                    profile_version=states["adapted"].version,prior_realized_bias_delta=item["frozen_replay"]["loss_difference"],
                    comparisons={a+"_minus_"+b:compare(arms[a],arms[b]) for a,b in
                                 (("adapted","initial"),("adapted","uniform_step"),("uniform_step","initial"))})
    probe.check(len(units)==len({u["user"] for u in units})==7, "cohort mismatch")
    return dict(scope="historical G6 development freeze; zero additive bias",model_calls=0,units=units,
                summaries={k:summary(units,k) for k in ("adapted_minus_initial","adapted_minus_uniform_step",
                                                        "uniform_step_minus_initial")},
                source_tree=probe.SOURCE_SHA,archive_inputs=hashes,local_inputs=local)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive",type=Path,required=True)
    parser.add_argument("--output",type=Path,required=True)
    a = parser.parse_args(argv)
    archive,out = a.archive.resolve(strict=True),a.output.resolve()
    if any(p in (out,*out.parents) for p in (archive,probe.ROOT/"docs/verification")):
        parser.error("new local output required outside sealed archives")
    out.mkdir(mode=0o700,parents=True,exist_ok=False)
    with patch.object(socket,"socket",side_effect=AssertionError("offline only")) as guard:
        with (out/"frames.jsonl.gz").open("xb") as f,gzip.GzipFile(filename="",mode="wb",mtime=0,fileobj=f) as gz:
            result = calculate(archive,lambda r:gz.write((json.dumps(r,sort_keys=True,allow_nan=False)+"\n").encode()))
        guard.assert_not_called()
    result["frames_sha256"] = probe.digest(out/"frames.jsonl.gz")
    probe.save_new(out/"results.json",result)
    print(json.dumps(result["summaries"],indent=2))


if __name__=="__main__":
    main()
