"""Check relocated public first-slot evidence without running a study or opening a provider."""
import gzip
import json
from pathlib import Path
import sys

from scripts import g6_dev05_research_entry as e


def replay(path, case):
    sid = e.ports.SID
    root = path/"runs"/sid
    rows = json.loads((path/"batch-status.json").read_bytes())["runs"]
    opening = json.loads((root/"evaluator-opening.json").read_bytes())
    pub = bytes.fromhex(json.loads((path/(sid+".sdk-probe.json")).read_bytes())["anchors"]["authority_key"])
    body = dict(opening,run_id="another") if case=="wrong-opening" else opening
    e.owner.check_signature(pub,e.DOMAIN+e.owner.encode(body),(root/"evaluator-opening.sig").read_bytes())
    assert len(rows)==10 and rows[0]["slot_id"]==sid
    assert [r["status"] for r in rows]==(["COMPLETED"]+["NOT_STARTED_OUT_OF_SCOPE"]*9 if case=="complete"
                                         else ["FAILED"]+["NOT_STARTED_BATCH_STOP"]*9)
    with e.supervisor.connection(path/"dev05-money.sqlite") as book, e.supervisor.connection(root/"requests.sqlite") as journal:
        actual = dict(book.execute("SELECT attempt,actual FROM charges"))
        sent = {r[0] for r in journal.execute("SELECT DISTINCT attempt_id FROM events JOIN attempts USING(attempt_id) "
            "WHERE events.state='dispatch_started' AND context!='retrieval'")}
        assert actual.keys()==sent
        if case=="wrong-opening":
            assert not actual
        elif case=="lost-reply":
            hold, = [k for k,v in actual.items() if v is None]
            reserve, = book.execute("SELECT reserved FROM charges WHERE attempt=?",(hold,)).fetchone()
            assert len((root/"lost-fast.jsonl").read_text().splitlines())==1
            assert rows[0]["stopped_spend"]==dict(can_retry=False,book_stopped=True,unsettled=1,
                reserved_test_nano_usd=reserve,actual_for_unsettled=None) and reserve>0
        else:
            assert len(actual)==270 and sum(actual.values())==3780
            key = bytes.fromhex(opening["key"])
            private = e.private_folder(root,opening["run_id"])
            summary = e.loop.reconcile(root,private,opening,key)
            packet = e.frame.verify(key,json.loads((private/"frozen.json").read_bytes()))
            assert summary["frozen_checks"]==300 and len(summary["arrivals"])==8 and packet["frozen_feedback_withheld"]==4
            capsule = json.loads((root/"freeze-capsule.json").read_bytes())
            assert capsule["source_frame"]==600 and capsule["preference_store_sha256"]==e.loop.sha(root/"preferences.sqlite")
            uid = opening["user"]
            goals = {uid:dict(following_margin_s=3.123456,comfort_jerk_mps3=1.234567,progress_speed_mps=20.123456)}
            with gzip.open(root/"trajectory.jsonl.gz","rt") as trace:
                frozen = [json.loads(line) for n,line in enumerate(trace) if n>=600]
            gap = json.loads((root/"study.json").read_bytes())["evaluation_initial"]["gap_m"]
            assert packet["score"]==e.frame.report_phase(uid,frozen,goals,gap)
    print(case,rows[0]["status"],"metered attempts:",len(actual),"unknown:",sum(v is None for v in actual.values()))


if __name__=="__main__":
    assert __debug__
    replay(Path(sys.argv[1]).resolve(),sys.argv[2])
