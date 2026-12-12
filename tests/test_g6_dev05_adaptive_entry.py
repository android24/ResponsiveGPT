from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
import gzip
import json
import time

import pytest

from scripts.report_g6_dev05_adaptive_entry import report
from tests.test_g6_dev05_research_entry import entry, native, owner, sup, probe_inputs, execute, read
from tests.test_g6_dev05_owner_setup import batch, template
from tests.test_g6_dev05_research_evaluator import assert_private_absent


def test_old_endorsement_cannot_expand_scope(batch):
    setup,a = probe_inputs(batch)
    p = sup.SDKProbe(a,batch[2].sign(sup.message(a,sup.RESEARCH_ENTRY)),sup.RESEARCH_ENTRY)
    with pytest.raises(PermissionError):
        execute(replace(p,workload=sup.ADAPTIVE_ENTRY))
    assert not (setup.batch/"runs").exists()


def run_first_unit(batch,monkeypatch,workload):
    _,grant,key,signer = batch
    grant["expires_at"] = int(time.time())+900
    setup,a = probe_inputs(batch)
    p = sup.SDKProbe(a,key.sign(sup.message(a,workload)),workload)
    ids = list(setup.roster)
    expected = list(range(5)) if workload==sup.FIVE_ISOLATED else [0,4]
    assert [i for i,s in enumerate(ids) if p.isolated_slot(s)]==expected
    def awake(protection):
        assert protection=={"fixture_awake":True}
    monkeypatch.setattr(native,"verify_awake",awake)
    def issue():
        for sid in ids[:5]:
            root = setup.batch/"runs"/sid
            def await_file(name):
                end = time.monotonic()+100
                while not (root/name).is_file():
                    status = setup.batch/"batch-status.json"
                    if status.is_file():
                        assert not any(row["status"] in ("FAILED","INTERRUPTED_OR_LAUNCH_FAILED","NOT_STARTED_BATCH_STOP")
                                       for row in read(status)["runs"])
                    if time.monotonic()>end:
                        raise TimeoutError(sid+":"+name)
                    time.sleep(.05)
            await_file("ready-to-enroll.json")
            kw = dict(authorization_sha256=a.release_sha256)
            msg = setup.enrollment(sid,a.policy_sha256,**kw)
            setup.enrollment(sid,a.policy_sha256,signature=signer.sign(msg),**kw)
            if p.isolated_slot(sid):
                await_file("evaluator-opening.json")
                body = read(root/"evaluator-opening.json")
                assert body == entry.opening(a,root,bytes.fromhex(body["key"]),p.workload)[1]
                owner.new_file(root/"evaluator-opening.sig",key.sign(entry.DOMAIN+owner.encode(body)))
    with ThreadPoolExecutor(1) as pool:
        issued = pool.submit(issue)
        rc = execute(p)
        issued.result()
    status = read(setup.batch/"batch-status.json")
    assert rc==0,status["runs"]
    assert status["external_requests"]==status["research_slots"]==0
    assert [r["status"] for r in status["runs"]]==["COMPLETED"]*5+["NOT_STARTED_OUT_OF_SCOPE"]*5
    return setup,ids,status


def test_matched_native_adaptive_entry(batch,monkeypatch):
    setup,ids,status = run_first_unit(batch,monkeypatch,sup.ADAPTIVE_ENTRY)
    assert [r["local_workload"] for r in status["runs"][:5]]==["isolated_study"]+["transport_check_only"]*3+["isolated_study"]
    for sid in ids[1:4]:
        assert not (setup.batch/"runs"/sid/"study-entry.claim").exists()
    for sid in (ids[0],ids[4]):
        root = setup.batch/"runs"/sid
        b = read(root/"evaluator-opening.json")
        private = entry.private_folder(root,b["run_id"])
        score = entry.frame.verify(bytes.fromhex(b["key"]),read(private/"frozen.json"))
        assert score["frozen_feedback_withheld"]==4 and len(read(root/"summary.json")["arrivals"])==8
        assert_private_absent((root/"provider_calls.jsonl").read_bytes())
        with gzip.open(root/"trajectory.jsonl.gz","rt") as trace:
            frozen = [json.loads(line) for n,line in enumerate(trace) if n>=600]
        uid = b["user"]
        goals = {uid:dict(following_margin_s=3.123456,comfort_jerk_mps3=1.234567,progress_speed_mps=20.123456)}
        assert score["score"]==entry.frame.report_phase(uid,frozen,goals,read(root/"study.json")["evaluation_initial"]["gap_m"])
    full = setup.batch/"runs"/ids[4]
    assert read(full/"candidate-binding.json")["method_hash"]==entry.loop.candidate.METHOD
    evidence = report(setup.batch)
    step, = evidence["full"]["updates"]
    assert step["dimension"]=="following_margin_s" and step["first_used_frame"]==320
    assert evidence["fixed"]["updates"]==[] and len(step["feedback_ids"])==5
    assert evidence["full"]["phase_counts"]["frozen"]["comparable"]==300
    assert evidence["paired_first_actual_difference"]==step["first_used_frame"]
    # A changed archive must not be reported as another successful matched run.
    sig = full/"evaluator-opening.sig"
    sig.write_bytes((setup.batch/"runs"/ids[0]/sig.name).read_bytes())
    with pytest.raises(PermissionError):
        report(setup.batch)
