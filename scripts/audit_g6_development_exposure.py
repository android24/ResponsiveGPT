"""Read-only G6 input audit. Never follow a holdout manifest or score a trajectory."""
import argparse
from collections import Counter
import hashlib
import json
import os
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts.prepare_g6_holdout import environment_fingerprint, target_fingerprint

FROZEN = Path("docs/plans/20261205_g6_write_context_manifest_v1/frozen")
FIXTURE = Path("runs/g6_public_fixture_admission_v1")
RESERVED = "20261108_g6_holdout_pool_v1"
PROGRAMS = ["constant", "brake_recover", "pulse"]
DEST = ROOT / "docs/verification/20261205_g6_dev02_exposure_v1/inventory.json"


def require(condition, message):
    if not condition:
        raise ValueError(message)


def groups(adapt, frozen):
    return [environment_fingerprint(p, frozen if p == "pulse" else adapt) for p in PROGRAMS]


def hashes(values):
    result = set(values)
    require(len(values) == len(result) and all(re.fullmatch("[0-9a-f]{64}", x) for x in result),
            "malformed or duplicate fingerprint")
    return result


def disjoint(actual, forbidden, label):
    require(not actual.intersection(forbidden), label + " overlap")


def guard(event, args):
    if event.startswith(("socket.", "subprocess.")):
        raise PermissionError("no network or subprocesses in this audit")
    if event in ("open", "os.scandir") and isinstance(args[0], (bytes, str, os.PathLike)):
        p = Path(os.fsdecode(args[0]))
        if RESERVED in p.parts or p.name.startswith(".env"):
            raise PermissionError("protected path")


def discover():
    names = {"config.json", "study.json", "targets.json", "development-plan.json", "evaluation-inputs.json"}
    found = {n: set() for n in names}
    def fail(exc):
        raise exc
    for base in ["docs/plans", "docs/verification", "runs", "artifacts"]:
        for folder, dirs, files in os.walk(ROOT / base, onerror=fail):
            dirs[:] = [d for d in dirs if d not in (RESERVED, "private_cache", "__pycache__")]
            for name in names.intersection(files):
                found[name].add((Path(folder) / name).relative_to(ROOT))
    return found


