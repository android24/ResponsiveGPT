"""Reassess only the scope of the existing DEV-01/02/03 evidence; never admit a plan."""
import ast
import json
from pathlib import Path
import runpy
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path[:0] = [str(ROOT), str(ROOT/"src")]
from responsivegpt.application import g6_cloud_contract
from scripts.audit_g6_development_exposure import guard
from scripts.audit_g6_dev04_criteria import require, sealed
from tests.test_g6_qualified_report import cal, invoke


def check():
    verify = ROOT / "docs/verification"
    subject = "src/responsivegpt/interface/g6_cloud_development.py"
    new = "b5098c455cc41bc18707b5476d6aff6645b8c43769c8043c28b2e285b5476d29"
    old = "2db4e4f6647e0aa0a77f696352bb5d15a9230a0795b0b4f0db09ec32ebc75479"
    archive = {subject:HERE/"supervisor-before.py.txt",
               "tests/test_g6_dev05_ten_slot_readiness.py":HERE/"probe-before.py.txt"}
    manifest = sealed("docs/verification/20261206_g6_dev05_ten_slot_readiness_v1/SHA256SUMS",
                      "48a82a464d459396745e5f8ffd3923b6661ae98c6553e4baac5f1935c801869c")
    for line in manifest.decode().splitlines():
        digest, name = line.split("  ", 1)
        sealed(archive.get(name, name), digest)

    review_path = "docs/verification/20261205_g6_fixture_admission_v1/review.json"
    before = json.loads(sealed(review_path, "13060409f1502ab4115028cf610cbb10bf04c803187a789bdaef899f8fb73394"))
    fixture = ROOT/"runs/g6_public_fixture_admission_v1"
    plan = json.loads(sealed(fixture/"development-plan.json", before["plan_sha256"]))
    sources = g6_cloud_contract.source_hashes()
    require(plan["source_sha256"][subject] == old and sources[subject] == new and
            sources == dict(plan["source_sha256"], **{subject:new}), "unexpected source-inventory delta")
    # Compare definitions without line numbers: only the two supervisor entries
    # and their new terminal time check may differ.
    def definitions(code):
        return {n.name:ast.dump(n) for n in ast.parse(code).body if isinstance(n, (ast.FunctionDef,ast.ClassDef))}
    original = definitions(sealed(archive[subject], old))
    live = definitions(sealed(subject, new))
    changed = {k for k in set(original)|set(live) if original.get(k) != live.get(k)}
    require(changed == {"record_wall_stop","execute_batch","execute_ready_batch"}, "unexpected function delta")
    review = runpy.run_path(str(verify/"20261205_g6_fixture_admission_v1/review.py"))
    require(review["inventory"](fixture) == before["raw_inventory"], "historical five-arm raw data drift")
    try:
        review["review"]()
    except ValueError as exc:
        require(str(exc) == "R4 implementation changed; review a new contract version", "unexpected rejection")
    else:
        raise ValueError("historical fixture accepted changed implementation")

    orig = json.loads(sealed("docs/verification/20261205_g6_dev03_qualified_report_v2/review.json",
                             "d56c2b498f95a6b5c2f41e5c0180260401fbb88a9f0da6064984fb8e2ddb7259"))
    roots = {"write_eight":cal.WRITE,"public_five":fixture/"runs","real_pair_0002":cal.PAIR/"runs"}
    windows = 0
    for group, slots in orig["historical"].items():
        for sid, reference in slots.items():
            score = invoke("slot", roots[group]/sid)
            require(score["status"] == "observed" and score["input_sha256"] == reference["input_sha256"]
                    and score["preference_loss"] == reference["preference_loss"] and
                    [w["preference_loss"] for w in score["windows"]] == reference["windows"], "score drift: "+sid)
            windows += len(score["windows"])
    require(windows == 30, "missing windows")
    return dict(historical_fairness_raw=before["raw_inventory"], changed_supervisor_functions=sorted(changed),
                old_fixture_admitted_on_new_source=False, unchanged_sealed_score_windows=windows,
                new_method_qualification=False, new_research_slots=0, scientific_support="NOT_EVALUATED")


if __name__ == "__main__":
    sys.addaudithook(guard)
    print(json.dumps(check(), indent=2, sort_keys=True, allow_nan=False))
