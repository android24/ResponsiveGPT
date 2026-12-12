"""Actual one-command supervisor with disposable keys, owned temp books and synthetic peers."""
from contextlib import closing
from functools import partial
import json
from pathlib import Path
import shutil
import sqlite3
from dataclasses import replace

import pytest

from responsivegpt.interface import g6_dev05_operator as op
from tests import test_g6_dev05_batch as harness
from tests.test_g6_dev05_batch_stop import fault_supervisor
from tests.test_g6_dev05_operator import console


@pytest.fixture
def parent(console):
    root = op.RUNS/op.tail.SOURCE
    shutil.copytree(Path(__file__).parent/"fixtures/g6_dev05_stopped_public",root)
    failed = json.loads((root/"batch-status.json").read_bytes())["runs"][0]
    sid = failed["slot_id"]
    with closing(sqlite3.connect(root/op.owner.money.BOOK)) as db:
        db.executescript("CREATE TABLE charges(slot,actual,reserved); CREATE TABLE enrollments(slot);"
                         "CREATE TABLE sdk_roles(slot);")
        db.execute("INSERT INTO charges VALUES(?,?,0)",(sid,failed["metered_nano_usd"]))
        db.execute("INSERT INTO charges VALUES(?,NULL,?)",(sid,failed["reserved_nano_usd"]))
        for table in ("enrollments","sdk_roles"):
            db.execute("INSERT INTO "+table+" VALUES(?)",(sid,))
        db.commit()
    return root


@pytest.mark.parametrize("fault",["terminal","claim","charge","known","overlap","reordered","enrollment"])
def test_exclusions(parent,console,monkeypatch,fault):
    invoke,_,prompts = console
    plan=op.selected_plan()
    sid=plan["slots"][0]["slot_id"]
    if fault=="terminal":
        (parent/"batch-status.json").write_text("{}")
    elif fault=="claim":
        (parent/(sid+".started.json")).touch()
    elif fault in ("charge","known","enrollment"):
        with closing(sqlite3.connect(parent/op.owner.money.BOOK)) as db:
            if fault=="charge":
                db.execute("INSERT INTO charges VALUES(?,1,0)",(sid,))
            elif fault=="known":
                db.execute("UPDATE charges SET actual=actual+1 WHERE actual IS NOT NULL")
            else:
                db.execute("INSERT INTO enrollments VALUES(?)",(sid,))
            db.commit()
    elif fault=="overlap":
        other=op.RUNS/"g6_dev05_conflict"
        other.mkdir()
        (other/"batch-started.json").touch()
        (other/"development-plan.json").write_bytes(op.owner.encode(plan))
    else:
        with pytest.raises(PermissionError):
            op.tail.verify_parent(parent,list(reversed(plan["slots"])))
        return
    monkeypatch.setattr(op,"unlock",lambda *_a,**_k:pytest.fail("signing crossed"))
    assert invoke("run",code=1)["status"]=="STOPPED"
    assert not prompts and not (op.RUNS/op.tail.DEST).exists()


def test_separate_signed_scope(parent,console,monkeypatch):
    invoke,_,_ = console
    plan=op.selected_plan()
    pub=op.public_keys()
    monkeypatch.setattr(op,"saved_password",lambda *_:b"fixture-only")
    a,_=op.issue(op.RUNS/op.tail.DEST,plan,pub,"now",saved=True)
    signer=op.unlock("authority",pub["authority"],saved=True)
    raw=(a.plan.parent/"authorization.json").read_bytes()
    with pytest.raises(PermissionError):
        op.sdk.checked_manifest(replace(a,release_signature=signer.sign(op.live.RELEASE_DOMAIN+raw)),
                                live_key=pub["evaluator"])
    for change in (dict(batch_cap=op.TERMS["batch_cap"]),dict(expires_at=json.loads(a.grant)["expires_at"]+1)):
        g=op.owner.encode(dict(json.loads(a.grant),**change))
        with pytest.raises(PermissionError,match="follow-up scope or funding"):
            op.owner.OwnerSetup(a.plan,g,signer.sign(op.owner.GRANT_DOMAIN+g),
                                authority_key=pub["authority"],grant_sha256=op.owner.digest(g))
    assert "without a final report" in invoke("run",code=1)["reason"]


