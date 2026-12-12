"""Scheduling only: advance a clock, never create a learner, evaluator or model."""
from contextlib import contextmanager
import json
import os

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
import pytest

from tests.test_g6_dev05_batch import batch_api as api, boundary
from tests.test_g6_dev05_live import batch, template, prepare


@pytest.mark.parametrize("fault", ["readiness","slot","unit","expiry","power","status"])
def test_overhead_and_first_stop(batch, tmp_path, monkeypatch, fault):
    key = Ed25519PrivateKey.generate().public_key().public_bytes_raw()
    if fault == "expiry":
        batch[1]["not_before"] -= 17795
    setup, a = prepare(batch,key)
    clock = 100.
    deadlines = []
    status = tmp_path/"batch-status.json"

    @contextmanager
    def guard():
        nonlocal clock
        clock += 100
        yield dict(caffeinate_pid=os.getpid(), assertions=["PreventSystemSleep","PreventUserIdleSystemSleep"],
                   initial_sleep_offset_s=0,initial_power=dict(source="AC Power",battery_percent=80,minimum_battery_percent=20))

    def preflight(plan):
        nonlocal clock
        clock += 1800 if fault == "readiness" else 10
        if fault == "power":
            raise RuntimeError("synthetic host failure")
        if fault == "status":
            status.write_text("{}")

    def clock_step(a,key,signer,sid,bp,sp,watch):
        nonlocal clock
        deadlines.append(watch.deadline)
        assert sid == list(setup.roster)[len(deadlines)-1]
        clock += 1789 if fault == "unit" else 1790
        return {}

    monkeypatch.setattr(api.sdk,"wall_seconds",lambda:clock)
    monkeypatch.setattr(api.native,"hold_awake",guard)
    monkeypatch.setattr(api.native,"verify_awake",lambda _:None)
    monkeypatch.setattr(api.native,"check_readiness",preflight)
    monkeypatch.setattr(api,"_one",clock_step)
    reason = {"power":RuntimeError,"status":PermissionError}.get(fault,TimeoutError)
    with boundary(a), pytest.raises(reason):
        api.supervise(a,key,None)
    report = json.loads(status.read_bytes())
    rows = report["runs"]
    assert report["status"] == "STOPPED" and not report["retry_allowed"]
    if fault == "unit":
        assert deadlines == [2000.,3799.,5598.,7397.,9100.]
        assert rows[4]["status"] == "FAILED" and all(r["status"] == "NOT_STARTED_BATCH_STOP" for r in rows[5:])
    elif fault in ("slot","expiry"):
        assert len(deadlines) == 1 and rows[0]["status"] == "FAILED"
        if fault == "expiry":
            assert 210 < deadlines[0] <= 300
        else:
            assert deadlines[0] == 2000.
    else:
        assert deadlines == [] and all(r["status"]=="NOT_STARTED_BATCH_STOP" for r in rows)
    assert not list((tmp_path/"runs").iterdir())
