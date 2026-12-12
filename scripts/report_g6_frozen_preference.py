"""Current G6 development report. Read completed/partial trajectories; never run an agent."""
import argparse
import gzip
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "src")]
from scripts.audit_g6_development_exposure import guard
from responsivegpt.application.longitudinal_risk import MODEL_VERSION, context_group_id
from responsivegpt.domain.preference_state import content_hash
from responsivegpt.evaluation.preference_fixed_windows import WINDOWS, paired_interval
from responsivegpt.evaluation.staged_preference import score_frozen_phase

VERSION = "g6_qualified_frozen_development_report_v2"
EIGHT = ROOT / "runs/g6_write_context_dev_v1"
SEALED = ROOT / "docs/verification/20261205_g6_write_context_registered_v1/result.json"
SEALED_SHA = "2396b785b667fdd6002bea31a477c2ab02fbcec16a64fafc0970351503f40de8"


def require(ok, message):
    if not ok:
        raise ValueError(message)


def report_phase(user, rows, targets, gap):
    frozen = []
    for r in rows:
        f = r["source_frame"]
        require(type(f) is int and 0 <= f < 900, "outside declared source clock")
        if f >= 600:
            frozen.append(r)
    phase = score_frozen_phase(user, frozen, targets=targets, initial_gap_m=gap)
    errors = list(phase["integrity_errors"])
    # The native scorer verifies both clocks. Bind their offsets to this particular phase too.
    if any(r["execution"]["outcome"]["before"]["local_frame"] != r["source_frame"] - 600 for r in frozen):
        errors.append("source and frozen local clock disagree")
    invalid = bool(errors) or phase["status"] == "invalid"
    windows = []
    for w in phase["windows"]:
        raw = w["raw_behavior"]
        coverage = None
        if not invalid:
            lo, hi = w["window_s"]
            coverage = 0
            for r in frozen:
                ex = r["execution"]
                out, risk = ex["outcome"], ex["risk"]
                # Count measurable frames, including constrained ones; attribution is a separate field.
                if lo <= out["episode_time_s"] < hi:
                    coverage += (out["after"]["ego_speed_mps"] > 1 and risk.get("validity") == "valid"
                                 and risk.get("source_frame") == r["source_frame"] and risk.get("user_id") == user
                                 and risk.get("model_version") == MODEL_VERSION)
        windows.append(dict(window_s=w["window_s"], status="invalid" if invalid else w["status"],
                            eligible_frames=coverage, declared_frames=w["total_count"],
                            preference_loss=None if invalid else w["value"],
                            identification_interval=None if invalid else w["identification_interval"],
                            constraint_limited_frames=None if invalid else w["constraint_limited_frame_count"],
                            reasons=w["reasons"], integrity_errors=w["integrity_errors"],
                            raw_behavior=None if invalid else {k:raw[k] for k in ("status","value","observed","losses") if k in raw}))
    raw_values = [w["raw_behavior"]["value"] for w in windows if w["raw_behavior"] is not None]
    raw_mean = (sum(raw_values)/len(WINDOWS) if phase["safety"]["observed_frames"] == 300
                and len(raw_values) == len(WINDOWS) and None not in raw_values else None)
    return dict(schema=VERSION, metric_version=phase["metric_version"], status="invalid" if invalid else phase["status"],
                preference_loss=None if invalid else phase["value"],
                identification_interval=None if invalid else phase["identification_interval"],
                raw_behavior_loss=raw_mean, windows=windows, integrity_errors=errors,
                safety={k:None if invalid and k != "declared_frames" else v for k,v in phase["safety"].items()})


def checked_bytes(path, expected):
    data = path.read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    require(expected is None or digest == expected, "changed input: " + str(path))
    return data, digest


