from contextlib import closing
from functools import partial
import gzip
import json
import multiprocessing
import os
import sqlite3
import sys
import time
from unittest.mock import patch

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
import pytest

from responsivegpt.domain.preference_state import content_hash
from scripts import g6_dev05_frame_evaluation as bridge
from scripts.g6_dev05_frame_evaluation import ev, owner
from scripts.g6_dev05_isolated_loop import WorkerStopped, reconcile, restrict_learner, supervise
from scripts.audit_g6_dev05_evaluator_handoff import guard
from scripts.report_g6_frozen_preference import report_phase
from tests.test_g6_dev05_research_evaluator import (
    assert_private_absent, batch, fixture_goal, kit, pub, substitute_units, template)


def worker(a, folder, incoming, outgoing, private, limit, fault):
    sys.addaudithook(guard)
    key = Ed25519PrivateKey.generate()
    original = bridge.signed
    def reply(key, body):
        if body.get("op") == "outcome" and body["frame"] == 2:
            if fault == "lost":
                os._exit(53)
            if fault == "deadline":
                time.sleep(30)
            if fault == "wrong_run":
                body = dict(body, run="foreign")
        return original(key, body)
    with incoming, outgoing, patch.object(ev, "sealed_units", substitute_units), patch.object(bridge, "signed", reply):
        outgoing.send_bytes(owner.encode(pub(key).hex()))
        delegated = ev.Delegation(pub(key), bytes.fromhex(bridge.receive(incoming, limit)))
        bridge.serve(a, folder, delegated, fixture_goal, key, incoming, outgoing, private, limit)

def private_access_probe(private, alias):
    restrict_learner(private)
    with pytest.raises(PermissionError):
        (private/"canary").read_bytes()
    with pytest.raises(PermissionError):
        (alias/"canary").read_bytes()
    with pytest.raises(PermissionError):
        sqlite3.connect((private/"scores.sqlite").as_uri()+"?mode=ro",uri=True)


def test_private_files_are_not_learner_inputs(tmp_path):
    private, alias = tmp_path/"private", tmp_path/"alias"
    private.mkdir()
    (private/"canary").touch()
    alias.symlink_to(private,target_is_directory=True)
    proc = multiprocessing.get_context("spawn").Process(target=private_access_probe,args=(private,alias))
    proc.start()
    try:
        proc.join(10)
        assert proc.exitcode == 0
    finally:
        if proc.is_alive():
            proc.kill()
            proc.join()
        proc.close()


