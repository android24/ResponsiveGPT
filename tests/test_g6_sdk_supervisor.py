from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import replace
import json
import os
import sqlite3
import subprocess
from threading import Event
import time

import pytest

from responsivegpt.interface import g6_cloud_development as native
from scripts import g6_dev05_sdk_supervisor as sup, provision_g6_dev05_money as owner
from tests.test_g6_dev05_owner_setup import batch, template
from tests.test_g6_sdk_release import probe_inputs


@pytest.fixture
def probe(batch,monkeypatch):
    path,grant,key,signer=batch
    grant["expires_at"]=int(time.time())+120
    setup,a=probe_inputs(batch)
    def power(protection):
        assert protection=={"fixture_awake":True}
    monkeypatch.setattr(native,"verify_awake",power)
    return setup, signer, sup.SDKProbe(a,key.sign(sup.message(a)))


def execute(probe):
    a=probe.anchors
    return native.execute_ready_batch(a.plan,a.plan.with_name("authorization.json"),None,{},{"fixture_awake":True},
                                      sdk_probe=probe)


def test_wrong_supervisor_signature_precedes_batch_claim(probe):
    setup,_,access=probe
    with pytest.raises(PermissionError):
        execute(replace(access,endorsement=access.anchors.release_signature))
    assert not (setup.batch/"batch-started.json").exists()
    assert not (setup.batch/"runs").exists()


@pytest.mark.parametrize("fault",[None,"bad_second_signature","bad_second_settlement","watchdog_second"])
def test_native_supervisor_sequential_stage_stop_and_replay(probe,fault,monkeypatch):
    setup,signer,access=probe
    a=access.anchors
    ids=list(setup.roster)
    staged=Event()
    wait=native.wait_for_slot
    def supervised_wait(process,deadline,protection,command):
        if command[-1]==ids[1] and fault=="watchdog_second":
            assert staged.wait(10)
            raise subprocess.TimeoutExpired(command,0)
        result=wait(process,deadline,protection,command)
        if command[-1]==ids[1] and fault=="bad_second_settlement":
            assert result==0
            with closing(sqlite3.connect(setup.batch/owner.money.BOOK)) as db:
                db.execute("UPDATE charges SET actual=actual+1 WHERE slot=?", (ids[1],))
                db.commit()
        return result
    monkeypatch.setattr(native,"wait_for_slot",supervised_wait)
    def issue():
        for i,sid in enumerate(ids):
            folder=setup.batch/"runs"/sid
            until=time.monotonic()+18
            while not (folder/"ready-to-enroll.json").is_file():
                state=setup.batch/"batch-status.json"
                if state.exists():
                    rows=json.loads(state.read_bytes())["runs"]
                    assert all(r["status"] in ("NOT_STARTED","STARTED_WITHOUT_FINAL_STATUS","COMPLETED") for r in rows), rows
                if time.monotonic()>until: raise TimeoutError("no staged native slot: "+sid)
                time.sleep(.025)
            status=json.loads((setup.batch/"batch-status.json").read_bytes())["runs"]
            assert [r["status"] for r in status]==["COMPLETED"]*i+["STARTED_WITHOUT_FINAL_STATUS"]+["NOT_STARTED"]*(9-i)
            if fault=="watchdog_second" and i==1:
                staged.set()
                return
            if fault=="bad_second_signature" and i==1:
                owner.new_file(folder/owner.receipt.SIGNATURE,b"invalid")
                return
            kw=dict(authorization_sha256=a.release_sha256)
            msg=setup.enrollment(sid,a.policy_sha256,**kw)
            setup.enrollment(sid,a.policy_sha256,signature=signer.sign(msg),**kw)
            if fault=="bad_second_settlement" and i==1: return
    with ThreadPoolExecutor(1) as pool:
        signing=pool.submit(issue)
        rc=execute(access)
        signing.result()
    report=json.loads((setup.batch/"batch-status.json").read_bytes())
    rows=report["runs"]
    assert report["execution_kind"]=="OFFLINE_SDK_PROBE" and report["research_slots"]==report["external_requests"]==0
    assert [r["slot_id"] for r in rows]==ids
    assert rc==(2 if fault else 0),rows
    expected={"bad_second_signature":"FAILED","bad_second_settlement":"INTERRUPTED_OR_LAUNCH_FAILED",
              "watchdog_second":"INTERRUPTED_WALL_LIMIT"}
    assert [r["status"] for r in rows]==(["COMPLETED",expected[fault]]+["NOT_STARTED_BATCH_STOP"]*8 if fault else ["COMPLETED"]*10)
    if fault=="watchdog_second": assert native.wait_group_exit(rows[1]["process_pid"])
    if fault=="bad_second_settlement":
        assert rows[1]["exit_code"]==0 and rows[1]["failure_stage"]=="verify_offline_slot_exit"
    n=1 if fault else 10
    with closing(sqlite3.connect(setup.batch/owner.money.BOOK)) as db:
        settled=n+int(fault=="bad_second_settlement")
        assert db.execute("SELECT COUNT(*),SUM(actual) FROM charges").fetchone()==(3*settled,24*settled+3*(settled-n))
        assert db.execute("SELECT COUNT(DISTINCT run),COUNT(*) FROM sdk_roles").fetchone()==(settled,2*settled)
        for row in rows[:n]:
            sid=row["slot_id"]
            fast,slow=[r[0] for r in db.execute("SELECT pid FROM sdk_roles WHERE slot=? ORDER BY role",(sid,))]
            assert row["cost"]["attempts"]==3 and fast==row["process_pid"]!=slow
            assert json.loads((setup.batch/(sid+".consumed.json")).read_bytes())["supervisor_pid"]==os.getpid()
    assert {p.name for p in (setup.batch/"runs").iterdir()}==set(ids[:2 if fault else 10])
    assert not list((setup.batch/"runs").glob("*/evaluation"))
    old=(setup.batch/"batch-status.json").read_bytes()
    with pytest.raises(PermissionError,match="already used"):
        execute(access)
    assert (setup.batch/"batch-status.json").read_bytes()==old
