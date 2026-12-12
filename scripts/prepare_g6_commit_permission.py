"""Prepare/check only: no study instantiation, dispatch, authorization or model calls."""
import argparse
import hashlib
import inspect
import json
import platform
from pathlib import Path
import sqlite3
import subprocess
import sys
from importlib.metadata import version

from scripts import audit_g6_sc1_admission as audit
from scripts.prepare_g6_holdout import environment_fingerprint, target_fingerprint, uniform
from responsivegpt.application.execution_config import execution_config
from responsivegpt.application.execution_runner import source_identity
from responsivegpt.application.g6_persistent_write_contrast import PersistentWriteStudy
from responsivegpt.simulation.feedback_evaluator import ControlledEvaluator

ROOT = audit.ROOT
PLAN = Path("docs/plans/20261205_g6_commit_permission_speed_v1")
FROZEN = ROOT / PLAN / "frozen"
BATCH = Path("runs/g6_commit_permission_speed_v1")
ENGINEERING = Path("docs/verification/20261205_g6_commit_permission_v1")
PRIOR = Path("docs/plans/20261205_g6_sc1_dispatch_v2/manifest.json")
USER = "controlled-subject"
SPEED = "progress_speed_mps"
PROGRAMS = ("constant", "brake_recover", "pulse")
require = audit.require


def encode(obj):
    return (json.dumps(obj, sort_keys=True, indent=2, allow_nan=False) + "\n").encode()


def select(rules, bounds, excluded_targets, excluded_contexts):
    rejected = []
    for i in range(rules["first_index"], rules["max_index"] + 1):
        def draw(label, limits):
            return uniform(rules["seed"], i, label, *limits)
        adapt, frozen = ({k:draw(stage + ":" + k, limits) for k, limits in bounds.items()}
                         for stage in ("adaptation", "evaluation"))
        speed = draw("public_speed", rules["public_speed_range_mps"])
        profile = {SPEED:speed, "following_margin_s":rules["public_and_evaluator_headway_s"],
                   "comfort_jerk_mps3":rules["public_and_evaluator_jerk_mps3"]}
        goals = {key:{**profile, SPEED:round(speed + sign * rules["speed_offset_mps"], 6)}
                 for key, sign in (("c01", -1), ("c02", 1))}
        tf = {k:target_fingerprint(v) for k,v in goals.items()}
        cf = [environment_fingerprint(p, a) for p,a in zip(PROGRAMS, (adapt, adapt, frozen), strict=True)]
        t, c = sorted(set(tf.values()) & excluded_targets), sorted(set(cf) & excluded_contexts)
        require(len(set(tf.values())) == 2 and len(set(cf)) == 3, "degenerate pair design")
        if t or c:
            rejected.append(dict(index=i, conflicting_targets=t, conflicting_contexts=c))
            continue
        return dict(index=i, rejected=rejected, adaptation=adapt, evaluation=frozen, profile=profile,
                    goals=goals, target_fingerprints=tf, context_fingerprints=cf)
    raise ValueError("no unused pair in frozen index range")


def check_empty_batch(root, path):
    require((root / path).resolve() == root / path and not (root / path).exists()
            and not (root / path).is_symlink(), "future output root occupied or redirected")


