from dataclasses import replace
import json

import pytest

from scripts import g6_dev05_sdk_supervisor as sup
from tests.test_g6_dev05_owner_setup import batch, template
from tests.test_g6_sdk_supervisor import execute, probe
from tests.test_g6_disclosed_full_path import run_signed_fixture
from scripts.report_g6_dev05_disclosed_five_arm import report,stopped_row,pattern_actions,WINDOWS,PATTERN


def test_five_arm_scope_requires_distinct_signature(probe):
    setup,_,transport=probe
    first,second=sup.owner.routing.UNITS
    five=replace(transport,workload=sup.FIVE_ARM)
    full=replace(transport,workload="disclosed_full")
    assert [s for s in setup.roster if five.study_slot(s)]==[first+"__"+a for a in sup.owner.routing.ARMS]
    assert [s for s in setup.roster if full.study_slot(s)]==[first+"__full"]
    assert not any(five.study_slot(s) for s in (first+"__other",second+"__full",first+"__full__fixed_profile"))
    with pytest.raises(PermissionError): execute(five)
    assert not (setup.batch/"batch-started.json").exists()


def test_matched_first_unit(batch,monkeypatch):
    setup,probe,rc=run_signed_fixture(batch,monkeypatch,sup.FIVE_ARM)
    status=json.loads((setup.batch/"batch-status.json").read_bytes())
    assert rc==0,status["runs"]
    assert status["research_slots"]==status["external_requests"]==0
    rows=[]
    for sid in setup.roster:
        root=setup.batch/"runs"/sid
        if not probe.study_slot(sid):
            assert not (root/"evaluation").exists()
            continue
        def load(name):
            return json.loads((root/name).read_bytes())
        signed=load("disclosed-bound-export.json")
        policy=load("disclosed-policy.json")
        score=load("disclosed-score.json")
        rows.append((signed,policy,score,load("study.json"),load("config.json")))
    assert [p["arm"] for _,p,*_ in rows]==list(sup.owner.routing.ARMS)
    assert len({p["run_id"] for _,p,*_ in rows})==5
    assert len({s["target_identity"] for s,*_ in rows})==len({s["evaluation_context"] for s,*_ in rows})==1
    common=lambda study: {k:v for k,v in study.items() if k!="arm"}
    common_cfg=lambda cfg:{k:v for k,v in cfg.items() if k not in ("update_rule","reasoning_mode","g6_binding")}
    for signed,policy,score,study,cfg in rows:
        assert common(study)==common(rows[0][3]) and common_cfg(cfg)==common_cfg(rows[0][4])
        assert signed["frozen_online_scores_replayed"]==58 and signed["run_id"]==policy["run_id"]==score["run_id"]
        assert [w["window_s"] for w in score["windows"]]==[w["window_s"] for w in rows[0][2]["windows"]]


def test_foreign_second_arm_preserves_five_declared_positions(batch,monkeypatch):
    setup,probe,rc=run_signed_fixture(batch,monkeypatch,sup.FIVE_ARM,"full_history_direct")
    assert rc==2
    ids=list(setup.roster)
    root=setup.batch/"runs"/ids[0]
    claim=json.loads((root/sup.evaluation.ev.CLAIM).read_bytes())
    witness=dict(authority_key=probe.anchors.authority_key.hex(),delegation_message=sup.evaluation.ev.delegation(
                 probe.anchors,bytes.fromhex(claim["evaluator_key"])).hex())
    result=report(setup.batch,witness)
    assert result["declared_arms"]==5 and result["verified_arms"]==1
    assert [r["terminal"] for r in result["rows"]]==["COMPLETED","FAILED"]+["NOT_STARTED_BATCH_STOP"]*3
    assert all(r["loss"] is None and all(w["loss"] is None for w in r["windows"]) for r in result["rows"][1:])
    assert not (root.parent/ids[1]/"requests.sqlite").exists()
    assert not any((root.parent/s).exists() for s in ids[2:])


def test_stopped_partial_keeps_windows_without_promoting_contrast(tmp_path):
    outcome=dict(arm="fixed_profile",run_id="fixture",source_frames=680,status="invalid_execution_stop")
    score=dict(run_id="fixture",windows=[dict(window_s=list(w),status=s,preference_loss=v)
               for w,s,v in zip(WINDOWS,("observed","censored"),(0.0,None),strict=True)])
    for name,body in (("disclosed-study-outcome.json",outcome),("disclosed-score.json",score)):
        (tmp_path/name).write_text(json.dumps(body))
    slot=dict(slot_id="fixture",arm="fixed_profile")
    row=stopped_row(tmp_path,slot,"FAILED")
    assert not row["qualified"] and row["loss"] is None and row["source_frames"]==680
    assert [w["loss"] for w in row["windows"]]==[0.0,None]
    with pytest.raises(PermissionError,match="unstarted"):
        stopped_row(tmp_path,slot,"NOT_STARTED_BATCH_STOP")


def test_pattern_match_is_not_a_changed_action():
    match=dict(pattern_memory=dict(selected=dict(preferred_bias_mps2=0.0)),native_status="valid",
               native_control_proposal=dict(longitudinal_bias_mps2=0.0),control_policy_source=PATTERN,
               control_proposal=dict(longitudinal_bias_mps2=0.0))
    invalid=dict(pattern_memory=match["pattern_memory"],native_status="invalid_response",control_policy_source="native_control")
    assert pattern_actions([match,invalid])==dict(matched=2,applied=1,changed_from_native=0)
    with pytest.raises(PermissionError,match="did not reach"):
        pattern_actions([dict(match,control_policy_source="native_control")])
