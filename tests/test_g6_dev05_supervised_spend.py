from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import json
import sqlite3
import time

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
import pytest

from scripts import g6_dev05_disconnected_ports as ports, g6_dev05_sdk_supervisor as sdk_probe
from scripts import g6_dev05_supervised_spend as spend
from tests.test_g6_sdk_supervisor import probe
from tests.test_g6_dev05_owner_setup import batch, template

owner = spend.owner


def issue(setup, signer, a, test_authority):
    root = setup.batch/"runs"/ports.SID
    end = time.monotonic()+20
    while not (root/"ready-to-enroll.json").is_file():
        if time.monotonic()>end:
            raise TimeoutError("native slot did not stage")
        time.sleep(.02)
    kw = dict(authorization_sha256=a.release_sha256)
    msg = setup.enrollment(ports.SID,a.policy_sha256,**kw)
    signed = signer.sign(msg)
    key = Ed25519PrivateKey.generate()
    public = key.public_key().public_bytes_raw()
    refs = ports.match.SDKReferences((setup.batch/"authorization.json").read_bytes(),
        (setup.batch/owner.money.POLICY).read_bytes(),msg.removeprefix(owner.receipt.DOMAIN),signed)
    identity = ports.match.evaluator_message(a,root,refs,evaluator_key=public)
    owner.new_file(setup.batch/"test-fast-proof.json",owner.encode(dict(key=public.hex(),
        proof=key.sign(identity).hex(),permit=test_authority.sign(ports.permit_message(identity,"fast")).hex())))
    setup.enrollment(ports.SID,a.policy_sha256,signature=signed,**kw)


@pytest.fixture
def stopped(probe,batch,monkeypatch):
    setup,signer,p = probe
    # Substitute only the local transport worker. Scheduler, native leases, reserve, journal,
    # process exit, ledger summary and stop decisions remain their real implementations.
    monkeypatch.setattr(sdk_probe,"WORKER","tests.g6_lost_reply_worker")
    with ThreadPoolExecutor(1) as pool:
        issuing = pool.submit(issue,setup,signer,p.anchors,batch[2])
        rc = spend.supervise(p,{"fixture_awake":True})
        issuing.result()
    assert rc == 2
    report = json.loads((setup.batch/spend.REPORT).read_bytes())
    assert report["status"]=="UNRESOLVED_RESERVATION_RETAINED",report
    return setup,p,report


def test_ambiguous_charge_cannot_refund_or_restart(stopped):
    setup,p,report = stopped
    root = setup.batch/"runs"/ports.SID
    [hit] = [json.loads(line) for line in (root/"local-receiver.jsonl").read_text().splitlines()]
    for k in ("attempt_id","wire_sha256","run_id","identity_hash","reserved_test_nano_usd","reserved_tokens","actual_test_nano_usd"):
        assert report[k]==hit[k]
    assert hit["identity_receipt"]["run_id"]==report["run_id"] and not hit["identity_receipt"]["dispatchable"]
    assert report["later_slots_not_started"]==9 and report["dispatch_events"]==1 and report["can_retry"] is False
    files=[root/"local-receiver.jsonl",setup.batch/spend.REPORT,setup.batch/"batch-status.json"]
    before=[x.read_bytes() for x in files]
    with pytest.raises(PermissionError,match="no replay"):
        spend.supervise(p,{"fixture_awake":True})
    with pytest.raises(PermissionError,match="stopped supervisor book"):
        p.schedule(p.anchors.plan,setup.batch/"authorization.json",fresh=True)
    assert before==[x.read_bytes() for x in files] and spend.reconcile_first_loss(p)==report


@pytest.mark.parametrize("corrupt",["actual_zero","wrong_hold","duplicate_dispatch","foreign_owner","later_started"])
def test_inconsistent_evidence_never_confirms_stop(stopped,corrupt):
    setup,p,_ = stopped  # Independent disposable run, never modify archived evidence.
    dbpath = setup.batch/owner.money.BOOK
    if corrupt=="later_started":
        (setup.batch/(list(setup.roster)[1]+".started.json")).touch()
    else:
        if corrupt in ("duplicate_dispatch","foreign_owner"):
            dbpath = setup.batch/"runs"/ports.SID/"requests.sqlite"
        sql = {"actual_zero":"UPDATE charges SET actual=0", "wrong_hold":"UPDATE charges SET reserved=reserved-1",
               "duplicate_dispatch":"""INSERT INTO events(attempt_id,state,detail,occurred_at)
                   SELECT attempt_id,state,detail,occurred_at FROM events WHERE state='dispatch_started'""",
               "foreign_owner":"UPDATE owner SET run_id='other'"}
        with closing(sqlite3.connect(dbpath)) as db:
            db.execute(sql[corrupt])
            db.commit()
    with pytest.raises(PermissionError):
        spend.reconcile_first_loss(p)


def test_no_worker_evidence_stays_unverified(probe,monkeypatch):
    setup,_,p = probe
    monkeypatch.setattr(spend.native,"execute_ready_batch",lambda *args,**kwargs: 2)
    assert spend.supervise(p,{"fixture_awake":True})==2
    record=json.loads((setup.batch/spend.REPORT).read_bytes())
    assert record["status"]=="STOP_ACCOUNTING_NOT_VERIFIED" and record["can_retry"] is False
    assert "actual_test_nano_usd" not in record and "reserved_test_nano_usd" not in record
