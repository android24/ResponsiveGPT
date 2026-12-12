"""Destructive failure injections are confined to pytest's ephemeral fixture batch."""
from contextlib import closing
from functools import partial
import json
import os
import sqlite3
from unittest.mock import patch

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
import pytest

from tests import test_g6_dev05_batch as harness
from tests.test_g6_dev05_live import batch, template, owner, prepare

api = harness.batch_api


class LostReply(harness.Socket):
    def recv(self, size):
        assert self.request.startswith(b"POST ")
        raise TimeoutError("synthetic lost response")


def lost_reply(a, key, sid, *args, arm):
    from tests.test_g6_dev05_batch import pupil
    if sid.endswith("__"+arm):
        with patch.object(harness,"Socket",LostReply):
            pupil(a,key,sid,*args)
    else:
        pupil(a,key,sid,*args)


def evaluator_crash(*_):
    os._exit(44)


def fault_supervisor(a,key,pipe,*,fault):
    original = api.live.reconcile_slot
    receive = api._Watch.receive
    def corrupt(access,root):
        with closing(sqlite3.connect(root.parent.parent/owner.money.BOOK)) as db:
            db.execute("UPDATE charges SET actual=actual-1 WHERE attempt=(SELECT min(attempt) FROM charges)")
            db.commit()
        return original(access,root)
    def expire(watch,*args):
        watch.deadline = api.sdk.wall_seconds()-1
        return receive(watch,*args)
    target, name, replacement = {
        "lost": (harness,"pupil",partial(lost_reply,arm="full_history_direct")),
        "lost_fixed": (harness,"pupil",partial(lost_reply,arm="fixed_profile")),
        "deadline": (api._Watch,"receive",expire),
        "evaluator": (harness,"peer",evaluator_crash),
        "amount": (api.live,"reconcile_slot",corrupt),
    }[fault]
    with patch.object(target,name,replacement):
        harness.supervisor(a,key,pipe)


@pytest.mark.parametrize("fault", ["deadline","evaluator","lost","amount"])
def test_stop_and_no_resume(batch,tmp_path,record_property,fault):
    signer = Ed25519PrivateKey.generate()
    setup,a = prepare(batch,signer.public_key().public_bytes_raw())
    folder = tmp_path/"test-only"
    (folder/"owner").mkdir(parents=True)
    raw = owner.encode(harness.GOALS)
    (folder/"owner/hidden-targets.json").write_bytes(raw)
    (folder/"receipt.json").write_bytes(owner.encode(dict(package_sha256={"owner/hidden-targets.json":owner.digest(raw)})))
    with harness.boundary(a), patch.object(api,"_supervisor_entry",partial(fault_supervisor,fault=fault)):
        with pytest.raises((EOFError, PermissionError, ConnectionError)):
            api.run_with_owner(a,batch[3],signer)
        with pytest.raises(PermissionError,match="used batch"):
            api.run_with_owner(a,batch[3],signer)
    report = json.loads((tmp_path/"batch-status.json").read_bytes())
    assert report["status"] == "STOPPED" and not report["retry_allowed"]
    n = 1 if fault=="lost" else 0
    rows = report["runs"]
    assert [r["status"] for r in rows] == ["COMPLETED"]*n + ["FAILED"] + ["NOT_STARTED_BATCH_STOP"]*(9-n)
    assert not any((tmp_path/"runs"/r["slot_id"]).exists() for r in rows[n+1:])
    failed = rows[n]
    if fault=="lost":
        assert failed["unsettled"] == 1 and failed["reserved_nano_usd"] > 0
        assert failed["cost"]["unresolved_requests"] == 1
        assert failed["cost"]["cloud_reserved_tokens"] == failed["cost"]["reserved_tokens"] > 0
        assert failed["cost"]["cloud_known_tokens"] == 0 and failed["cost"]["local_known_tokens"] > 0
        assert failed["metered_nano_usd"] == 0
    elif fault=="amount":
        assert failed["metered_nano_usd"] > 0 and failed["unsettled"] == 0
        assert report["error_type"] == "MoneyHold"
    else:
        assert failed["cost"]["attempts"] == failed["unsettled"] == 0
        if fault=="deadline":
            assert report["error_type"] == "TimeoutError"
    record_property("failure",json.dumps(report,sort_keys=True))


@pytest.mark.parametrize("fault", ["grant","stale","prior_hold","no_key","roster","release"])
def test_refusal_before_readiness_or_claim(batch,tmp_path,monkeypatch,fault):
    from dataclasses import replace
    key = Ed25519PrivateKey.generate().public_key().public_bytes_raw()
    setup,a = prepare(batch,key)
    monkeypatch.setattr(api.native,"hold_awake",lambda:pytest.fail("host guard crossed"))
    monkeypatch.setattr(api.native,"check_readiness",lambda _:pytest.fail("preflight crossed"))
    with harness.boundary(a):
        if fault=="grant":
            a = replace(a,release_signature=a.grant_signature)
        elif fault=="stale":
            monkeypatch.setattr(api.time,"time",lambda:setup.g["expires_at"])
        elif fault=="prior_hold":
            with closing(sqlite3.connect(tmp_path/owner.money.BOOK)) as db:
                db.execute("UPDATE owner SET stop='prior hold'")
                db.commit()
        elif fault=="no_key":
            key = None
        elif fault=="roster":
            api.live.public_catalog().popitem()
        elif fault=="release":
            (tmp_path/"authorization.json").write_bytes(b"{}")
        with pytest.raises(PermissionError):
            api.supervise(a,key,None)
    assert not any((tmp_path/n).exists() for n in ("batch-started.json","batch-status.json","runs"))