def test_native_full_loop(kit, batch, monkeypatch, tmp_path):
    setup, _, a = kit
    monkeypatch.setattr(ev, "sealed_units", substitute_units)
    sid = next(s for s in setup.roster if s.endswith("__full"))
    report = supervise(a,[sid],partial(worker,fault=None),batch[2].sign,deadline=time.monotonic()+90)
    row, = report["rows"]
    root = setup.batch/"runs"/sid
    private = setup.batch/"evaluator-private"/row["run_id"]
    assert row["status"] == "COMPLETED" and not (root/"evaluation").exists()
    processes = json.loads((root/"frame-workers.json").read_bytes())
    assert processes["reaped"] and len({processes[k] for k in ("evaluator","learner","supervisor")}) == 3
    summary = json.loads((root/"summary.json").read_bytes())
    capsule = json.loads((root/"freeze-capsule.json").read_bytes())
    assert capsule["source_frame"] == 600 and capsule["writer_token_revoked"] and summary["frozen_checks"] == 300
    assert owner.digest((root/"preferences.sqlite").read_bytes()) == capsule["preference_store_sha256"]
    assert [r["frame"] for r in summary["arrivals"]] == sorted(bridge.ARRIVALS)
    user = "audit-placeholder"
    with closing(sqlite3.connect(root/"preferences.sqlite")) as db:
        events = [json.loads(r[0]) for r in db.execute("SELECT body FROM feedback")]
        assert sorted(round(e["arrived_at_time_s"]*5) for e in events) == sorted(bridge.ARRIVALS)
        assert all(e["observed_at_time_s"]+.2 == pytest.approx(e["arrived_at_time_s"]) for e in events)
    with gzip.open(root/"trajectory.jsonl.gz","rt") as stream:
        rows = [json.loads(line) for line in stream]
    packet = json.loads((private/"frozen.json").read_bytes())
    claim = json.loads((root/ev.CLAIM).read_bytes())
    result = bridge.verify(bytes.fromhex(claim["evaluator_key"]),packet)
    altered = tmp_path/"tampered"
    altered.mkdir()
    (altered/"frozen.json").write_bytes(owner.encode(dict(packet,body=dict(result,source_frames=899))))
    with pytest.raises(PermissionError):
        reconcile(root,altered,claim["body"],bytes.fromhex(claim["evaluator_key"]))
    chain = ""
    for i,r in enumerate(rows):
        assert r["source_frame"] == i
        chain = content_hash([chain,i,content_hash({k:v for k,v in r.items() if k!="source_frame"})])
    assert result["outcome_chain"] == chain and len(rows) == 900
    gap = json.loads((root/"study.json").read_bytes())["evaluation_initial"]["gap_m"]
    assert result["score"] == report_phase(user,rows,{user:fixture_goal(setup.roster[sid])},gap)
    assert result["score"]["status"] == "observed"
    # Review actual serialized local transport inputs as well as public state on disk.
    assert_private_absent((root/"provider_calls.jsonl").read_bytes())
    assert_private_absent((root/"config.json").read_bytes())
    with closing(sqlite3.connect(private/"scores.sqlite")) as db:
        assert list(db.execute("SELECT episode_id,count(*) FROM receipts GROUP BY episode_id")) == [
                ("episode:"+str(i),58) for i in range(3)]
        dispositions = [json.loads(r[0]) for r in db.execute("SELECT result FROM deliveries")]
        assert sorted(d["frame"] for d in dispositions if d["status"]=="released_to_adaptation_channel") == sorted(bridge.ARRIVALS)
        assert [d["status"] for d in dispositions].count("withheld_frozen_owner_only") == result["frozen_feedback_withheld"] == 4
    with pytest.raises(PermissionError):
        supervise(a,[sid],None,None,deadline=time.monotonic()+10)


@pytest.mark.parametrize("fault",["lost","deadline","wrong_run"])
def test_first_stop_preserves_prefix_and_blocks_rest(kit,batch,monkeypatch,fault):
    setup, _, a = kit
    monkeypatch.setattr(ev, "sealed_units", substitute_units)
    with pytest.raises((WorkerStopped,TimeoutError)):
        supervise(a,list(setup.roster),partial(worker,fault=fault),batch[2].sign,
                  deadline=time.monotonic()+(7 if fault=="deadline" else 30))
    report = json.loads((setup.batch/"isolated-status.json").read_bytes())
    assert [r["status"] for r in report["rows"]] == ["FAILED"] + ["NOT_STARTED_BATCH_STOP"]*9
    first, = (setup.batch/"runs").iterdir()
    with closing(sqlite3.connect(first/"execution.sqlite")) as db:
        assert db.execute("SELECT count(*) FROM phases WHERE phase='outcome'").fetchone() == (3,)
    assert not (first/"summary.json").exists() and not (first/"evaluation").exists()
    assert not list((setup.batch/"evaluator-private").glob("*/frozen.json"))
    assert json.loads((first/"frame-workers.json").read_bytes())["reaped"]
    if fault == "deadline":
        assert report["rows"][0]["error"] in ("TimeoutError","WorkerStopped")
    else:
        assert json.loads((first/"loop-error.json").read_bytes())["error"] == {"lost":"EOFError","wrong_run":"MoneyHold"}[fault]


def test_verify_only_receipt_for_real_draw_cannot_release_loop():
    for r in ev.public_catalog().values():
        with pytest.raises(PermissionError, match="substitute-only"):
            bridge.permit(dict(r,purpose="verify_research_evaluator_no_dispatch"))
