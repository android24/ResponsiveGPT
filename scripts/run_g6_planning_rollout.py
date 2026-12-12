"""Offline one-physical-step planning intervention, with an identical continuation policy."""
import argparse
from collections import Counter
from dataclasses import replace
import gzip
import json
from pathlib import Path
import socket
import sys
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import run_g6_planning_probe_batch as batch
from responsivegpt.application.effective_snapshot import EffectiveSnapshot
from responsivegpt.application.execution_service import ExecutionService
from responsivegpt.application.control_proposal import control_context
from responsivegpt.evaluation.preference_fixed_windows import paired_interval
from responsivegpt.evaluation.staged_preference import score_frozen_phase
from responsivegpt.simulation.longitudinal_env import LongitudinalEnv

probe = batch.probe
LIVE_MANIFEST = probe.ROOT / "docs/verification/20261129_g6_planning_probe_live_v1/manifest.json"
LIVE_SHA = "a971b00f3ea2bcc4e24585060aa0e4422f437c9c8c00431a357d12bbe92d2f22"
COHORT = Path("docs/verification/20261125_g6_decision_v1/analysis.json")
COHORT_SHA = "eaae8178f451c1d2a8117b7b7be7f23756f734e321cfac4d2b2c8428baf617cf"
EPS = 1e-12


def checked(root, relative, expected, hashes):
    path = (root / relative).resolve(strict=True)
    probe.check(root in path.parents and probe.digest(path) == expected, f"source drift: {relative}")
    hashes[str(relative)] = expected
    return path


def branch(env, snapshot, fork, end, draw):
    """No hidden targets or historical suffix are available to the controller."""
    probe.check(env.observation()["source_frame"] == fork and env.user_id == snapshot.user_id and
                env.context_group_id == snapshot.context_group_id and snapshot.source_time_s == fork/5 and
                not any(r.startswith("temporary:") for r in snapshot.composition_reasons), "unsupported fork")
    service = ExecutionService()
    for frame in range(fork, end):
        if env.state.terminal:
            break
        obs = env.observation()
        snap = replace(snapshot, source_time_s=frame/5)
        did = f"{env.episode_id}:frame:{frame}"
        first = frame == fork
        proposal = dict(control_context(snap, did), longitudinal_bias_mps2=draw["bias"]) if first else None
        check = service.check(obs, snap, episode_id=env.episode_id, decision_id=did,
                              is_decision_tick=first, raw_proposal=proposal)
        probe.check(obs["source_frame"] == frame and check["bias_mps2"] == (draw["bias"] if first else 0.),
                    "policy or clock drift")
        if first:
            probe.check(check["decision_result"]["final_accel_mps2"] == draw["accel"], "live first command differs")
        row = service.execute(env, check)
        yield dict(source_frame=frame, episode_id=env.episode_id, execution=row)


def safety(rows):
    counts = dict(frames=0, collision_frames=0, hard_violation_frames=0, infeasible_frames=0,
                  intervention_frames=0, unknown_risk_frames=0)
    for r in rows:
        x = r["execution"]
        counts["frames"] += 1
        counts["collision_frames"] += x["outcome"]["collision"]
        counts["hard_violation_frames"] += x["decision_result"]["compliance"] == "violation"
        counts["infeasible_frames"] += x["risk"]["feasibility"] == "known_infeasible"
        counts["intervention_frames"] += "common_constraint_projection" in x["controller"]["intervention_reasons"]
        counts["unknown_risk_frames"] += x["risk"]["validity"] != "valid"
    return counts


def contrast(a, b):
    left, right = a["score"], b["score"]
    point = left["value"]-right["value"] if None not in (left["value"],right["value"]) else None
    return dict(loss_delta=point, identification_interval=paired_interval(left,right),
                direction=("unidentified" if point is None else "tie" if abs(point)<=EPS else
                           "lower_loss" if point<0 else "higher_loss"),
                safety_delta={k:v-b["safety"][k] for k,v in a["safety"].items()})


def avg(vals):
    return sum(vals)/len(vals)


