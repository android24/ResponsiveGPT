"""Read-only counterexamples; never execute the five native arms in these tests."""
import pytest

from scripts import report_g6_dev05_isolated_controls as audit


def test_archive_replays_exact_matrix():
    assert audit.report()==audit.read(audit.NEW,"matrix.json")


@pytest.mark.parametrize("fault", ["other_arm", "other_run", "missing", "wrong_digest"])
def test_reused_full_cannot_fill_another_slot(fault):
    root = audit.OLD/"raw/full"
    slots = {s["arm"]:s for _,_,s in audit.ev.native.inputs() if s["unit_id"]==audit.UNIT}
    row, = audit.read(root,"isolated-status.json")["rows"]
    if fault=="other_run":
        row["run_id"]="0"*32
    elif fault=="missing":
        row["status"]="NOT_STARTED_BATCH_STOP"
    elif fault=="wrong_digest":
        row["export_digest"]="0"*64
    arm = "fixed_profile" if fault=="other_arm" else "full"
    with pytest.raises(ValueError, match="foreign arm|foreign batch"):
        audit.signed_run(root,audit.OLD/"raw/evaluator",slots[arm],row)
