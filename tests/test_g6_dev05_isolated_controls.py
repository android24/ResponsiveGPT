"""Four controls only. The full arm comes exclusively from the sealed earlier run."""
from functools import partial
import json
import time

import pytest

from scripts.g6_dev05_isolated_loop import supervise
from tests.test_g6_dev05_isolated_loop import worker
from tests.test_g6_dev05_launcher_handoff import kit, template
from tests.test_g6_dev05_owner_setup import batch as synthetic_batch
from tests.test_g6_dev05_research_evaluator import assert_private_absent, ev, substitute_units

ARMS = ("fixed_profile", "full_history_direct", "transparent_update", "respond_pattern_plus_transparent")
UNIT = "dev05-offline-20261206-01"


@pytest.fixture
def batch(synthetic_batch):
    path, grant, authority, signer = synthetic_batch
    # Set the test-only four-slot clock before issuing any synthetic signatures.
    return path, dict(grant, expires_at=grant["not_before"]+185), authority, signer


def test_serial_controls(kit, batch, monkeypatch):
    setup, _, anchors = kit
    monkeypatch.setattr(ev, "sealed_units", substitute_units)
    slots = [UNIT+"__"+arm for arm in ARMS]
    status = supervise(anchors, slots, partial(worker, fault=None), batch[2].sign,
                       deadline=time.monotonic()+175)
    assert [r["slot"] for r in status["rows"]] == slots
    assert status["research_slots"] == status["external_requests"] == 0
    for row in status["rows"]:
        assert row["status"] == "COMPLETED"
        root = setup.batch/"runs"/row["slot"]
        assert not (root/"evaluation").exists() and not (root/"candidate-binding.json").exists()
        assert_private_absent((root/"provider_calls.jsonl").read_bytes())
        assert_private_absent((root/"config.json").read_bytes())
        assert json.loads((root/"frame-workers.json").read_bytes())["reaped"]
