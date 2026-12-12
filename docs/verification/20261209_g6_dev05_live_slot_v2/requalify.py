"""Replay only disclosed historical evidence. Not a new G6 research trial."""
import json
from pathlib import Path
import tarfile

from scripts import audit_g6_dev05_arm_bindings as audit
from scripts import report_g6_dev05_five_isolated as five
from scripts import check_g6_dev05_ten_slot_readiness as draw
from scripts.audit_g6_dev04_criteria import sealed
from tests.test_g6_qualified_report import cal


def test_dev01_disclosed_five_arms(tmp_path):
    base = Path("docs/verification/20261207_g6_dev05_five_isolated_v1")
    archive = base/"raw/public-five.tar.gz"
    sealed(archive, "f57e30483850703f6c35e32bedad1e2958e5e54e08502a267b76a88d309f6788")
    with tarfile.open(archive) as handle:
        handle.extractall(tmp_path, filter="data")
    result = five.report(tmp_path)
    assert result["source_frames"] == 4500 and len(result["rows"]) == 5
    assert result == json.loads((base/"matrix.json").read_bytes())


def test_dev02_public_exclusion_sets():
    receipt = audit.load(draw.BASE+"receipt.json", draw.RECEIPT)
    exposure = audit.load(draw.BASE+"exposure-after.json", receipt["package_sha256"]["exposure-after.json"])
    from scripts.check_g6_dev05_pilot_design import INPUTS
    from scripts.audit_g6_development_exposure import hashes
    public = audit.load(*INPUTS["public_snapshot"])["snapshot"]
    for name, count in (("targets",57),("contexts",163)):
        seen = set(exposure["exposed_"+name])
        assert len(seen) == count and seen.isdisjoint(hashes(public["reserved_"+name]))
    assert not any(receipt["overlap_counts"].values())


def test_dev03_replay_pinned_scores():
    ref = audit.load("docs/verification/20261205_g6_dev03_qualified_report_v2/review.json",
                     "d56c2b498f95a6b5c2f41e5c0180260401fbb88a9f0da6064984fb8e2ddb7259")
    roots = dict(write_eight=cal.WRITE,public_five=audit.FIXTURE/"runs",real_pair_0002=cal.PAIR/"runs")
    slots = windows = frames = 0
    for group, rows in ref["historical"].items():
        for sid, expected in rows.items():
            score = audit.frozen.slot_report(roots[group]/sid, expected["input_sha256"])
            assert score["status"] == "observed" and score["preference_loss"] == expected["preference_loss"]
            assert [w["preference_loss"] for w in score["windows"]] == expected["windows"]
            slots += 1
            windows += len(score["windows"])
            frames += sum(w["eligible_frames"] for w in score["windows"])
    assert (slots,windows,frames) == (15,30,1800)