@pytest.fixture
def completed_nine(parent):
    fixtures = Path(__file__).parent/"fixtures/g6_dev05_nine_public"
    dest = op.RUNS/op.tail.DEST
    dest.mkdir()
    (dest/"development-plan.json").write_bytes(op.owner.encode(json.loads((fixtures/"development-plan.json").read_bytes())))
    shutil.copyfile(fixtures/"batch-status.json", dest/"batch-status.json")
    return dest


def synthetic_batch(run,a,enroll,evaluator):
    source=a.plan.parent/"test-only"
    (source/"owner").mkdir(parents=True)
    raw=op.owner.encode(harness.GOALS)
    (source/"owner/hidden-targets.json").write_bytes(raw)
    (source/"receipt.json").write_bytes(op.owner.encode(dict(package_sha256={
        "owner/hidden-targets.json":op.owner.digest(raw)})))
    with harness.boundary(a):
        return run(a,enroll,evaluator)


@pytest.mark.parametrize("fault",["foreign_history","changed_plan","changed_receipt","missing_receipt","wrong_slot"])
def test_first_slot_exclusions(parent,completed_nine,console,monkeypatch,fault):
    invoke,_,_ = console
    if fault == "wrong_slot":
        with pytest.raises(PermissionError):
            op.tail.FIRST.verify(op.RUNS,op.public_plan()["slots"][1:2])
        return
    if fault == "foreign_history":
        other = op.RUNS/"g6_dev05_foreign"
        other.mkdir()
        (other/"batch-started.json").touch()
        (other/"development-plan.json").write_bytes(op.owner.encode(op.public_plan()))
    elif fault == "missing_receipt":
        (completed_nine/"batch-status.json").unlink()
    else:
        (completed_nine/("development-plan.json" if fault == "changed_plan" else "batch-status.json")).write_text("{}")
    monkeypatch.setattr(op,"unlock",lambda *_a,**_k:pytest.fail("unexpected signing"))
    assert invoke("run","--first-slot",code=1)["status"] == "STOPPED"
    assert not (op.RUNS/op.tail.FIRST.dest).exists()


@pytest.mark.parametrize("lost",[True,False])
def test_first_slot_posthoc(parent,completed_nine,console,monkeypatch,lost):
    invoke,_,prompts = console
    snapshot = {p:p.read_bytes() for folder in (parent,completed_nine) for p in folder.iterdir()}
    sid = "dev05-offline-20261206-01__fixed_profile"
    preview = invoke("check","--first-slot")
    assert preview["selected_slots"] == [sid] and preview["limits"] == op.tail.FIRST.limits
    assert preview["followup"]["starts_at_frame"] == 0 and not preview["followup"]["replaces_original"]
    dest = op.RUNS/op.tail.FIRST.dest
    assert not dest.exists() and not prompts
    assert invoke("run")["completed"] == 9 and not dest.exists()
    monkeypatch.setattr(op,"saved_password",lambda *_:b"fixture-only")
    monkeypatch.setattr(op.batch,"run_with_owner",partial(synthetic_batch,op.batch.run_with_owner))
    monkeypatch.setattr(op.batch,"_supervisor_entry",partial(fault_supervisor,fault="lost_fixed") if lost else harness.supervisor)
    result = invoke("run","--first-slot",tty=False,code=int(lost))
    grant = json.loads((dest/"grant.json").read_bytes())
    assert grant["slot_cap"] == grant["unit_cap"] == grant["batch_cap"] == 18_560_000_000
    assert grant["expires_at"]-grant["not_before"] == 1800
    report = json.loads((dest/"batch-status.json").read_bytes())
    row, = report["runs"]
    assert row["slot_id"] == sid and not report["formal_result"] and report["followup"] == op.tail.first_provenance()
    if lost:
        assert row["status"] == "FAILED" and row["unsettled"] == 1
    else:
        assert result["slots"] == 1 and row["technical_review"]["technical_pass"]
        assert (row["source_frames"],row["frozen_checks"]) == (900,300)
    monkeypatch.setattr(op,"unlock",lambda *_a,**_k:pytest.fail("second invocation touched keys"))
    again = invoke("run","--first-slot",tty=False,code=2 if lost else 0)
    assert not again["started"] and again["slots"] == 1 and again["completed"] == int(not lost)
    assert invoke("run")["completed"] == 9
    assert all(p.read_bytes()==raw for p,raw in snapshot.items()) and not prompts


