"""Carry forward only the disclosed DEV-01/02/03 engineering claims."""
import json
from pathlib import Path
import runpy
import sys

from scripts import audit_g6_dev05_arm_bindings as r
from scripts.audit_g6_dev04_criteria import sealed
from scripts.g6_dev05_offline_binding import SOURCE
from tests.g6_dev05_native_factory_fixture import guard
from tests.test_g6_qualified_report import cal

HERE = Path(__file__).resolve().parent


def review():
    sources = r.native.source_hashes()
    archived = dict(sources)
    added = "src/responsivegpt/application/g6_native_routing.py"
    archived.pop(added)
    prior = sealed("docs/verification/20261206_g6_dev05_native_admission_diff_v1/SHA256SUMS",
                   "7edbd701dcaad1c5a0cf8f57da11ed356c232c055a947979530cdee206e1807e")
    changed = []
    for line in prior.decode().splitlines():
        digest, name = line.split("  ", 1)
        backup = HERE/"before"/(Path(name).name+".txt")
        if backup.exists():
            sealed(backup, digest)
            r.require(sources[name] != digest, "expected a changed native entry")
            archived[name] = digest
            changed.append(name)
        else:
            sealed(name, digest)
    r.require(len(changed) == 3 and r.prepared.identity(archived) == SOURCE, "unreviewed source delta")
    before = r.load("docs/verification/20261205_g6_fixture_admission_v1/review.json",
                    "13060409f1502ab4115028cf610cbb10bf04c803187a789bdaef899f8fb73394")
    raw = runpy.run_path(str(r.ROOT/r.FOLDER/"review.py"))["inventory"](r.FIXTURE)
    r.require(raw == before["raw_inventory"], "historical five-arm runs changed")
    try:
        r.native.validate_plan(r.FIXTURE/"development-plan.json")
    except PermissionError as err:
        r.require(str(err) == "Development source identity drift", "unexpected rejection")
    else:
        raise ValueError("historical plan accepted new source")
    score_ref = r.load("docs/verification/20261205_g6_dev03_qualified_report_v2/review.json",
                       "d56c2b498f95a6b5c2f41e5c0180260401fbb88a9f0da6064984fb8e2ddb7259")
    roots = dict(write_eight=cal.WRITE, public_five=r.FIXTURE/"runs", real_pair_0002=cal.PAIR/"runs")
    count = 0
    for group, slots in score_ref["historical"].items():
        for sid, ref in slots.items():
            score = r.frozen.slot_report(roots[group]/sid, ref["input_sha256"])
            r.require(score["status"] == "observed" and score["preference_loss"] == ref["preference_loss"]
                      and [w["preference_loss"] for w in score["windows"]] == ref["windows"], "score drift")
            count += len(score["windows"])
    receipt = r.load(r.prepared.BASE+"receipt.json", r.prepared.RECEIPT)
    exposure = r.load(r.prepared.BASE+"exposure-after.json", receipt["package_sha256"]["exposure-after.json"])
    r.require(count == 30 and len(exposure["exposed_targets"]) == receipt["cumulative_targets"] == 57
              and len(exposure["exposed_contexts"]) == receipt["cumulative_contexts"] == 163,
              "development exposure or window count drift")
    return dict(prior_source=SOURCE, current_source=r.prepared.identity(sources), changed=sorted(changed),
                added=added, historical_fixture=raw, unchanged_windows=count, original_plan_stale=True,
                cumulative_targets=57, cumulative_contexts=163, fresh_research_runs=0)


if __name__ == "__main__":
    sys.addaudithook(guard)
    print(json.dumps(review(), indent=2, sort_keys=True))
