import json

import pytest

from scripts import audit_g6_dev05_feedback_opportunities as audit


@pytest.fixture(scope="module")
def result():
    return audit.report()


def test_same_opportunities_are_not_necessarily_same_feedback(result):
    rows=result["matched_clocks"]
    assert len(rows)==8 and [r["ordinal"] for r in rows if not r["same_signal"]]==[7]
    arms=result["arms"]
    assert sum(len(a["rows"]) for a in arms.values())==40
    events=[arms[a]["rows"][6] for a in audit.ARMS]
    assert len({r["arrival_s"] for r in events})==1 and len({r["dimension"] for r in events})==3
    full=events[-1]
    assert full["risk_at_decision"]=="low" and full["infeasible_window_frames"]==[423]
    assert full["dispatch"]=="held" and full["task"] is None and full["window_gate"]["status"]=="hold_unobservable"


def test_hold_at_arrival_is_distinct_from_eventual_consumption(result):
    rows=result["arms"]["full"]["rows"]
    assert all(r["task"]["result"]=="held" and r["consumed_version"]==1 for r in rows[:4])
    write=rows[4]["task"]
    assert write["evidence_ids"]==[r["feedback_id"] for r in rows[:5]]
    assert len(write["contexts"])==2 and write["first_effective_frame"]==320
    assert [r["final_status"] for r in rows[5:]]==["pending","held","pending"]
    assert [r["task"]["eligibility"] for r in (rows[5],rows[7])]==["insufficient_independent_contexts"]*2
    assert sum(r["task"] is not None and r["task"]["result"]=="committed" for r in rows)==1


def test_outcome_comparison_is_descriptive_and_commensurate(result):
    arms=result["arms"]
    assert [len(arms[a]["versions"])-1 for a in audit.ARMS]==[0,8,8,8,1]
    gap=result["descriptive_full_minus_transparent"]
    assert gap["loss"]==pytest.approx(0.08195130662404996)
    assert sum(gap["weighted_components"].values())==pytest.approx(gap["loss"])
    assert gap["weighted_components"]["comfort_jerk_mps3"]==0
    assert result["new_model_calls"]==result["research_units"]==0


@pytest.mark.parametrize("fault",["future","duplicate","foreign_snapshot","late","changed_response","body_hash"])
def test_task_join_refuses_invalid_attribution(fault):
    sig={"target_decision_id":"d","arrived_at_time_s":4.}
    snapshot={"profile_version":0,"context_group_id":"A"}
    evidence=dict(feedback={"feedback_id":"f"},original_snapshot=snapshot,risk={},feedback_hash=audit.content_hash(sig))
    ids=["f","f"] if fault=="duplicate" else ["f"]
    proposal=dict(feedback_ids=ids,source_profile_version=0,dimension="following_margin_s",delta=0.,
                  update_decision="hold")
    req=dict(eligibility="insufficient_independent_contexts",feedback_ids=ids)
    payload=dict(evidence=[evidence for _ in ids],permitted_proposal=proposal,
                 required_conclusions=req,snapshot=dict(source_time_s=4.))
    body=dict(payload=payload,task_id="t")
    response=dict(task_id="t",proposal=proposal,conclusions=req,input_sha256=audit.content_hash(payload))
    if fault=="changed_response": response["proposal"]=dict(proposal,delta=.1)
    row=dict(body=json.dumps(body),body_hash=audit.content_hash(body),response=json.dumps(response),
             response_hash=audit.content_hash(response),task_id="t",status="collected",result='{"status":"held"}')
    if fault=="body_hash": row["body_hash"]="bad"
    source=dict(snapshot=(dict(snapshot,profile_version=1) if fault=="foreign_snapshot" else snapshot),risk_context={})
    with pytest.raises(ValueError):
        audit.task_evidence(row,"f",set() if fault=="future" else {"f"},{"d":source},{"f":sig},3. if fault=="late" else 4.)
