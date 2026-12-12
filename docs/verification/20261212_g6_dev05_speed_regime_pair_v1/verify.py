"""Check the saved fixture from raw frames, exercise negative decisions, then replay once."""
import csv
import json
from collections import defaultdict
from copy import deepcopy
from math import isclose
from pathlib import Path
from statistics import mean
from tempfile import TemporaryDirectory

from run import PIN, PROTOCOL, compare, run, sha


def check(test, label):
    if not test:
        raise ValueError(label)


def close(x, y, label):
    check(isclose(x, y, rel_tol=0, abs_tol=1e-8), label)


def verify():
    saved = PROTOCOL.parent / "output"
    p = json.loads(PROTOCOL.read_text())
    s = json.loads((saved / "result.json").read_text())
    check(sha(PROTOCOL) == s["protocol_sha256"] == PIN, "protocol identity")
    check(sha(saved / "frames.csv") == s["frames_sha256"], "trace identity")
    with (saved / "frames.csv").open(newline="") as f:
        frames = defaultdict(list)
        for row in csv.DictReader(f):
            frames[row["case"]].append(row)
    expected = {f"v{lead}_{regime}_{arm}"
                for lead in p["blocks_lead_mps"] for regime in p["initial_gap_m"]
                for arm in p["interventions"]}
    check(set(frames) == expected == {c["case"] for c in s["cases"]}
          and len(s["cases"]) == len(expected), "case roster")
    check([b["lead"] for b in s["blocks"]] == p["blocks_lead_mps"], "block roster")
    means = {}
    for c in s["cases"]:
        key, regime, lead, arm = c["case"], c["regime"], c["lead"], c["arm"]
        check(key == f"v{lead}_{regime}_{arm}", key)
        rr = frames[key]
        check(len(rr) == c["frames"] == p["frames"] and not c["issues"]
              and c["terminal"] == "time_limit_survival", key)
        gap, v, dt = p["initial_gap_m"][regime], lead, p["dt_s"]
        profile = {k: val + p["interventions"][arm].get(k, 0)
                   for k, val in p["base_profile"].items()}
        check(profile == c["profile"], key)
        for i, r in enumerate(rr, 1):
            check(int(r["step"]) == i, key)
            close(float(r["outcome_s"]), i * dt, key)
            close(float(r["lead_mps"]), lead, key)
            close(float(r["requested_speed"]), profile["progress_speed_mps"], key)
            close(float(r["requested_headway"]), profile["following_margin_s"], key)
            check(r["gap_penalty_active"] == str(gap < 2 + v * profile["following_margin_s"]), key)
            v1 = float(r["ego_mps"])
            close(v + dt * float(r["final_accel"]), v1, key)
            gap1 = float(r["gap_m"])
            close(gap + dt * (lead - (v + v1) / 2), gap1, key)
            close(gap1 / v1, float(r["headway_s"]), key)
            check(r["valid_feasible"] == "True" and r["collision"] == "False", key)
            gap, v = gap1, v1
        for name, (lo, hi) in p["windows_after_s"].items():
            win = [r for r in rr if lo <= float(r["outcome_s"]) < hi]
            logged = c["windows"][name]
            check(len(win) == logged["n"] == round((hi-lo)/dt), key)
            for metric, col in (("speed", "ego_mps"), ("headway", "headway_s")):
                value = mean(float(r[col]) for r in win)
                close(value, logged[metric], key)
                if name == "primary":
                    means[lead, regime, arm, metric] = value
            if name == "primary":
                for r in win:
                    check(r["gap_penalty_active"] == str(regime == "following")
                          and all(r[k] == "False" for k in
                                  ("projected", "clipped", "rate_limited", "speed_ceiling")), key)
    for b in s["blocks"]:
        lead = b["lead"]
        for regime in p["initial_gap_m"]:
            for arm in ("speed_plus", "headway_plus"):
                for metric in ("speed", "headway"):
                    d = means[lead, regime, arm, metric] - means[lead, regime, "base", metric]
                    close(d, b["deltas"][regime][arm][metric], "raw delta")
        cases = [c for c in s["cases"] if c["lead"] == lead]
        check(compare(p, lead, cases) == b, "saved decision")
        check(compare(p, lead, cases[:-1])["status"] == "INCONCLUSIVE", "missing case")
        check(compare(p, lead, cases + cases[:1])["status"] == "INCONCLUSIVE", "duplicate case")
        invalid = deepcopy(cases)
        invalid[0]["issues"].append("incomplete_primary_window")
        check(compare(p, lead, invalid)["status"] == "INCONCLUSIVE", "invalid case")
        rival = deepcopy(cases)
        speed_arm = next(c for c in rival if c["arm"] == "speed_plus" and c["regime"] == "free")
        speed_arm["windows"]["primary"]["speed"] = means[lead, "free", "base", "speed"]
        check(compare(p, lead, rival)["status"] == "CONTRADICTED", "absent speed interaction")
    with TemporaryDirectory() as tmp:
        replica = Path(tmp) / "replica"
        run(replica)
        for name in ("frames.csv", "result.json"):
            check(sha(saved / name) == sha(replica / name), f"replay {name}")
    print("PASS: all raw frames, both windows, paired contrasts, negative controls, byte-identical replay")


if __name__ == "__main__":
    verify()