def build():
    gate = json.loads(subprocess.check_output([sys.executable, "-B", "scripts/check_route_acceptance.py",
                                               "--before", "G6"], cwd=ROOT))
    require(gate["validation_status"] == "PASS" and gate["stage_status"]["G6"] == "IN_PROGRESS"
            and gate["stage_status"]["G7"] == "NOT_STARTED", "not a G6 preparation gate")
    check_empty_batch(ROOT, BATCH)
    audit.check_member(ROOT, audit.CW1_FILE.relative_to(ROOT), audit.CW1_HASH)
    r4 = audit.method_contract()
    audit.check_member(ROOT, PRIOR, "e53318fee139760f0871c0eb8290fae8971448ba46ab700daf7c88e95ffc3604")
    audit.check_member(ROOT, ENGINEERING / "SHA256SUMS", "9b134e8a59621794d3e62ed2d08d3554ca1aa9d254507ae17aa2852b2204b5c8")
    for line in (ROOT / ENGINEERING / "SHA256SUMS").read_text().splitlines():
        expected, name = line.split(None, 1)
        audit.check_member(ROOT, name, expected)
    evidence = audit.read(ROOT / ENGINEERING / "engineering-review.json")
    for name, expected in evidence["raw_sha256"].items():
        audit.check_member(ROOT / "runs/g6_engineering_commit_permission_v1", name, expected)

    archive = Path(audit.read(ROOT / PRIOR)["archive_root"])
    check_empty_batch(archive, BATCH)
    ht, hc, rt, rc, provenance = audit.history(archive)
    require(not (ht & rt or hc & rc) and (len(rt), len(rc)) == (256, 768), "contaminated reserved pool")
    protocol = audit.read(ROOT / PLAN / "protocol.json")
    bounds = audit.read(ROOT / audit.POOL / "pool.json")["initial_prior_bounds"]
    chosen = select(protocol["selection"], bounds, ht | rt, hc | rc)
    caps = protocol["budget"]
    public = execution_config(users=[USER], initial=chosen["adaptation"], programs=list(PROGRAMS),
                              initial_preferences={USER:chosen["profile"]}, fixture_bias=0.,
                              max_frames=caps["adaptation_frames_per_slot"] + caps["frozen_frames_per_slot"],
                              run_limits=dict(max_attempts=caps["local_attempts_per_slot"],
                                              max_tokens=caps["synthetic_tokens_per_slot"], stop_on_unresolved=True))
    slots = []
    for slot, cell, arm in protocol["order"]:
        target = {USER:chosen["goals"][cell]}
        ControlledEvaluator(target)  # schema only; never ask for feedback or use a trajectory
        inspect.signature(PersistentWriteStudy).bind(ROOT/BATCH/slot, public, target, permission=arm,
                                                     evaluation_initial=chosen["evaluation"], resume=False)
        slots.append(dict(slot=slot, evaluator_cell=cell, permission=arm, workspace=str(BATCH/slot),
                          status_at_freeze="NOT_STARTED", public_config_hash=audit.identity(public),
                          evaluator_target_fingerprint=chosen["target_fingerprints"][cell]))
    require(len(slots) == len({s["workspace"] for s in slots}) == 4 and
            {(s["evaluator_cell"],s["permission"]) for s in slots}
            == {(c,a) for c in ("c01","c02") for a in ("allow","block")}, "incomplete or duplicate pair")
    report = dict(provenance=provenance, historical_targets=sorted(ht), historical_contexts=sorted(hc),
                  reserved_targets=sorted(rt), reserved_contexts=sorted(rc), selected_index=chosen["index"],
                  rejected_candidates=chosen["rejected"], initial_envelope=bounds,
                  phase_contexts=dict(zip(PROGRAMS, chosen["context_fingerprints"], strict=True)),
                  overlaps={k:audit.overlap_fields(tf,chosen["context_fingerprints"],ht,hc,rt,rc)
                            for k,tf in chosen["target_fingerprints"].items()})
    files = {"public-input.json":dict(config=public, evaluation_initial=chosen["evaluation"]),
             "evaluator-inputs.json":dict(scope="evaluator only; never pass file or cell ID to policy",
                                          cells={c:{USER:v} for c,v in chosen["goals"].items()}),
             "exposure.json":report}
    sources = [PLAN/"protocol.json", PRIOR, ENGINEERING/"SHA256SUMS", Path(__file__).resolve().relative_to(ROOT),
               PLAN/"score.py", Path("scripts/audit_g6_sc1_admission.py"), Path("scripts/prepare_g6_holdout.py"),
               Path("scripts/check_route_acceptance.py"), Path("docs/plans/20261028_execution/protocol-freeze.json")]
    manifest = dict(schema=protocol["version"], status="DESIGN_FROZEN_NOT_AUTHORIZED", dispatch_argv=None,
                    scope="offline engineering/development; no G7", registered_slots_started_at_freeze=0,
                    slots=slots, source_sha256={str(p):audit.sha(ROOT/p) for p in sources},
                    input_file_sha256={k:hashlib.sha256(encode(v)).hexdigest() for k,v in files.items()},
                    source_tree_sha256=audit.identity(source_identity()), phase_contexts=report["phase_contexts"],
                    budget_per_slot=caps, total_caps=dict(slots=4, frames=4*public["max_frames"],
                    local_attempts=4*caps["local_attempts_per_slot"], synthetic_tokens=4*caps["synthetic_tokens_per_slot"],
                    supervisor_wall_seconds=caps["supervisor_wall_seconds_batch"],
                    retries=0, cloud_calls=0, paid_tokens=0), run_identity="stable slot/path; bind native UUID on first open",
                    cw1_sha256=audit.CW1_HASH, r4_contract=r4,
                    code_entry="responsivegpt.application.g6_persistent_write_contrast.PersistentWriteStudy",
                    runtime=dict(python=sys.executable, python_version=platform.python_version(),
                    system=platform.system(), machine=platform.machine(), sqlite=sqlite3.sqlite_version,
                    packages={k:version(k) for k in ("httpx","numpy","openai","pydantic","requests")}))
    return {**files, "manifest.json":manifest}


def save_or_check(files, folder, mode, want=None):
    require(folder.resolve() == folder and not folder.is_symlink(), "indirect freeze directory")
    if mode == "prepare":
        folder.mkdir(exist_ok=False)
        for k,v in files.items():
            with (folder/k).open("xb") as f:
                f.write(encode(v))
            (folder/k).chmod(0o444)
    else:
        require(mode == "check" and set(p.name for p in folder.iterdir()) == set(files), "freeze members changed")
        audit.check_member(folder, "manifest.json", want)
        for k,v in files.items():
            require(audit.member(folder,k).read_bytes() == encode(v), "input, protocol, runtime or exposure drift: "+k)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="mode", required=True)
    sub.add_parser("prepare")
    sub.add_parser("check").add_argument("--sha256", required=True)
    args = parser.parse_args()
    files = build()
    save_or_check(files, FROZEN, args.mode, getattr(args,"sha256",None))
    print(files["manifest.json"]["status"], audit.sha(FROZEN/"manifest.json"), "0/4 slots started")