def aggregate(cases):
    by_unit = {}
    for c in cases:
        by_unit.setdefault(c["unit"], []).append(c)
    result = {}
    for contrast_name in ("on_minus_off","repeat_minus_original"):
        units = []
        for unit, rows in by_unit.items():
            ds = [c[contrast_name] for c in rows]
            bounds = [x["identification_interval"] for x in ds]
            probe.check(all(v is not None for v in bounds), "invalid, unbounded evaluator output")
            units.append(dict(unit=unit, states=len(ds), point=(avg([x["loss_delta"] for x in ds])
                if all(x["loss_delta"] is not None for x in ds) else None),
                interval=[avg([v[i] for v in bounds]) for i in (0,1)]))
        phases = sorted({c["phase"] for c in cases})
        result[contrast_name] = dict(units=units,
            state_directions=dict(Counter(c[contrast_name]["direction"] for c in cases)),
            phase_directions={p:dict(Counter(c[contrast_name]["direction"] for c in cases if c["phase"]==p)) for p in phases},
            unit_weighted_interval=[avg([u["interval"][i] for u in units])
            for i in (0,1)], unit_weighted_point=avg([u["point"] for u in units]) if
            all(u["point"] is not None for u in units) else None)
    return result


def run(archive, write_frame):
    archive = archive.resolve(strict=True)
    local_inputs, inputs = {}, {}
    m = json.loads(checked(probe.ROOT,LIVE_MANIFEST.relative_to(probe.ROOT),LIVE_SHA,local_inputs).read_bytes())
    for name, want in (m["raw"] | m["implementation"]).items():
        checked(probe.ROOT,Path(name),want,local_inputs)
    wal = batch.LIVE / "batch/requests.sqlite-wal"
    probe.check(not wal.exists() or wal.stat().st_size == 0, "unsealed live WAL")
    plan, states = batch.contract(archive, batch.LIVE, "live")
    report = batch.inspect(plan, states, batch.LIVE)
    probe.check(report == json.loads((batch.LIVE/"batch/summary.json").read_bytes()) and
                report["status"] == "complete" and report["parsed"] == 39, "not the complete live probe")
    panel = json.loads(batch.PANEL.read_bytes())
    draws = {(d["key"], d["arm"]):d for d in report["draws"]}
    cohort = json.loads(checked(archive,COHORT,COHORT_SHA,inputs).read_bytes())
    manifests = {}
    for s in cohort["source_archives"]:
        p = Path(s["manifest"]["path"])
        manifests[s["version"]] = (p.parent, json.loads(checked(archive,p,s["manifest"]["sha256"],inputs).read_bytes())["files"])
    cases = []
    for unit in (u for u in cohort["outcomes"] if u["arm"] == "full"):
        root, files = manifests[unit["source_batch"]]
        def member(name):
            rel = Path("raw/runs") / unit["slot_id"] / name
            return checked(archive,root/rel,files[str(rel)],inputs)
        cfg = json.loads(member("config.json").read_bytes())
        study = json.loads(member("study.json").read_bytes())
        targets = json.loads(member("evaluation/targets.json").read_bytes())["targets"]
        user, = cfg["users"]
        probe.check(set(targets) == {user}, "hidden evaluator owner differs")
        with gzip.open(member("trajectory.jsonl.gz"), "rt") as stream:
            trajectory = list(map(json.loads, stream))
        probe.check([r["source_frame"] for r in trajectory] == list(range(unit["frames"])), "archive coverage")
        for case in (c for c in panel["cases"] if c["slot"] == unit["slot_id"]):
            key, fork = case["key"], case["frame"]
            ep = 0 if case["phase"] == "adaptation" else 2
            offset, ep_id = 300*ep, f"episode:{ep}"
            initial = cfg["initial"] if ep == 0 else study["evaluation_initial"]
            args = dict(user_id=user, episode_id=ep_id, program=cfg["programs"][ep], initial=initial, source_offset=offset)
            factual = trajectory[offset:offset+300]
            baseline = LongitudinalEnv(**args)
            fork_state = None
            for r in factual:
                x = r["execution"]
                probe.check(r["episode_id"] == ep_id and baseline.observation() == x["observation"], "factual state drift")
                if r["source_frame"] == fork:
                    fork_state = baseline.state.to_dict()
                probe.check(baseline.step(x["decision_result"]["final_accel_mps2"]) == x["outcome"], "factual physics differs")
            score_args = dict(targets=targets, initial_gap_m=initial["gap_m"], source_start=offset,
                              source_end=offset+300, episode_id=ep_id)
            if ep == 2:
                saved = json.loads(member("g6-development-result.json").read_bytes())["frozen_evaluation"]
                probe.check(score_frozen_phase(user, factual, **score_args) == saved, "factual frozen score differs")
            first = factual[fork-offset]["execution"]
            snap = EffectiveSnapshot.from_dict(first["effective_snapshot"])
            probe.check(fork_state == first["outcome"]["before"] and snap.effective_hash == case["snapshot"]
                        and states[key][2] == first["observation"] and states[key][3] == snap.values,
                        "live and historical forks differ")
            arms = {}
            for arm in ("on","off","repeat"):
                draw = draws[key,arm]
                env = LongitudinalEnv(**args,state=fork_state)
                suffix = list(branch(env,snap,fork,offset+len(factual),draw))
                trace = factual[:fork-offset] + suffix
                score = score_frozen_phase(user,trace,**score_args)
                probe.check(not score["integrity_errors"] and score["status"] != "invalid", "invalid scored branch")
                physical = []
                for r in suffix:
                    x = r["execution"]
                    o = x["outcome"]
                    row = dict(frame=r["source_frame"], observation=x["observation"], after=o["after"],
                               state_hash=o["state_hash"], bias=x["bias_mps2"], accel=o["executed_accel_mps2"],
                               actual_accel=o["actual_accel_mps2"], jerk=o["actual_jerk_mps3"], collision=o["collision"],
                               terminal=o["terminal"], feasibility=x["risk"]["feasibility"], validity=x["risk"]["validity"],
                               interventions=x["controller"]["intervention_reasons"], compliance=x["decision_result"]["compliance"])
                    write_frame(dict(key=key,arm=arm,**row))
                    physical.append(o["state_hash"])
                arms[arm] = dict(attempt_id=draw["attempt_id"],first_bias=draw["bias"],first_command=draw["accel"],
                    physical_state_path=probe.content_hash(physical),terminal=env.state.terminal,
                    safety=safety(suffix),score=score)
            for a,b in (("on","off"),("repeat",case["repeat_of"])):
                if arms[a]["first_command"] == arms[b]["first_command"]:
                    probe.check(arms[a]["physical_state_path"] == arms[b]["physical_state_path"]
                                and arms[a]["score"] == arms[b]["score"], "identical action did not reproduce")
            cases.append(dict(key=key,unit=case["unit"],phase=case["phase"],source_status=case["source_status"],
                source_episode_frames=len(factual),fork=fork,fork_state_sha256=probe.content_hash(fork_state),
                snapshot=case["snapshot"],repeat_of=case["repeat_of"],arms=arms,
                on_minus_off=contrast(arms["on"],arms["off"]),
                repeat_minus_original=contrast(arms["repeat"],arms[case["repeat_of"]])))
    probe.check(len(cases)==len(states)==13 and {c["key"] for c in cases}==set(states), "missing fork")
    return dict(scope="one physical step in controlled longitudinal simulation; development only",
                external_requests=0, cases=cases, aggregation=aggregate(cases),
                unavailable=panel["unavailable"], archive_inputs=inputs, local_inputs=local_inputs)


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--archive", type=Path, required=True)
    p.add_argument("--output", type=Path, required=True, help="new directory outside read-only archives")
    a = p.parse_args(argv)
    out = a.output.resolve()
    for protected in (a.archive.resolve(),batch.LIVE,probe.ROOT/"docs/verification"):
        if out == protected or protected in out.parents:
            p.error("refusing to write inside archive or sealed evidence")
    out.mkdir(mode=0o700, parents=True, exist_ok=False)
    with patch.object(socket,"socket",side_effect=AssertionError("offline only")) as guard:
        with (out/"frames.jsonl.gz").open("xb") as f, gzip.GzipFile(filename="", mode="wb",fileobj=f,mtime=0) as gz:
            results = run(a.archive, lambda row:gz.write((json.dumps(row,sort_keys=True,allow_nan=False)+"\n").encode()))
        guard.assert_not_called()
    results["frames_sha256"] = probe.digest(out/"frames.jsonl.gz")
    probe.save_new(out/"analysis.json",results)
    print(f"{len(results['cases'])} states; 3 branches each; 0 model calls")


if __name__ == "__main__":
    main()
