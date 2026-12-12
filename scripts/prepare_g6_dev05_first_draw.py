"""Commit once, materialize once, or independently re-derive the same offline inputs."""
import argparse
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import sys

from scripts.audit_g6_development_exposure import RESERVED, audit as refresh_inventory, groups, guard, hashes
from scripts.audit_g6_dev04_criteria import ROOT, require, sealed
from scripts.check_g6_dev05_pilot_design import DESIGN_SHA, INPUTS, check_group_shape
from scripts.prepare_g6_holdout import target_fingerprint, uniform


DEST = ROOT / "docs/plans/20261206_g6_dev05_first_draw_v1"
CONSENT = ("docs/verification/20261206_g6_dev05_first_draw_v1/offline-consent.json",
           "7fb8ab9243d2e47e661a35afd0771d81f3c9c222eccd2c6d164699c70549bf47")
INDICES = (1, 2)
SCHEMA = "g6_dev05_first_draw_v1"
SAMPLING_PINS = {
    "scripts/prepare_g6_holdout.py":"52e94cf59b6f0fb6f313ba1c2ba5d24460cc067bbb00600cb6ad7fcdfd13e586",
    "scripts/audit_g6_development_exposure.py":"895c499a22cce4f4778fada39419293912a4c7e8fa1f7ee2e3236bfbe219b34c",
    "scripts/check_g6_dev05_pilot_design.py":"6fa0cf098099d6542ee844352fd03d45fa006dfa1567c53e982340250cdd1151",
    "src/responsivegpt/domain/preference_state.py":"346a76c7d2a9f55221f153906f5715ba97acf3ae77c6bc7395cff0c5b387f57f",
    "src/responsivegpt/application/longitudinal_risk.py":"bed95ba25af128e56037e507b3f706146ef3b4866e5dab8ae6d3259fccfb054d",
}


def encoded(value):
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False) + "\n").encode()


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def write_once(path, value):
    raw = encoded(value)
    with path.open("xb") as out:
        out.write(raw)
        out.flush()
        os.fsync(out.fileno())
    return digest(raw)


def load_checked(path, pin):
    require(digest(raw := path.read_bytes()) == pin, "seal mismatch: " + path.name)
    return json.loads(raw)


def inputs():
    for path, pin in SAMPLING_PINS.items():
        sealed(path, pin)
    consent = json.loads(sealed(*CONSENT))
    require(consent["design_sha256"] == DESIGN_SHA and consent["indices"] == list(INDICES)
            and consent["model_calls_authorized"] == 0 and consent["dispatchable"] is False, "scope mismatch")
    return json.loads(sealed(*INPUTS["design"]))


def refresh():
    # Re-read actual local input inventories, not an old exclusion index alone.
    for folder in (ROOT/"docs/plans").iterdir():
        if folder.name != RESERVED and folder != DEST and not folder.is_symlink() and folder.is_dir():
            require(not (folder/"exposure-after.json").exists(), "additional offline exposure; review required")
    live = refresh_inventory()
    require(live == json.loads(sealed(*INPUTS["exposure"])), "new or changed exposure; hold before draw")
    snap = json.loads(sealed(*INPUTS["public_snapshot"]))["snapshot"]
    return {"prior_targets": live["exposed_targets"], "prior_contexts": live["exposed_contexts"],
            "reserved_targets": snap["reserved_targets"], "reserved_contexts": snap["reserved_contexts"],
            "refreshed_inventory_sha256": INPUTS["exposure"][1],
            "public_reserved_snapshot_sha256": INPUTS["public_snapshot"][1],
            "source_files":len(live["sources"]), "plans":len(live["plans"]), "raw_configs":len(live["raw"])}


def commit(dest, exclusions):
    inputs()
    dest.mkdir(exist_ok=False)  # The fixed output directory is also the single-use claim.
    owner = dest / "owner"
    owner.mkdir(mode=0o700)
    before = write_once(dest / "exposure-before.json", exclusions)
    seed = secrets.token_hex(32)
    write_once(owner / "entropy.json", {"seed":seed})
    return write_once(dest / "commitment.json", {
        "schema":SCHEMA, "consent_sha256":CONSENT[1], "design_sha256":DESIGN_SHA,
        "implementation_sha256":digest(Path(__file__).read_bytes()), "sampler_pins":SAMPLING_PINS,
        "exposure_before_sha256":before,
        "entropy_commitment_sha256":digest(bytes.fromhex(seed)), "entropy_encoding":"32 bytes, lowercase hex sampler seed",
        "indices":list(INDICES), "emitted_before_candidates":True,
        "committed_at":datetime.now(timezone(timedelta(hours=8))).isoformat()})


def bound_inputs(dest, pin):
    commitment = load_checked(dest/"commitment.json", pin)
    require(commitment["schema"] == SCHEMA and commitment["indices"] == list(INDICES)
            and commitment["consent_sha256"] == CONSENT[1] and commitment["design_sha256"] == DESIGN_SHA
            and commitment["implementation_sha256"] == digest(Path(__file__).read_bytes()), "commitment identity mismatch")
    seed = json.loads((dest/"owner/entropy.json").read_bytes())["seed"]
    require(re.fullmatch(r"[0-9a-f]{64}", seed) and
            digest(bytes.fromhex(seed)) == commitment["entropy_commitment_sha256"], "entropy seal mismatch")
    return seed, load_checked(dest/"exposure-before.json", commitment["exposure_before_sha256"])


