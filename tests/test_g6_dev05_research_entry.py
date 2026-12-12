from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
import gzip
import json
import time

import pytest

from responsivegpt.interface import g6_cloud_development as native
from scripts import g6_dev05_research_entry as entry
from tests.test_g6_dev05_owner_setup import batch, template
from tests.test_g6_sdk_release import probe_inputs
from tests.test_g6_sdk_supervisor import execute


sup, owner = entry.supervisor, entry.owner


def read(path):
    return json.loads(path.read_bytes())


def wait_for(path, status):
    end = time.monotonic()+30
    while not path.is_file():
        if status.exists():
            assert read(status)["runs"][0]["status"] in ("NOT_STARTED","STARTED_WITHOUT_FINAL_STATUS")
        if time.monotonic()>end:
            raise TimeoutError(path.name)
        time.sleep(.025)


def test_unsigned_entry_cannot_stage(batch):
    setup,a = probe_inputs(batch)
    with pytest.raises(PermissionError,match="signed first-slot"):
        native.execute_slot(a.plan,a.plan.with_name("authorization.json"),entry.ports.SID,supervised=object())
    transport = sup.SDKProbe(a,batch[2].sign(sup.message(a)))
    with pytest.raises(PermissionError):
        execute(replace(transport,workload=sup.RESEARCH_ENTRY))
    assert not (setup.batch/"runs").exists() and not (setup.batch/"batch-started.json").exists()


@pytest.mark.parametrize("case",["wrong-opening","lost-reply","complete"])
def test_signed_native_first_slot(batch,monkeypatch,case):
    _,grant,key,signer = batch
    grant["expires_at"] = int(time.time())+900
    setup,a = probe_inputs(batch)
    access = sup.SDKProbe(a,key.sign(sup.message(a,sup.RESEARCH_ENTRY)),sup.RESEARCH_ENTRY)
    sid = next(iter(setup.roster))
    root = setup.batch/"runs"/sid
    status = setup.batch/"batch-status.json"
    wrong, lost = case=="wrong-opening", case=="lost-reply"
    if lost:
        monkeypatch.setattr(sup,"WORKER","tests.g6_study_lost_reply_worker")
    def awake(protection):
        assert protection=={"fixture_awake":True}
    monkeypatch.setattr(native,"verify_awake",awake)
    def issue():
        wait_for(root/"ready-to-enroll.json", status)
        kw = dict(authorization_sha256=a.release_sha256)
        msg = setup.enrollment(sid,a.policy_sha256,**kw)
        setup.enrollment(sid,a.policy_sha256,signature=signer.sign(msg),**kw)
        wait_for(root/"evaluator-opening.json", status)
        body = read(root/"evaluator-opening.json")
        assert entry.opening(a,root,bytes.fromhex(body["key"]))[1] == body
        signed = dict(body,run_id="another") if wrong else body
        owner.new_file(root/"evaluator-opening.sig",key.sign(entry.DOMAIN+owner.encode(signed)))
    with ThreadPoolExecutor(1) as pool:
        issuing = pool.submit(issue)
        rc = execute(access)
        issuing.result()
    rows = read(status)["runs"]
    assert list(root.parent.iterdir())==[root]
    assert read(status)["external_requests"]==read(status)["research_slots"]==0
    assert rc==(2 if wrong or lost else 0),rows[0]
    assert [r["status"] for r in rows] == (["FAILED"]+["NOT_STARTED_BATCH_STOP"]*9 if wrong or lost else
                                           ["COMPLETED"]+["NOT_STARTED_OUT_OF_SCOPE"]*9)
    with sup.connection(setup.batch/owner.money.BOOK) as db:
        charges = db.execute("SELECT COUNT(*),COUNT(actual),SUM(actual) FROM charges").fetchone()
        if wrong:
            assert charges == (0,0,None)
            assert not (root/"execution.sqlite").exists() and not (setup.batch/"evaluator-private").exists()
            return
        if lost:
            assert charges[0]-charges[1]==1
            assert len((root/"lost-fast.jsonl").read_text().splitlines())==1
            attempt,reserved = db.execute("SELECT attempt,reserved FROM charges WHERE actual IS NULL").fetchone()
            assert reserved>0 and rows[0]["stopped_spend"]==dict(can_retry=False,book_stopped=True,
                unsettled=1,reserved_test_nano_usd=reserved,actual_for_unsettled=None)
            with sup.connection(root/"requests.sqlite") as log:
                assert log.execute("SELECT COUNT(*) FROM events WHERE attempt_id=? AND state='dispatch_started'",
                                   (attempt,)).fetchone()==(1,)
            with pytest.raises(PermissionError):
                execute(access)
            assert not list((setup.batch/"evaluator-private").glob("*/frozen.json"))
            return
        roles = dict(db.execute("SELECT role,pid FROM sdk_roles WHERE slot=?",(sid,)))
    assert charges[0]==charges[1]>0 and charges[2]>0
    summary = read(root/"summary.json")
    opening = read(root/"evaluator-opening.json")
    private = entry.private_folder(root,opening["run_id"])
    workers = read(root/"study-processes.json")
    assert workers["slot"]==roles["fast"]==rows[0]["process_pid"]
    assert len({roles["fast"],roles["slow"],workers["evaluator"]})==3 and workers["reaped"]
    assert summary["source_frames"]==900 and summary["frozen_checks"]==300
    assert not (root/"evaluation").exists() and (private/"scores.sqlite").is_file()
    export = entry.frame.verify(bytes.fromhex(opening["key"]),read(private/"frozen.json"))
    assert len(summary["arrivals"])==8 and export["frozen_feedback_withheld"]==4
    user = opening["user"]
    goals = {user:dict(following_margin_s=3.123456,comfort_jerk_mps3=1.234567,progress_speed_mps=20.123456)}
    with gzip.open(root/"trajectory.jsonl.gz","rt") as trace:
        frozen = [json.loads(line) for i,line in enumerate(trace) if i>=600]
    gap = read(root/"study.json")["evaluation_initial"]["gap_m"]
    assert export["score"] == entry.frame.report_phase(user,frozen,goals,gap)
    with sup.connection(root/"requests.sqlite") as db:
        assert {"reactive","planning","retrieval"} <= {r[0] for r in db.execute("SELECT DISTINCT context FROM attempts")}
    with pytest.raises(PermissionError,match="already used"):
        execute(access)
