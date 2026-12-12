"""Read-only G6 SC1 admission; never instantiate a study, score, or dispatch."""
import argparse
from collections import Counter
from dataclasses import fields
import hashlib
import inspect
import json
from pathlib import Path
import platform
import subprocess
import sys

from scripts.prepare_g6_holdout import environment_fingerprint, target_fingerprint
from responsivegpt.application.execution_config import execution_config
from responsivegpt.application.execution_runner import source_identity
from responsivegpt.application.g6_sc1 import RoadSample, road_direction
from responsivegpt.application.g6_sc1_runner import CW1_FILE, CW1_HASH, SC1Study
from responsivegpt.application.g6_window_candidate import method_contract
from responsivegpt.simulation.feedback_evaluator import ControlledEvaluator

ROOT = Path(__file__).resolve().parents[1]
PLAN = Path("docs/plans/20261203_g6_sc1_prereg_v1")
PREVIOUS = Path("docs/verification/20261204_g6_sc1_runner_v1")
OLD = Path("docs/verification/20261108_g6_staged_v3/exposure-index-complete.json")
LATEST = Path("docs/plans/20261201_g6_presend_real_pair_0002/exposure-index.json")
POOL = Path("docs/plans/20261108_g6_holdout_pool_v1")
BATCH = Path("runs/g6_sc1_direction_diagnostic_v1")
USER = "controlled-subject"
PINS = {
    PLAN/"SHA256SUMS": "573718426aef31fcab7f7d5f19acfc5449172f060585441ffc4b9097a05a77e1",
    PREVIOUS/"SHA256SUMS": "8a81f710147033434eb8551e778d3ea13fb60e8af38f8f31db1d28f3835c954e",
    POOL/"manifest.json": "174e21f207236f724325b9734c923b522bbbd08975c7800d31715913b1bb7cc2",
    OLD: "e24541f5c19c3043453773bdf4527576c9dc9f04a3a1052f15eaf92856602964",
    LATEST: "627fcf6550ac25460e68b6ef93b8d6f5cc41362a1f6fe997c3f90058fb969ed8",
}