def derive(seed, design, before):
    sampling = design["sampling"]
    public, hidden, records = [], {}, []
    for i in INDICES:
        uid = f"dev05-offline-20261206-{i:02d}"
        def coordinates(stage, bounds):
            return {k:uniform(seed,i,stage+":"+k,*limits) for k,limits in bounds.items()}
        target = coordinates("target", sampling["target_limits"])
        adapt, frozen = (coordinates(stage, sampling["initial_limits"]) for stage in ("adaptation","evaluation"))
        public.append({"unit":uid, "programs":sampling["programs"], "adaptation_initial":adapt,
                       "evaluation_initial":frozen})
        hidden[uid] = target
        records.append({"index":i, "unit":uid, "target":target_fingerprint(target), "contexts":groups(adapt,frozen)})
    prior_t, prior_c = hashes(before["prior_targets"]), hashes(before["prior_contexts"])
    reserved_t, reserved_c = hashes(before["reserved_targets"]), hashes(before["reserved_contexts"])
    tt = [r["target"] for r in records]
    cc = [x for r in records for x in r["contexts"]]
    overlaps = {"between_targets":len(tt)-len(set(tt)), "between_contexts":len(cc)-len(set(cc)),
                "prior_targets":len(prior_t.intersection(tt)), "prior_contexts":len(prior_c.intersection(cc)),
                "reserved_targets":len(reserved_t.intersection(tt)), "reserved_contexts":len(reserved_c.intersection(cc))}
    status = "HOLD_OVERLAP_NO_REPLACEMENT" if any(overlaps.values()) else "PREPARED_OFFLINE_ONLY"
    if status == "PREPARED_OFFLINE_ONLY":
        check_group_shape([(r["target"],r["contexts"]) for r in records], prior_t | reserved_t, prior_c | reserved_c)
    # Even a rejected first draw is now exposed to development; do not silently reuse it.
    return {"public-inputs.json":{"schema":SCHEMA, "dispatchable":False,"units":public},
            "owner/hidden-targets.json":hidden,
            "exposure-after.json":{"schema":SCHEMA,"status":status, "drawn_groups":records, "overlap_counts":overlaps,
                "exposed_targets":sorted(prior_t.union(tt)), "exposed_contexts":sorted(prior_c.union(cc)),
                "design_sha256":DESIGN_SHA, "parent_sha256":digest(encoded(before)),
                "reserved_snapshot_sha256":before["public_reserved_snapshot_sha256"]}}


def receipt(pin, bundle):
    after = bundle["exposure-after.json"]
    return {"status":after["status"], "commitment_sha256":pin, "design_sha256":DESIGN_SHA,
            "package_sha256":{p:digest(encoded(v)) for p,v in bundle.items()}, "indices":list(INDICES),
            "overlap_counts":after["overlap_counts"], "cumulative_targets":len(after["exposed_targets"]),
            "cumulative_contexts":len(after["exposed_contexts"]), "redraws":0, "model_calls":0,
            "slots_executed":0, "complete_new_pairs":0, "formal_N":None, "dispatchable":False}


def materialize(dest, pin, refresh_fn=refresh):
    design = inputs()
    seed, before = bound_inputs(dest, pin)
    write_once(dest/"draw-claimed.json", {"commitment_sha256":pin, "indices":list(INDICES)})
    # A failure here consumes the claim without advancing either index.
    try:
        require(refresh_fn() == before, "exposure changed since commitment")
    except Exception as exc:
        write_once(dest/"halt.json", {"status":"HOLD_BEFORE_CANDIDATES", "error":str(exc), "draws":0})
        raise
    bundle = derive(seed, design, before)
    for p,v in bundle.items():
        write_once(dest/p, v)
    result = receipt(pin, bundle)
    write_once(dest/"receipt.json", result)
    return result


def verify(dest, pin):
    design = inputs()
    seed, before = bound_inputs(dest, pin)
    require(json.loads((dest/"draw-claimed.json").read_bytes()) ==
            {"commitment_sha256":pin,"indices":list(INDICES)}, "missing or invalid draw claim")
    result = receipt(pin, derive(seed, design, before))
    for p, h in result["package_sha256"].items():
        load_checked(dest/p, h)
    load_checked(dest/"receipt.json", digest(encoded(result)))
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    sub.add_parser("commit")
    for action in ("materialize","verify"):
        sub.add_parser(action).add_argument("commitment_sha256")
    args = parser.parse_args()
    sys.addaudithook(guard)
    if args.action == "commit":
        print(json.dumps({"commitment_sha256":commit(DEST, refresh()),"draws":0}))
    else:
        result = (verify if args.action == "verify" else materialize)(DEST, args.commitment_sha256)
        print(json.dumps(result, sort_keys=True))
        if result["status"] != "PREPARED_OFFLINE_ONLY":
            raise SystemExit(2)


if __name__ == "__main__":
    main()
