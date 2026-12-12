"""Compare only a historical mechanical fixture, not the interrupted paid unit."""
from contextlib import closing
import gzip
import json
from pathlib import Path
import sqlite3
import tempfile

from audit import HERE, ROOT, SLOT, audit, check, digest
from responsivegpt.application import g6_cloud_contract as contract
from scripts.prepare_g6_holdout import environment_fingerprint, target_fingerprint

RUNS = ROOT / "runs/g6_r4_unit2_reconcile_v1"
OLD = ROOT / "runs/g6_r4_unit2_admission_v1/legacy-bridge-b"
BASE = HERE.with_name("20261129_g6_r4_unit2_admission_v1") / "manifest.json"


def read(path):
    return json.loads(path.read_bytes())


def trajectory(path):
    with gzip.open(path) as stream:
        for r in map(json.loads, stream):
            e = r["execution"]
            yield (r["source_frame"], r["episode_id"], e["risk"], e["outcome"], e["bias_mps2"])


def main():
    check(audit() == read(HERE / "offline.json"), "terminal audit not reproducible")
    check(digest(BASE) == "69ebb4220d6f64b94ecf0ce9e023856d69bbc843331379761fdddf74e788c18d", "old fixture identity")
    old_hashes = read(BASE)["raw"]
    for key, value in old_hashes.items():
        check(digest(ROOT / key) == value, key)
    planfile = SLOT.parent.parent / "development-plan.json"
    plan = contract.validate_plan(planfile)
    unit, = read(planfile.with_name(plan["split"]))["units"]
    index = read(planfile.with_name(plan["exposure_index"]))
    target = read(planfile.with_name(plan["targets"]))["targets_by_unit"][unit["unit_id"]][unit["user_id"]]
    t = target_fingerprint(target)
    c = [environment_fingerprint(k, unit[phase + "_initial"]) for k, phase in
         (("constant","adaptation"),("brake_recover","adaptation"),("pulse","evaluation"))]
    check(t == unit["target_fingerprint"] and c == unit["context_fingerprints"]
          and t not in index["target_fingerprints"] + index["holdout_target_fingerprints"]
          and set(c).isdisjoint(index["context_fingerprints"] + index["holdout_context_fingerprints"]),
          "pre-draw exclusions mismatch")
    new = RUNS / "legacy-bridge-b"
    check(read(new / "negative-controls.json") == read(OLD / "negative-controls.json"), "entry refusals")
    results = {}
    for slot in plan["slots"]:
        arm = slot["arm"]
        a, b = OLD / arm, new / arm
        def pair(name):
            check(str((a / name).relative_to(ROOT)) in old_hashes, "unbound fixture file")
            return a / name, b / name
        x, y = map(lambda p:list(trajectory(p)), pair("trajectory.jsonl.gz"))
        check(len(x) == 900 and x == y, arm + ": physics/actions")
        x, y = map(read, pair("g6-development-result.json"))
        check(x["frozen_evaluation"] == y["frozen_evaluation"], arm + ": score")
        x, y = map(read, pair("summary.json"))
        check(y["technical_complete"] and y["frozen_store_unchanged"] and y["frozen_state_checks"] == 300
              and x["cost"] == y["cost"], arm + ": freeze/usage")
        sent = []
        for role in ("fast","slow"):
            for ev in map(json.loads,(b/f"g6-connection-{role}.jsonl").read_text().splitlines()):
                if ev["phase"] == "observer" and ev["event"] == "enabled":
                    continue
                check(ev["phase"] == "sdk_send" and ev["event"] == "started", arm + ": unexpected transport")
                sent.append((ev["attempt_id"],role))
        with tempfile.TemporaryDirectory() as tmp:
            dbfile = Path(tmp) / "copy.sqlite"
            dbfile.write_bytes(gzip.decompress((b / "requests.sqlite.gz").read_bytes()))
            with closing(sqlite3.connect(dbfile.as_uri() + "?immutable=1",uri=True)) as db:
                attempts = db.execute("SELECT attempt_id,model,context,state FROM attempts").fetchall()
        expected = [(aid, "fast" if ctx == "reactive" else "slow") for aid, model, ctx, _ in attempts if model == "gpt-5.2"]
        check(sorted(sent) == sorted(expected) and all(s == "parsed" for _,_,_,s in attempts), arm + ": sends/ledger")
        results[arm] = dict(matched_frames=900, frozen_checks=300, fixture_chat=len(sent),
                            fixture_local=len(attempts)-len(sent))
    check(len(results) == 5, "missing arm")
    return dict(plan_sha256=digest(planfile), reference_seal=digest(BASE), results=results,
                pre_draw_exclusions_recomputed=True, historical_entry_negative_controls=7,
                fixture_model_calls_external=0, real_pairs=0)


if __name__ == "__main__":
    record = main()
    with (HERE / "engineering.json").open("x") as stream:
        json.dump(record, stream, indent=2)
        stream.write("\n")
    print(json.dumps(record, indent=2))