def slot_report(folder, pins=None):
    folder = Path(folder).resolve()
    identity = {}
    def load(name):
        path = folder/name
        require(path.resolve() == path, "symlinked report input: " + name)
        raw, identity[name] = checked_bytes(path, None if pins is None else pins[name])
        return raw
    def read(name):
        return json.loads(load(name))
    cfg, study, owned = read("config.json"), read("study.json"), read("run_identity.json")
    goal, owner = read("evaluation/targets.json"), read("evaluation/scores.owner.json")
    user, = cfg["users"]
    require(owned["identity_hash"] == content_hash(owned["identity"]) and
            owned["identity"]["config"] == cfg and owned["identity"]["study"] == study, "study or config owner mismatch")
    require(set(goal["targets"]) == {user} and goal["source"] == "independent_controlled_simulation" and
            goal["program"] == cfg["feedback_program"] and owner["run_id"] == owned["run_id"] and
            goal["identity"] == owner["target_identity"] == content_hash(dict(targets=goal["targets"], program=goal["program"])),
            "independent target or run mismatch")
    initial = study["evaluation_initial"]
    require(len(cfg["programs"]) == 3, "expected three staged episodes")
    ctx = context_group_id(cfg["programs"][2], initial)
    require(study["protocol"] == "online_adaptation_then_frozen_evaluation" and
            study["phases"][1] == dict(name="frozen_evaluation", source_frames=[600,900], episode_ids=["episode:2"],
                                       learning=False,context_groups=[ctx]), "unsupported frozen phase")
    rows = map(json.loads, gzip.decompress(load("trajectory.jsonl.gz")).splitlines())
    return dict(report_phase(user, rows, goal["targets"], initial["gap_m"]), run_id=owned["run_id"],
                evaluation_context=ctx, target_identity=goal["identity"], input_sha256=identity)


def contrast(allow, block):
    for r in (allow, block):
        require(r["schema"] == VERSION and (r["status"] == "observed") == (r["preference_loss"] is not None),
                "expected a qualified v2 point or an explicitly unavailable point")
    require(allow["run_id"] != block["run_id"] and allow["target_identity"] == block["target_identity"] and
            allow["evaluation_context"] == block["evaluation_context"], "unmatched comparison")
    a,b = allow["preference_loss"], block["preference_loss"]
    return dict(allow=a, block=b, delta=None if a is None or b is None else a-b,
                identification_interval=paired_interval(allow, block))


def write_context_report():
    # Reuse signed-off slot membership and input hashes, never the old numeric scores.
    archive = json.loads(checked_bytes(SEALED, SEALED_SHA)[0])
    slots, cells = {}, {}
    for sid,entry in archive["slots"].items():
        receipt = json.loads(checked_bytes(EIGHT/(sid+"-review.json"), entry["review_sha256"])[0])
        report = slot_report(EIGHT/sid, receipt["raw"])
        require(report["run_id"] == entry["run_id"], "registered slot owner mismatch")
        slots[sid] = report
        cells.setdefault(entry["evaluator_cell"]+":"+entry["regime"], {})[entry["permission"]] = sid
    require(len(slots) == 8 and len(cells) == 4 and all(set(p)=={"allow","block"} for p in cells.values()),
            "incomplete registered comparison")
    pairs = {k:dict(allow_slot=p["allow"], block_slot=p["block"],
                    **contrast(slots[p["allow"]], slots[p["block"]])) for k,p in cells.items()}
    return dict(schema=VERSION, scope="sealed_write_context_development_only", slots=slots, cells=pairs)


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__)
    sub = cli.add_subparsers(dest="mode", required=True)
    sub.add_parser("slot", help="one development run").add_argument("folder", type=Path)
    sub.add_parser("write-context", help="the registered eight-slot development comparison")
    args = cli.parse_args(argv)
    result = slot_report(args.folder) if args.mode == "slot" else write_context_report()
    print(json.dumps(result, sort_keys=True, indent=2, allow_nan=False))


if __name__ == "__main__":
    sys.addaudithook(guard)
    main()
