"""Read live counts, or verify and seal terminal evidence for pair 0002 only."""
import argparse
import hashlib
import importlib.util
import json
from pathlib import Path
import subprocess

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
DAY = ROOT / "docs/plans/20261201_g6_presend_real_pair_0002"
P = DAY / "development-plan.json"
PLAN = "c4d9e947a8d5683b1cee8f420c3fd54e88517c3e592db4e9cb0288221129f705"
ADMISSION = HERE.parent / "20261201_g6_fresh_pair_prepare_v1/manifest.json"
PRIOR = HERE.parent / "20261129_g6_presend_real_pair_live_v1"


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def read(p):
    return json.loads(p.read_bytes())


def create(name, data):
    with (HERE / name).open("x") as stream:
        print(json.dumps(data, indent=2, ensure_ascii=False), file=stream)


def verifier():
    if (digest(P) != PLAN or digest(ADMISSION) != "13597ddb279fd02ee366db160dd1b19830db390ed5a5df8eba0bc8ae1eb4b701"
            or digest(PRIOR / "manifest.json") != "157158d01b9799d7f3a2c28ebec0e4e2a5a491ae38f9bc93bdb6c4a24b6c1102"
            or digest(PRIOR / "review.py") != read(PRIOR / "manifest.json")["files"]["review.py"]):
        raise ValueError("pair, admission or verifier digest changed")
    spec = importlib.util.spec_from_file_location("terminal_oracle", PRIOR / "review.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    mod.P, mod.DAY, mod.EXPECTED = P, DAY, PLAN
    return mod


def terminal(mod):
    data = mod.verify()
    arms = data["arms"]
    if [a["arm"] for a in arms] != ["full", "fixed_profile"]:
        raise ValueError("wrong pair or arm order")
    eligible = data["technical_pair_pass"] and all(
        a["observed_only_rescore"]["status"] == "observed"
        and a["observed_only_rescore"]["window_count"] == a["observed_only_rescore"]["observed_window_count"] == 2
        and a["observed_only_rescore"]["safety"]["observed_frames"] == a["frozen_checks"] == 300
        and not a["observed_only_rescore"]["integrity_errors"] for a in arms)
    data.update(pair_contrast_eligible=eligible,
                descriptive_loss_fixed_minus_full=(arms[1]["frozen_value"] - arms[0]["frozen_value"]) if eligible else None,
                predecessor_0001="one complete arm, no pair; no pooling")
    for arm in arms:
        state = arm.get("profile_at_freeze")
        if state:
            state["changes"] = {k: v - state["initial"][k] for k, v in state["frozen"].items()}
        result = DAY / "runs" / ("dev-cloud-r4-presend-pair-0002__" + arm["arm"]) / "g6-development-result.json"
        if result.exists():
            arm["runner_wall_s"] = read(result)["summary"]["wall_elapsed_s"]
    return data


def hashes(folder, base):
    return {str(p.relative_to(base)): digest(p) for p in sorted(folder.rglob("*"))
            if p.is_file() and p.name not in {"manifest.json", ".DS_Store"} and "__pycache__" not in p.parts
            and not p.name.endswith("-shm") and not (p.name.endswith("-wal") and p.stat().st_size == 0)}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=("status", "terminal", "seal"))
    action = parser.parse_args().action
    mod = verifier()
    if action == "status":
        print(json.dumps(mod.snapshot()))
    elif action == "terminal":
        create("terminal-review.json", terminal(mod))
    else:
        stored = read(HERE / "terminal-review.json")
        rerun = json.loads(json.dumps(terminal(mod)))
        if {k:v for k,v in rerun.items() if k!="at"} != {k:v for k,v in stored.items() if k!="at"}:
            raise ValueError("terminal results no longer reproduce")
        files, raw = hashes(HERE, HERE), hashes(DAY, ROOT)
        create("manifest.json", dict(scope="G6 single simulated unit, no G7", plan_sha256=PLAN,
            base_commit=subprocess.check_output(["git","rev-parse","HEAD"],cwd=ROOT,text=True).strip(),
            admission_sha256=digest(ADMISSION), authorization_sha256=digest(DAY / "authorization.json"),
            files=files, raw=raw))
        print(digest(HERE / "manifest.json"), len(files), len(raw))
