from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
import json
from contextlib import closing
import sqlite3
import time

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
import pytest

from scripts import g6_dev05_sdk_supervisor as supervisor
from scripts.g6_dev05_evaluator_owner import delegation, message, public_request
from responsivegpt.infrastructure.atomic_io import atomic_json
from tests.test_g6_dev05_owner_setup import batch, template
from tests.test_g6_sdk_supervisor import execute,probe


def test_transport_endorsement_does_not_authorize_full(probe):
    with pytest.raises(PermissionError):
        execute(replace(probe[2],workload="disclosed_full"))
    assert not (probe[0].batch/"runs").exists()


def test_registered_runner_rejects_untrusted_staged_owner_before_writing(probe):
    setup,_,access=probe
    slot=next(s for s in setup.slots.values() if s["arm"]=="full")
    cfg=supervisor.handoff.config_for(setup,slot,access.anchors)
    root=setup.batch/"runs"/slot["slot_id"]
    runner=supervisor.owner.routing.select(supervisor.owner.routing.SCOPE,slot).runner_type()
    with pytest.raises(PermissionError,match="signed disconnected"):
        runner(root,cfg,{},staged_probe=object())
    assert not root.exists()


def run_signed_fixture(batch,monkeypatch,workload,wrong_arm=None):
    from tests.test_g6_sdk_release import probe_inputs
    from tests.g6_disclosed_full_runner import public_goal
    from responsivegpt.interface import g6_cloud_development as native
    path,grant,key,signer=batch
    grant["expires_at"]=int(time.time())+900
    setup,a=probe_inputs(batch)
    access=supervisor.SDKProbe(a,key.sign(supervisor.message(a,workload)),workload)
    evaluator_key = Ed25519PrivateKey.generate()
    def awake(p):
        assert p=={"fixture_awake":True}
    monkeypatch.setattr(native,"verify_awake",awake)
    def issue():
        for sid in setup.roster:
            root=setup.batch/"runs"/sid
            end=time.monotonic()+850
            signed = False
            while not (root/"ready-to-enroll.json").exists():
                request = setup.batch/(sid+".evaluator-request.json")
                if access.study_slot(sid) and request.exists() and not signed:
                    cfg = supervisor.handoff.config_for(setup,setup.slots[sid],a)
                    _, body = public_request(a,cfg,public_goal(cfg["users"][0]),root,probe=access)
                    assert body == json.loads(request.read_bytes())
                    pub = evaluator_key.public_key().public_bytes_raw()
                    wrong = setup.slots[sid]["arm"] == wrong_arm
                    signature = evaluator_key.sign(message(dict(body,run_id="another") if wrong else body))
                    atomic_json(setup.batch/(sid+".evaluator-response.json"),dict(evaluator_key=pub.hex(),
                                delegation_signature=key.sign(delegation(a,pub)).hex(),signature=signature.hex()))
                    signed = True
                    if wrong: return
                path=setup.batch/"batch-status.json"
                if path.exists() and any(r["status"] not in ("COMPLETED","STARTED_WITHOUT_FINAL_STATUS","NOT_STARTED")
                                         for r in json.loads(path.read_bytes())["runs"]):
                    return
                if time.monotonic()>end: raise TimeoutError(sid)
                time.sleep(.05)
            kw=dict(authorization_sha256=a.release_sha256)
            msg=setup.enrollment(sid,a.policy_sha256,**kw)
            setup.enrollment(sid,a.policy_sha256,signature=signer.sign(msg),**kw)
    with ThreadPoolExecutor(1) as pool:
        issuing=pool.submit(issue)
        rc=execute(access)
        issuing.result()
    return setup,access,rc


@pytest.mark.parametrize("wrong_run",[False,True],ids=["bound","wrong-run"])
def test_same_owner_full_runner_scores_frozen_frames(batch,monkeypatch,wrong_run):
    from tests.g6_disclosed_full_runner import public_goal
    setup,access,rc = run_signed_fixture(batch,monkeypatch,"disclosed_full","full" if wrong_run else None)
    if wrong_run:
        assert rc==2
        rows=json.loads((setup.batch/"batch-status.json").read_bytes())["runs"]
        sid=next(s for s in setup.roster if access.full_slot(s))
        idx=list(setup.roster).index(sid)
        assert [r["status"] for r in rows]==["COMPLETED"]*idx+["FAILED"]+["NOT_STARTED_BATCH_STOP"]*(9-idx)
        root=setup.batch/"runs"/sid
        assert not any((root/n).exists() for n in ("requests.sqlite","evaluation","peer.jsonl",
                                                   supervisor.evaluation.ev.CLAIM,supervisor.evaluation.TRANSFER))
        assert not any((root.parent/s).exists() for s in list(setup.roster)[idx+1:])
        return
    assert rc==0
    slots=list((setup.batch/"runs").glob("*/disclosed-score.json"))
    assert len(slots)==1 and access.full_slot(slots[0].parent.name)
    root=slots[0].parent
    from tests.g6_disclosed_full_runner import verify_result
    marker=json.loads((root/"run_identity.json").read_bytes())
    score=verify_result(root,marker["run_id"],marker["identity_hash"])
    assert len(score["windows"])==2 and not score["integrity_errors"]
    cfg=json.loads((root/"config.json").read_bytes())
    goal=public_goal(cfg["users"][0])
    verify=lambda sc: supervisor.evaluation.verify_export(access,root,cfg,goal,sc)
    assert verify(score)==json.loads((root/"disclosed-bound-export.json").read_bytes())
    # Even a self-consistently rehashed incorrect score must not pass target replay.
    copy = setup.batch/"corrupt-score-copy.sqlite"
    with closing(sqlite3.connect((root/"evaluation/scores.sqlite").as_uri()+"?mode=ro",uri=True)) as source, \
            closing(sqlite3.connect(copy)) as db:
        source.backup(db)
        key,raw=db.execute("SELECT decision_id,body FROM receipts WHERE episode_id='episode:2' LIMIT 1").fetchone()
        body=json.loads(raw);body["score"]["value"]=999
        db.execute("UPDATE receipts SET body=?,body_hash=? WHERE decision_id=?",
                   (json.dumps(body),supervisor.evaluation.content_hash(body),key))
        db.commit()
    with pytest.raises(PermissionError,match="signed target replay"):
        supervisor.evaluation.replay_frozen_receipts(copy,root/"trajectory.jsonl.gz",cfg["users"][0],goal)
    for field in ("run_id","target_identity","evaluation_context"):
        with pytest.raises(PermissionError,match="frozen score"):
            verify(dict(score,**{field:"foreign"}))
    transfer=root/supervisor.evaluation.TRANSFER
    original=transfer.read_bytes()
    try:
        atomic_json(transfer,dict(json.loads(original),database_node=[0,0]))
        with pytest.raises(PermissionError,match="different database"):
            verify(score)
    finally:
        transfer.write_bytes(original)
    with pytest.raises(PermissionError,match="mixed study identities"):
        verify_result(root,"foreign-run",marker["identity_hash"])