def read(path):
    return json.loads(path.read_bytes())


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def identity(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def member(root, name):
    path = root / name
    require(not Path(name).is_absolute() and ".." not in Path(name).parts and
            path.resolve() == path and path.is_file(), f"Missing or indirect source: {path}")
    return path


def check_member(root, name, expected):
    require(sha(member(root, name)) == expected, f"Changed: {name}")


def public_input(public, ctx, caps):
    initial = dict(ego_speed_mps=ctx["ego_mps"], lead_speed_mps=ctx["lead_mps"],
                   gap_m=ctx["gap_m"], previous_accel_mps2=public["prev_accel_mps2"])
    profile = dict(following_margin_s=ctx["profile_headway_s"],
                   comfort_jerk_mps3=public["profile_comfort_jerk_mps3"],
                   progress_speed_mps=ctx["profile_speed_mps"])
    return execution_config(users=[USER], initial=initial, programs=public["program_order"],
                            initial_preferences={USER: profile}, fixture_bias=0.,
                            max_frames=caps["adapt_frames_per_run"] + caps["frozen_frames_per_run"],
                            run_limits=dict(max_attempts=caps["offline_transport_attempts_per_run"],
                                            max_tokens=caps["synthetic_token_cap_per_run"], stop_on_unresolved=True))


def overlap_fields(tf, cf, targets, contexts, hold_t, hold_c):
    return dict(historical_target=tf in targets, reserved_target=tf in hold_t,
                historical_contexts=sorted(set(cf) & contexts), reserved_contexts=sorted(set(cf) & hold_c))


def history(archive):
    for path, expected in PINS.items():
        check_member(ROOT, path, expected)
    for directory in (PLAN, PREVIOUS):
        for line in (ROOT/directory/"SHA256SUMS").read_text().splitlines():
            digest, name = line.split(None, 1)
            check_member(ROOT, name, digest)
    old = read(ROOT/OLD)
    verified = {}
    for record in old["owned_sources"] + old["supplemental_calibration_sources"]:
        for name_field, hash_field in (("path","sha256"), ("config_path","config_sha256"), ("study_path","study_sha256")):
            if name_field in record:
                name = record[name_field]
                local = (ROOT/name).exists() or (ROOT/name).is_symlink()
                check_member(ROOT if local else archive, name, record[hash_field])
                verified[name] = "worktree" if local else "archive"
    for name, expected in read(ROOT/POOL/"manifest.json")["files"].items():
        local = (ROOT/POOL/name).exists() or (ROOT/POOL/name).is_symlink()
        check_member((ROOT if local else archive)/POOL, name, expected)
    reserved = read(ROOT/POOL/"pool.json")["ordered_units"]
    hold_t = {u["target_fingerprint"] for u in reserved}
    hold_c = {v for u in reserved for v in u["context_fingerprints"]}
    latest = read(ROOT/LATEST)
    require(set(latest["holdout_target_fingerprints"]) == hold_t and
            set(latest["holdout_context_fingerprints"]) == hold_c, "reserved pool mismatch")
    targets = set(old["target_fingerprints"]) | set(latest["target_fingerprints"])
    contexts = set(old["context_fingerprints"]) | set(latest["context_fingerprints"])
    sources = {}
    counts = Counter()
    for label, root in (("archive", archive), ("worktree", ROOT)):
        files = subprocess.run(["rg", "--files", "--hidden", "--no-ignore", "docs/plans",
                                "docs/verification", "runs", "-g", "config.json", "-g", "targets.json",
                                "-g", "development-plan.json"], cwd=root, text=True, capture_output=True, check=True)
        def load(name):
            path = member(root, name)
            sources[f"{label}:{name}"] = sha(path)
            return read(path)
        for name in sorted(map(Path, files.stdout.splitlines())):
            data = read(member(root, name))
            if name.name == "development-plan.json":
                load(name)
                split, inputs = (load(name.parent/data[k]) for k in ("split", "targets"))
                for unit in split["units"]:
                    targets.update(target_fingerprint(t) for t in inputs["targets_by_unit"][unit["unit_id"]].values())
                    contexts.update(environment_fingerprint(p, unit["adaptation_initial"]) for p in ("constant","brake_recover"))
                    contexts.add(environment_fingerprint("pulse", unit["evaluation_initial"]))
            elif name.name == "targets.json":
                targets.update(target_fingerprint(t) for t in load(name)["targets"].values())
            elif "initial" in data and "programs" in data:
                cfg = load(name)
                study = name.parent/"study.json"
                contexts.update(environment_fingerprint(p, cfg["initial"]) for p in cfg["programs"])
                if (root/study).is_file():
                    study_data = load(study)
                    if "evaluation_initial" in study_data:
                        contexts.add(environment_fingerprint("pulse", study_data["evaluation_initial"]))
            else:
                continue
            counts[f"{label}:{name.parts[0]}:{name.name}"] += 1
    return targets, contexts, hold_t, hold_c, dict(
        pinned={str(k): v for k,v in PINS.items()}, historical_source_locations=dict(Counter(verified.values())),
        historical_source_locations_digest=identity(verified), discovered=counts, discovered_source_digest=identity(sources),
        unique_history_targets=len(targets), unique_history_contexts=len(contexts),
        reserved_units=len(reserved), reserved_targets=len(hold_t), reserved_contexts=len(hold_c),
        history_reserved_targets=len(targets & hold_t), history_reserved_contexts=len(contexts & hold_c))


def audit(archive):
    targets, contexts, hold_t, hold_c, exposure = history(archive)
    protocol, private = (read(ROOT/PLAN/f) for f in ("protocol.json", "evaluator-cells.json"))
    for name, expected in protocol["parents"].items():
        check_member(ROOT, name, expected)
    check_member(ROOT, CW1_FILE.relative_to(ROOT), CW1_HASH)
    require(tuple(inspect.signature(road_direction).parameters) == ("coordinate","initial_setting","samples")
            and tuple(f.name for f in fields(RoadSample)) == ("action_frame","after_gap_m","after_speed_mps"),
            "public direction port drift")
    caps, public = protocol["run_caps"], protocol["public"]
    configs = {c["id"]: public_input(public,c,caps) for c in public["contexts"]}
    coord = {c["id"]: c["coordinate"] for c in public["contexts"]}
    records = []
    for cell in private["cells"]:
        target = dict(zip(private["target_order"], cell["target"], strict=True))
        ControlledEvaluator({USER: target})  # Type/bounds validation only. Never ask for feedback.
        tf = target_fingerprint(target)
        key = cell["context"]
        cfg = configs[key]
        cf = [environment_fingerprint(p,cfg["initial"]) for p in cfg["programs"]]
        for arm, slot in zip(protocol["scope"]["arms"], cell["slots"], strict=True):
            path = BATCH/identity(slot)[:16]
            # Validate invocation shape without opening a workspace or advancing any frames.
            inspect.signature(SC1Study).bind(ROOT/path, cfg, {USER:target}, compensation_arm=arm,
                                             coordinate=coord[key], evaluation_initial=cfg["initial"], resume=False)
            records.append(dict(slot=slot, workspace=str(path), arm=arm, coordinate=coord[key],
                                public_config_sha256=identity(cfg), evaluator_target_fingerprint=tf,
                                phase_contexts=cf, **overlap_fields(tf, cf, targets, contexts, hold_t, hold_c)))
    require(len(records) == len({r["workspace"] for r in records}) == len({r["slot"] for r in records}) == 12,
            "nonunique slot/workspace")
    require(len({r["public_config_sha256"] for r in records}) == 2 and len({r["evaluator_target_fingerprint"] for r in records}) == 4,
            "public/hidden pairing mismatch")
    occupied = (ROOT/BATCH).exists() or (ROOT/BATCH).is_symlink() or (ROOT/BATCH.parent).resolve() != ROOT/BATCH.parent
    overlap = any(any(r[k] for k in ("historical_target","reserved_target","historical_contexts","reserved_contexts")) for r in records)
    total = len(records)
    return dict(status="HOLD_NOT_DISPATCHABLE", execution_authorized=False, registered_slots_started_by_audit=0,
                blockers=["fixture verifier is not a sign-neutral two-coordinate batch gate",
                          "SC1 cache namespace digest includes a random ownership run ID; not a target leak but not strictly run-ID independent",
                          "no accepted fail-stop batch command; per-slot bindings are not a launch authorization"],
                exposure=exposure, slot_overlap=overlap, workspace_root_occupied=occupied,
                exposure_check_pass=not (overlap or exposure["history_reserved_targets"] or exposure["history_reserved_contexts"]),
                public_configurations=configs, slots=records, run_caps=caps,
                aggregate_caps=dict(workspaces=total,frames=total*(caps["adapt_frames_per_run"]+caps["frozen_frames_per_run"]),
                                    offline_attempts=total*caps["offline_transport_attempts_per_run"],
                                    synthetic_tokens=total*caps["synthetic_token_cap_per_run"],
                                    cloud_tokens=protocol["scope"]["cloud_tokens"],repeat=caps["repeat"]),
                callable="responsivegpt.application.g6_sc1_runner.SC1Study(root, public_config, {user: evaluator_target}, compensation_arm=arm, coordinate=coordinate, evaluation_initial=public_config['initial'], resume=False)",
                dispatch_command=None, archive_root=str(archive), workspace_root=str(ROOT), interpreter=sys.executable,
                python_version=platform.python_version(), audit_sha256=sha(Path(__file__)),
                source_tree_identity=identity(source_identity()), cw1_sha256=CW1_HASH, r4=method_contract())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", required=True, type=Path)
    output = parser.add_mutually_exclusive_group(required=True)
    output.add_argument("--record", type=Path)
    output.add_argument("--check", type=Path)
    args = parser.parse_args()
    result = audit(args.archive.resolve())
    if args.record:
        with args.record.open("x") as out:
            json.dump(result, out, sort_keys=True, indent=2, allow_nan=False)
            out.write("\n")
    else:
        require(read(args.check) == result, "Admission snapshot drift; do not dispatch")
    print(result["status"], "exposure_check_pass:", result["exposure_check_pass"],
          "workspace_root_occupied:", result["workspace_root_occupied"], "slots:", len(result["slots"]))
