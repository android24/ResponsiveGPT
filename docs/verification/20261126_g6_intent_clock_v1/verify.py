"""Recompute and challenge the sealed source-time fixtures without a model or evaluator."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path

from clock_replay import HERE, ROOT, PreferenceState, checked_intent, materialize, replay_window, require, schedules
from run_cases import CASES, validate_case


def read(path):
    return json.loads(path.read_bytes())


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def replay(data):
    return replay_window(data["capsule"], data["window"], data["feedback"], data["execution_owner"])


def malformed(data, path, replacement, expected_error):
    changed = deepcopy(data)
    node = changed
    for key in path[:-1]:
        node = node[key]
    node[path[-1]] = replacement
    try:
        replay(changed)
    except ValueError as err:
        require(str(err) == expected_error, f"unexpected error {err} at {path}")
        return str(err)
    raise AssertionError(f"accepted malformed input at {path}")


def check_boundary(data):
    # Only a composition calculation; use independently stated numeric expectations.
    cap = deepcopy(data["capsule"])
    base = cap["persistent"]
    key = "progress_speed_mps"
    active = [checked_intent(cap["user"], cap["seed"][0])]
    require(active[0]["delta"] == .5, "boundary fixture needs positive overlay")
    def set_base(value):
        state = PreferenceState.create(cap["user"], dict(base["values"], progress_speed_mps=value), base["version"])
        cap["persistent"] = state.to_dict()
        snapshots = []
        for frame in cap["frames"]:
            snap = materialize(state, active, intent_version=frame["intent_version"],
                               source_time_s=frame["source_time_s"], context_group_id=cap["context"])
            frame.update(profile_hash=state.content_hash, snapshot_hash=snap.effective_hash)
            snapshots.append(snap.to_dict())
        return snapshots
    set_base(29.9)
    normal, candidate, _ = schedules(cap, key, -1)
    require(all(row[key] == 30 for row in normal) and all(row[key] == 29.9 for row in candidate), "perturbation/clipping order")
    saturated = deepcopy(data)
    saturated["capsule"] = cap
    for row, snap in zip(saturated["window"], set_base(30.)):
        row["execution"]["effective_snapshot"] = snap
    status = replay(saturated)["status"]
    require(status == "hold_parameter_boundary", "saturated persistent perturbation")
    return dict(persistent=29.9, temporary=.5, baseline=30., signed_step=-.5, composed=29.9,
                perturbing_after_clipping_would_give=29.5, saturated_status=status)


def main():
    plan = ROOT/"docs/plans/20261126_g6_intent_clock_v1/README.md"
    r0 = HERE.parent/"20261125_g6_decision_v1"
    r3 = HERE.parent/"20261126_g6_feedback_window_r3_v1"
    require(sha(plan) == "3f4c3649ff9efa4e958c8193dcfc1ad3acf8a287ff4e9eea49f5085ca9fe9863", "plan version")
    require(sha(r0/"manifest.json") == "9f1a59a48a46081218c088630c876a8b396cc72598d9291fbf106a1501d5c400"
            and sha(r3/"manifest.json") == "fcb599d05a5ad684c3aacdb5b5af2b5746d73edfb2edb42764342d2409bcf89f", "prior version")
    require(sha(r0/"input-integrity.json") == read(r0/"manifest.json")["files"]["input-integrity.json"]
            and sha(r3/"replay.py") == read(r3/"manifest.json")["files"]["replay.py"], "source evidence changed")
    sources = read(r0/"input-integrity.json")["current_source_sha256"]
    require(all(sha(ROOT/path) == digest for path, digest in sources.items()), "pinned route source changed")

    inputs = {k: read(HERE/"durable"/f"{k}.json") for k in CASES}
    rows = []
    for name, data in inputs.items():
        report = replay(data)
        saved = data["report"]
        require(all(saved[k] == v for k, v in report.items()), "saved replay mismatch")
        validate_case(name, data["capsule"], report, saved["injections"])
        first = read(HERE/"cases"/f"{name}.json")["report"]
        require(all(first[k] == v for k, v in report.items()), "pre-journal diagnostic disagrees")
        rows.append(dict(case=name, exact=report["exact_frames"], factual=saved["factual_frames"], branch_hashes=report["branch_hashes"],
                         transitions=[r for i,r in enumerate(report["timeline"]) if i==0 or report["timeline"][i-1]["active"] != r["active"]]))
    resumed = read(HERE/"restart/replacement.json")
    rep = replay(resumed)
    uninterrupted = inputs["replacement"]["report"]
    require(all(uninterrupted[k] == v and resumed["report"][k] == v for k, v in rep.items()), "restart diverged")
    require(uninterrupted["fixture_attempts"] == resumed["report"]["fixture_attempts"], "extra fixture attempts after restart")
    validate_case("replacement",resumed["capsule"],rep,resumed["report"]["injections"])
    restart = resumed["report"]["restart"]
    require(restart["before_checked_hash"] == restart["after_checked_hash"] and not restart["outcome_present_at_stop"]
            and restart["frame"] == restart["resumed_from_frame"] == 70, "restart evidence")

    cap = "capsule"
    frames = [cap, "frames"]
    feedback = inputs["arrival"]["capsule"]["frames"][10]["changes"]
    mutations = [
        ("wrong_feedback_user","whole",["feedback","user_id"],"foreign","feedback/window binding"),
        ("wrong_run","whole",["execution_owner","run_id"],"foreign","execution owner"),
        ("cross_run_frame","whole",frames+[1,"run_id"],"foreign","frame owner"),
        ("foreign_context","whole",[cap,"context"],"foreign","source-frame snapshot mismatch"),
        ("missing_frame","whole",frames,inputs["whole"][cap]["frames"][:-1],"incomplete window"),
        ("invalid_clock","arrival",frames+[10,"source_time_s"],12.2,"frame identity/clock"),
        ("invalid_revocation","revocation",frames+[7,"changes",0,"intent","feedback_id"],"older","removal identity"),
        ("duplicate_sequence","arrival",frames+[10,"changes"],feedback*2,"audit order"),
        ("backdated_commit","arrival",frames+[1,"changes"],feedback,"audit order"),
        ("hidden_commit","arrival",frames+[10,"changes"],[],"intent version"),
        ("altered_receipt","arrival",frames+[10,"changes",0,"receipt","event_digest"],"altered","receipt digest"),
        ("persistent_update","whole",frames+[3,"profile_version"],1,"persistent state changed"),
        ("prewindow_feedback","whole",["feedback","observed_at_time_s"],14.8,"feedback/window binding"),
        ("altered_factual_effective_value","whole",["window",4,"execution","effective_snapshot","values","progress_speed_mps"],19.,"Effective snapshot hash mismatch"),
        ("altered_controller","whole",["window",4,"execution","controller","final_accel_mps2"],-9.,"baseline replay mismatch"),
    ]
    rejections = {label:malformed(inputs[name],path,value,error) for label,name,path,value,error in mutations}
    neutral = deepcopy(inputs["whole"])
    neutral["feedback"]["direction"] = 0
    require(replay(neutral)["status"] == "hold_zero_direction", "zero direction")
    summary = dict(contract="window_intent_clock_v1", plan_sha256=sha(plan), pinned_production_sources=len(sources),
                   factual_frames=sum(r["factual"] for r in rows), exact_baseline_frames=sum(r["exact"] for r in rows),
                   repeated_branch_frames=4*sum(r["exact"] for r in rows), fixtures=rows, invalid_input_rejections=rejections,
                   clipping_check=check_boundary(inputs["whole"]), zero_direction_status="hold_zero_direction",
                   restart=dict(**restart, same_four_branch_hashes=True, uninterrupted_fixture_attempts=uninterrupted["fixture_attempts"],
                                resumed_fixture_attempts=resumed["report"]["fixture_attempts"]), external_model_calls=0)
    print(json.dumps(summary, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