def test_first_release_and_interrupted_issue(completed_nine,console,monkeypatch):
    invoke,_,_ = console
    pub = op.public_keys()
    monkeypatch.setattr(op,"saved_password",lambda *_:b"fixture-only")
    dest = op.RUNS/op.tail.FIRST.dest
    a,_ = op.issue(dest,op.selected_plan(first_slot=True),pub,"now",saved=True)
    signer = op.unlock("authority",pub["authority"],saved=True)
    raw = (dest/"authorization.json").read_bytes()
    for domain in (op.live.RELEASE_DOMAIN, op.tail.NINE.domain):
        with pytest.raises(PermissionError):
            op.sdk.checked_manifest(replace(a,release_signature=signer.sign(domain+raw)),live_key=pub["evaluator"])
    changed = op.owner.encode(dict(json.loads(a.grant),batch_cap=op.tail.NINE.cap))
    with pytest.raises(PermissionError,match="follow-up scope or funding"):
        op.owner.OwnerSetup(a.plan,changed,signer.sign(op.owner.GRANT_DOMAIN+changed),
                            authority_key=pub["authority"],grant_sha256=op.owner.digest(changed))
    assert "without a final report" in invoke("run","--first-slot",code=1)["reason"]
    assert not (dest/"runs").exists()


@pytest.mark.parametrize("lost",[True,False])
def test_serial_tail(parent,console,monkeypatch,lost,record_property):
    invoke,_,prompts=console
    snapshot={p.name:p.read_bytes() for p in parent.iterdir()}
    preview=invoke("check")
    selected=preview["selected_slots"]
    assert selected==[r["slot_id"] for r in json.loads(snapshot["batch-status.json"])["runs"][1:]]
    assert preview["limits"]==op.tail.LIMITS and preview["batch_cap_nano_usd"]==166_970_000_000
    monkeypatch.setattr(op,"saved_password",lambda *_:b"fixture-only")
    monkeypatch.setattr(op.batch,"run_with_owner",partial(synthetic_batch,op.batch.run_with_owner))
    monkeypatch.setattr(op.batch,"_supervisor_entry",partial(fault_supervisor,fault="lost") if lost else harness.supervisor)
    result=invoke("run",tty=False,code=int(lost))
    dest=op.RUNS/op.tail.DEST
    grant=json.loads((dest/"grant.json").read_bytes())
    assert grant["expires_at"]-grant["not_before"]==16200 and grant["batch_cap"]==166_970_000_000
    report=json.loads((dest/"batch-status.json").read_bytes())
    assert report["followup"]==op.tail.provenance() and not report["formal_result"]
    assert [r["slot_id"] for r in report["runs"]]==selected and not prompts
    expected=["FAILED"]+["NOT_STARTED_BATCH_STOP"]*8 if lost else ["COMPLETED"]*9
    assert [r["status"] for r in report["runs"]]==expected
    if lost:
        assert report["runs"][0]["unsettled"]==1
    else:
        assert result["slots"]==9 and all(r["source_frames"]==900 and r["frozen_checks"]==300
              and r["technical_review"]["technical_pass"] for r in report["runs"])
    assert not (dest/"runs"/json.loads(snapshot["batch-status.json"])["runs"][0]["slot_id"]).exists()
    monkeypatch.setattr(op,"unlock",lambda *_a,**_kw:pytest.fail("second invocation touched keys"))
    again=invoke("run",tty=False,code=2 if lost else 0)
    assert again["completed"]==(0 if lost else 9) and not again["started"]
    assert {p.name:p.read_bytes() for p in parent.iterdir()}==snapshot
    record_property("simulated_batch",json.dumps(report,sort_keys=True))