def audit():
    sources = {}
    def read(path, digest=None):
        path = Path(path)
        full = ROOT / path
        require(not path.is_absolute() and ".." not in path.parts and full.resolve() == full, "unsafe input path")
        raw = full.read_bytes()
        actual = hashlib.sha256(raw).hexdigest()
        require(digest is None or digest == actual, "input seal mismatch: " + str(path))
        sources[str(path)] = actual
        return json.loads(raw)

    manifest = read(FROZEN / "manifest.json", "8149f355d5b1b3c2e07c316d4f8e93e9696047b4813477f98fac6b4a31918f04")
    files = {k: read(FROZEN / k, v) for k, v in manifest["input_file_sha256"].items()}
    exposure = files["exposure.json"]
    snap = exposure["snapshot"]
    ht, hc = hashes(snap["historical_targets"]), hashes(snap["historical_contexts"])
    rt, rc = hashes(snap["reserved_targets"]), hashes(snap["reserved_contexts"])
    require((len(ht),len(hc),len(rt),len(rc)) == (53,153,256,768), "sealed denominator")
    nt, nc = hashes(exposure["target_fingerprints"].values()), hashes(exposure["context_fingerprints"].values())
    disjoint(nt, ht, "registered targets versus prior")
    disjoint(nc, hc, "registered contexts versus prior")
    targets, contexts = ht | nt, hc | nc
    disjoint(targets, rt, "all targets versus reserved")
    disjoint(contexts, rc, "all contexts versus reserved")
    staged = read("docs/verification/20261108_g6_staged_v3/development/development-split.json",
                  "9cbf2ef74791df73ceed066bfc0f590de6c5bff0020f5260d4fb2fd3370a760a")
    for u in staged["units"]:
        cc = groups(u["adaptation_initial"], u["evaluation_initial"])
        require(u["target_sha256"] in ht and set(cc) <= hc
                and cc == u["adaptation_groups"] + u["evaluation_groups"], "staged history missing")
    ledger = read("docs/verification/20261129_g6_clarify_fresh_v1/development-exposure.json",
                  "1023b9cc7af26224d2fa1dc56e947274aa1372b9c2448401602a2a755f3f1f57")
    clar = Path("runs/g6_clarify_fresh_v1/plan")
    z = read(clar / "evaluator-only.json")
    replay = []
    for u in read(clar / "public.json")["units"]:
        tt, cc = target_fingerprint(z[u["user"]]), groups(u["adapt_initial"], u["freeze_initial"])
        require(tt == u["target_fingerprint"] and cc == u["contexts"] and tt in ht and set(cc) <= hc,
                "clarification history missing")
        replay.append(dict(unit=u["unit"], target_fingerprint=tt, context_fingerprints=cc))
    require(replay == ledger["units"], "clarification ledger mismatch")
    found = discover()
    require({p.parent for p in found["config.json"]} == {p.parent for p in found["study.json"]},
            "missing config or phase study")
    seen_targets, seen_contexts = set(), set()
    raw, used_labels = {}, set()
    for p in sorted(found["config.json"]):
        folder = p.parent
        cfg, study = read(p), read(folder / "study.json")
        require(cfg["programs"] == PROGRAMS, "unexpected programs: " + str(p))
        cc = groups(cfg["initial"], study["evaluation_initial"])
        phases = [(s["name"], s["learning"], s["context_groups"]) for s in study["phases"]]
        require(phases == [("adaptation", True, cc[:2]), ("frozen_evaluation", False, cc[2:])],
                "phase identity mismatch: " + str(p))
        labels = folder / "evaluation/targets.json"
        if labels in found["targets.json"]:
            z = read(labels)["targets"]
            require(set(z) == set(cfg["users"]), "target/config user mismatch")
            tt = sorted({target_fingerprint(v) for v in z.values()})
            used_labels.add(labels)
        else:
            require(folder.parent.name in ("legacy-bridge", "legacy-bridge-b"), "no evaluator input: " + str(p))
            legacy = read(folder.parent / "declared.json")["mechanical_inputs"]
            tt = [target_fingerprint(legacy["simulated_target"])]
            require(tt == [legacy["target_fingerprint"]] and cc == legacy["context_fingerprints"], "legacy alias")
        seen_targets.update(tt)
        seen_contexts.update(cc)
        raw[str(folder)] = {"targets": tt, "contexts": cc}
    require(used_labels == found["targets.json"], "orphaned run targets")
    require(seen_targets <= targets and seen_contexts <= contexts, "unregistered development exposure")
    for k, probe in snap["probes"].items():
        path = k.removeprefix("worktree:")
        require(raw[path]["targets"] == [probe["target"]] and set(raw[path]["contexts"]) <= set(probe["contexts"]),
                "probe versus sealed history mismatch")

    # Check actual per-slot inputs, not only names or the declaration at selection time.
    for s in manifest["slots"]:
        tv, = files[s["evaluator_file"]].values()
        tt = target_fingerprint(tv)
        cc = groups(files[s["config_file"]]["initial"], files[s["evaluation_initial_file"]])
        require(tt == s["target_fingerprint"] and tt in nt and set(cc) <= nc
                and cc[-1] == s["evaluation_context"] and raw[s["workspace"]] == {"targets":[tt],"contexts":cc},
                "registered slot did not receive its declared inputs")
    plans, used_eval = {}, set()
    for p in sorted(found["development-plan.json"]):
        plan = read(p)
        def member(field):
            path = p.parent / plan[field]
            require(path.parent == p.parent, "expected sibling input")
            return read(path, plan[field + "_sha256"])
        split, idx, z = member("split"), member("exposure_index"), member("targets")
        used_eval.add(p.parent / plan["targets"])
        require(hashes(idx["holdout_target_fingerprints"]) == rt and hashes(idx["holdout_context_fingerprints"]) == rc
                and idx["holdout_manifest"] == plan["holdout_manifest"]
                and plan["holdout_manifest"]["sha256"] == "174e21f207236f724325b9734c923b522bbbd08975c7800d31715913b1bb7cc2",
                "different reserved index")
        prior_t, prior_c = hashes(idx["target_fingerprints"]), hashes(idx["context_fingerprints"])
        require(prior_t <= ht and prior_c <= hc, "historical exclusions not carried forward")
        rows = {}
        for u in split["units"]:
            uid, user = u["unit_id"], u["user_id"]
            tt = target_fingerprint(z["targets_by_unit"][uid][user])
            cc = groups(u["adaptation_initial"], u["evaluation_initial"])
            require(tt == u["target_fingerprint"] and cc == u["context_fingerprints"]
                    and tt in ht and set(cc) <= hc and uid not in rows, "split unit identity")
            disjoint({tt}, prior_t, "development draw vs its prior target")
            disjoint(set(cc), prior_c, "development draw vs its prior context")
            rows[uid] = {"targets":[tt], "contexts":cc}
        require(set(rows) == set(z["targets_by_unit"]) == {s["unit_id"] for s in plan["slots"]}, "unit denominator")
        for s in plan["slots"]:
            cfg = s["public_execution"]
            cc = groups(cfg["initial"], s["evaluation_initial"])
            require(cfg["programs"] == PROGRAMS and cc == rows[s["unit_id"]]["contexts"], "slot input mismatch")
            folder = str(p.parent / "runs" / s["slot_id"])
            if folder in raw:
                require(raw[folder] == rows[s["unit_id"]], "actual versus planned unit")
        plans[str(p)] = dict(role=split["role"], units=rows, slots=len(plan["slots"]),
                             declared_units=split["independent_units"])
    require(used_eval == found["evaluation-inputs.json"], "orphaned plan targets")
    fixture_path = FIXTURE / "development-plan.json"
    f = plans[str(fixture_path)]
    require(sources[str(fixture_path)] == "16f990abbfb5917c49aff85ae7fc6ad097a629e245597d01fa6d3a2d492a6f68"
            and f["role"] == "DISCLOSED_ENGINEERING_FIXTURE_NOT_A_RESEARCH_SAMPLE"
            and f["declared_units"] == 0 and f["slots"] == 5, "public fixture wrongly counted")
    local = next(iter(f["units"].values()))
    require(all(raw[str(FIXTURE / "runs" / s["slot_id"])] == local for s in read(fixture_path)["slots"]),
            "missing or different actual fixture arm")
    return dict(scope="G6 disclosed development inputs; known longitudinal simulator programs only",
                historical={"targets":len(ht), "contexts":len(hc)}, registered_additions={"targets":len(nt),"contexts":len(nc)},
                exposed_targets=sorted(targets), exposed_contexts=sorted(contexts),
                reserved={"targets":len(rt),"contexts":len(rc)}, overlap={"targets":0,"contexts":0},
                research_units_added=0, formal_N=None, raw_targets=len(seen_targets), raw_contexts=len(seen_contexts),
                raw_by_root=dict(Counter(Path(k).parts[0] for k in raw)), plans=plans, raw=raw, sources=sources)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("snapshot","check"))
    args = parser.parse_args()
    sys.addaudithook(guard)
    evidence = audit()
    if args.action == "snapshot":
        with DEST.open("x", encoding="utf-8") as out:
            out.write(json.dumps(evidence, sort_keys=True, indent=2) + "\n")
    else:
        require(evidence == json.loads(DEST.read_bytes()), "source inventory changed; review required")
    print(json.dumps(dict(status="VERIFIED_DISCLOSED_GROUPS", raw_slots=len(evidence["raw"]),
                          raw_targets=evidence["raw_targets"], raw_contexts=evidence["raw_contexts"],
                          plans=len(evidence["plans"]), prior_targets=len(evidence["exposed_targets"]),
                          prior_contexts=len(evidence["exposed_contexts"]), overlap=evidence["overlap"],
                          source_files=len(evidence["sources"]), raw_by_root=evidence["raw_by_root"]), sort_keys=True))


if __name__ == "__main__":
    main()
