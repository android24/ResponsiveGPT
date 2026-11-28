"""W0 schema/semantic examples and hand calculations, not runtime validation."""
import socket
def denied(*a,**k): raise RuntimeError("W0 blocks network/model requests")
socket.socket.connect=denied
socket.socket.connect_ex=denied
socket.create_connection=denied

from copy import deepcopy
import hashlib
import json
import math
from pathlib import Path
import sys
from jsonschema import Draft202012Validator

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[4]
P=json.loads((HERE/"parameters.json").read_text())
SCHEMA=json.loads((HERE/"schemas.json").read_text())
FIX=json.loads((HERE/"schema-cases.json").read_text())
RESULTS=[]
def check(name,condition,detail=None):
    RESULTS.append({"check":name,"passed":bool(condition),"detail":detail})
def digest(x):return hashlib.sha256(json.dumps(x,sort_keys=True,separators=(",",":"),allow_nan=False).encode()).hexdigest()
def finite(x):
    if isinstance(x,float) and not math.isfinite(x):return False
    if isinstance(x,dict):return all(finite(v) for v in x.values())
    if isinstance(x,list):return all(finite(v) for v in x)
    return True
def errors(kind,x):
    validator=Draft202012Validator({"$ref":"#/$defs/"+kind,"$defs":SCHEMA["$defs"]})
    return [e.message for e in validator.iter_errors(x)] + ([] if finite(x) else ["non_finite_number"])

def semantic(kind,x):
    errs=errors(kind,x)
    if errs:return errs
    if kind=="ObservationClock" and x["frame_rate_hz"] is not None:
        if not math.isclose(x["source_frame"]/x["frame_rate_hz"],x["source_time_s"],abs_tol=1e-9):errs.append("clock_mismatch")
    if kind=="TrafficObservation":
        errs.extend(semantic("ObservationClock",x["clock"]))
        fields=["ego_x_m","lead_x_m","gap_m","ego_speed_mps","lead_speed_mps","a_prev_mps2"]
        if x["validity"]=="valid":
            if any(x[k] is None for k in fields):errs.append("valid_observation_missing_value")
            elif not math.isclose(x["lead_x_m"]-x["ego_x_m"],x["gap_m"],abs_tol=1e-9):errs.append("gap_coordinate_mismatch")
    if kind=="ExecutionOutcome":
        errs.extend(semantic("TrafficObservation",x["before"]))
        errs.extend(semantic("TrafficObservation",x["after"]))
        before,after=x["before"],x["after"]
        dt=after["clock"]["source_time_s"]-before["clock"]["source_time_s"]
        if not math.isclose(dt,P["simulation"]["dt_s"],abs_tol=1e-9):errs.append("outcome_clock_not_one_step")
        if dt>0 and before["ego_speed_mps"] is not None and after["ego_speed_mps"] is not None:
            actual=(after["ego_speed_mps"]-before["ego_speed_mps"])/dt
            if not math.isclose(actual,x["actual_accel_mps2"],abs_tol=1e-8):errs.append("actual_acceleration_mismatch")
        if after["gap_m"] is not None and x["collision"]!=(after["gap_m"]<=0):errs.append("collision_inconsistent")
    if kind=="PreferenceState":
        if x["content_hash"]!=digest({"schema_version":x["schema_version"],"values":x["values"]}):errs.append("content_hash_mismatch")
    if kind=="EffectiveSnapshot" and x["effective_hash"]!=digest({k:v for k,v in x.items() if k!="effective_hash"}):errs.append("snapshot_hash_mismatch")
    if kind=="FeedbackEvent":
        if x["arrived_at_time_s"]<x["observed_at_time_s"]:errs.append("feedback_time_reversed")
        if x["scope"]=="temporary":
            expires=x["expires_at_time_s"]
            if expires is None or not x["arrived_at_time_s"]<expires<=x["arrived_at_time_s"]+P["evidence"]["maximum_temporary_ttl_s"]:errs.append("invalid_ttl")
        elif x["expires_at_time_s"] is not None:errs.append("expiry_outside_temporary_scope")
        if x["scope"] in ("persistent","temporary") and x["dimension"] is None:errs.append("missing_dimension")
        if x["kind"]=="environment_notice" and (x["scope"]!="environment" or x["direction"]!=0):errs.append("environment_notice_cannot_learn")
    if kind=="MetricObservation":
        if x["valid_count"]>x["total_count"]:errs.append("invalid_denominator")
        if x["window_end_s"]<x["window_start_s"]:errs.append("invalid_window")
        if x["status"]=="observed" and (x["value"] is None or x["valid_count"]==0):errs.append("observed_without_data")
        if x["status"]!="observed" and x["value"] is not None:errs.append("unknown_is_not_zero")
    if kind=="RiskContext":
        interval=x["feasible_accel_interval"]
        if x["feasibility"]=="known_feasible" and (interval is None or interval[0]>interval[1] or x["validity"]!="valid"):errs.append("invalid_feasible_interval")
        if x["feasibility"]=="unknown" and (interval is not None or x["risk_level"]!="unknown"):errs.append("unknown_risk_inconsistent")
    if kind=="RequestAttempt":
        if x["usage_status"]=="unknown" and x["known_tokens"] is not None:errs.append("unknown_usage_not_known_zero")
        if x["usage_status"]=="known" and x["known_tokens"] is None:errs.append("known_usage_requires_tokens")
        if x["state"]=="unknown" and x["reserved_tokens"]==0:errs.append("unknown_reservation_lost")
        if x["state"] in ("response_recorded","parsed","invalid_response") and x["response_sha256"] is None:errs.append("returned_response_missing_identity")
    if kind=="DecisionResult":
        if x["execution_status"] in ("executed","fallback","best_effort_infeasible","unknown_fallback") and x["final_accel_mps2"] is None:errs.append("executed_without_final_action")
        if x["execution_status"]=="executed" and x["native_status"]!="valid":errs.append("fallback_cannot_count_as_native_execution")
    if kind=="SelectionManifest":
        sid,n=x["shard_id"],x["num_shards"]
        if (sid is None)!=(n is None) or (n is not None and (n<=0 or sid>=n)):errs.append("invalid_shard")
        a,e,s=set(x["adaptation_ids"]),set(x["evaluation_ids"]),set(x["selected_ids"])
        if a&e or not a|e<=s:errs.append("split_overlap_or_outside_selection")
    if kind=="UpdateProposal":
        if x["update_decision"] in ("hold","uncertain") and x["delta"]!=0:errs.append("hold_cannot_change_state")
        if x["update_decision"] in ("temporary_override","propose_persistent_update"):
            d=x["dimension"]
            if d is None or not x["feedback_ids"]:errs.append("update_without_feedback_dimension")
            elif abs(x["delta"])>P["preferences"][d]["step"]+1e-9:errs.append("update_exceeds_step")
    if kind=="RunIdentity" and x["mode"]=="engineering" and x["max_paid_requests"]!=0:errs.append("engineering_mode_cannot_authorize_paid_requests")
    return errs

def admit_feedback(f,target,now=4.2,current_version=0,mode="online_predict_then_feedback"):
    e=semantic("FeedbackEvent",f)
    if e:return "invalid"
    if mode=="adapt_then_freeze_evaluation":return "frozen"
    if f["source"]!="controlled_simulation":return "unsupported_source"
    if f["user_id"]!=target["user_id"]:return "wrong_user"
    if f["target_decision_id"]!=target["decision_id"]:return "missing_target"
    if f["observed_at_time_s"]<target["time"] or f["arrived_at_time_s"]>now:return "future_or_predecision"
    if f["kind"]=="behavior_comparison" and f["observed_at_time_s"]<target["time"]+P["simulation"]["feedback_window_s"]:return "unfinished_window"
    if current_version!=target["profile_version"]:return "stale_evidence"
    return "admitted"

def run():
    Draft202012Validator.check_schema(SCHEMA)
    check("schema_meta_valid",True)
    for case in FIX["cases"]:
        e=errors(case["type"],case["value"])
        check(case["id"], bool(e)==(case["expected"]=="invalid"),{"expected":case["expected"],"errors":e})
    for kind,value in FIX["examples"].items():check("semantic_example_"+kind,not semantic(kind,value))
    bads=[
        ("MetricObservation",{"value":0},"unknown_risk_cannot_be_zero"),
        ("MetricObservation",{"status":"observed","value":1,"valid_count":0},"zero_denominator_cannot_score"),
        ("MetricObservation",{"valid_count":2,"total_count":1},"valid_cannot_exceed_total"),
        ("RequestAttempt",{"known_tokens":0},"unknown_usage_cannot_be_known_zero"),
        ("RequestAttempt",{"reserved_tokens":0},"unknown_attempt_keeps_reservation"),
        ("FeedbackEvent",{"arrived_at_time_s":3},"reversed_feedback_time_rejected"),
        ("FeedbackEvent",{"scope":"temporary"},"temporary_requires_expiry"),
        ("FeedbackEvent",{"scope":"temporary","expires_at_time_s":100},"temporary_ttl_bounded"),
        ("UpdateProposal",{"update_decision":"hold"},"hold_with_nonzero_delta_rejected"),
        ("UpdateProposal",{"delta":1},"persistent_update_bounded"),
        ("ObservationClock",{"source_time_s":100},"clock_consistency"),
        ("SelectionManifest",{"shard_id":2,"num_shards":2},"shard_boundaries"),
        ("SelectionManifest",{"evaluation_ids":["row-0"]},"no_adaptation_evaluation_overlap"),
        ("ControlProposal",{"longitudinal_bias_mps2":float("nan")},"nonfinite_numeric_rejected"),
        ("RunIdentity",{"max_paid_requests":1},"zero_paid_contract_mode"),
        ("PreferenceState",{"content_hash":"f"*64},"profile_content_hash_verified")]
    for kind,updates,name in bads:
        value=deepcopy(FIX["examples"][kind]); value.update(updates)
        check(name,bool(semantic(kind,value)))
    for kind,updates,name in [
        ("DecisionResult",{"execution_status":"executed"},"invalid_native_not_counted_executed"),
        ("DecisionResult",{"final_accel_mps2":None},"fallback_needs_actual_final_action"),
        ("RequestAttempt",{"state":"response_recorded"},"response_identity_required_before_parse"),
        ("TrafficObservation",{"ego_speed_mps":None},"valid_observation_cannot_hide_missing_speed"),
        ("TrafficObservation",{"gap_m":1},"observation_geometry_consistent"),
        ("ExecutionOutcome",{"actual_accel_mps2":0},"actual_execution_matches_speed_change")]:
        value=deepcopy(FIX["examples"][kind]);value.update(updates)
        check(name,bool(semantic(kind,value)))
    singleton=deepcopy(FIX["examples"]["RiskContext"])
    singleton.update(validity="valid",risk_level="medium",feasibility="known_feasible",feasible_accel_interval=[0,0],shortfall=0)
    check("singleton_feasible_action_is_valid",not semantic("RiskContext",singleton))
    f=deepcopy(FIX["examples"]["FeedbackEvent"])
    target={"user_id":"sim-A","decision_id":"d-1","time":1,"profile_version":0}
    check("feedback_admitted_after_realized_window",admit_feedback(f,target)=="admitted")
    for name,updates,kwargs,expected in [
        ("wrong_user_feedback",{"user_id":"sim-B"},{},"wrong_user"),
        ("future_feedback",{"arrived_at_time_s":5},{},"future_or_predecision"),
        ("missing_target_feedback",{"target_decision_id":"other"},{},"missing_target"),
        ("model_reflection_not_truth",{"source":"model_inference"},{},"unsupported_source"),
        ("evaluation_readonly_contract",{}, {"mode":"adapt_then_freeze_evaluation"},"frozen"),
        ("late_direction_not_applied_to_new_profile",{}, {"current_version":1},"stale_evidence"),
        ("unfinished_behavior_window",{"observed_at_time_s":3},{},"unfinished_window"),
        ("explicit_preference_can_arrive_during_forced_action",{"kind":"explicit_preference","observed_at_time_s":1.2,"arrived_at_time_s":1.4},{},"admitted")]:
        val=deepcopy(f);val.update(updates)
        actual=admit_feedback(val,target,**kwargs)
        check(name,actual==expected,{"actual":actual,"expected":expected})
    # Independent hand calculations, not an implementation of env or learner.
    check("two_context_positive_step",math.isclose(2+0.1*((1+1)/2),2.1))
    check("opposed_feedback_consensus_hold",abs((1-1)/2)<P["evidence"]["consensus_min_abs"])
    check("duplicate_id_is_one_evidence",len(set(["f1","f1"]))<P["evidence"]["min_behavioral_decisions"])
    check("same_context_insufficient",len(set(["c1","c1"]))<P["evidence"]["min_behavioral_context_groups"])
    j0=P["preferences"]["comfort_jerk_mps3"]["initial"];step=P["preferences"]["comfort_jerk_mps3"]["step"];dt=P["simulation"]["dt_s"]
    contrast=((j0+step)-(j0-step))*dt
    check("comfort_local_contrast_not_permanently_suppressed",contrast>P["evidence"]["local_action_contrast_floor_mps2"],{"analytic_contrast":contrast})
    check("fully_projected_actions_uninformative",abs(-1.6-(-1.6))<P["evidence"]["local_action_contrast_floor_mps2"])
    # Analytic controller terms in a non-binding state (g=20, v=15).
    base=.4*(20-15)+.2*min(0,20-2-15*2)
    more_gap=.4*(20-15)+.2*min(0,20-2-15*2.1)
    more_progress=.4*(20.5-15)+.2*min(0,20-2-15*2)
    check("following_margin_changes_control_term",math.isclose(base,-.4) and math.isclose(more_gap,-.7))
    check("progress_changes_control_term",math.isclose(more_progress,-.2) and more_progress>base)
    observed_headway=30/15
    check("external_behavior_target_distinguishes_preferences",abs(observed_headway-2)/2.5==0 and abs(observed_headway-3)/2.5==.4)
    nearest=sorted([1]*100+[100]*100)[math.ceil(.95*200)-1]
    check("pooled_p95_100_not_mean_50_5",nearest==100)
    check("source_frames_100_to_150",150-100==50 and (150-100)/25==2)
    check("unknown_usage_holds_next_token_budget",not (0+1+1<=1))
    check("one_metre_closing_has_no_safe_acceleration",1-(20*.2+.5*(-1.6)*.2**2)<2)
    check("temporary_expiry_is_right_open",not (10<=12<12))
    e=json.loads((HERE/"prior-exposure-manifest.json").read_text())
    a={r["trajectory_group_id"] for r in e["development_instances"] if r["role"]=="adaptation"}
    b={r["trajectory_group_id"] for r in e["development_instances"] if r["role"]=="development_evaluation"}
    check("development_trajectory_identities_disjoint",not a&b and len(a)==len(b)==3)
    check("no_formal_holdout_falsely_sealed",e["holdout_candidates"]["status"]=="NOT_GENERATED_NOT_SEALED")
    check("legacy_matrices_all_ineligible",len(e["legacy_matrices"])==17 and all(not r["new_primary_eligible"] for r in e["legacy_matrices"]))
    chain=json.loads((HERE/"enabled-call-chain.json").read_text())
    check("existing_call_chain_source_hashes",all(hashlib.sha256((ROOT/r["path"]).read_bytes()).hexdigest()==r["sha256"] for r in chain["existing_components"]))
    check("planned_runtime_not_claimed_existing",all(not r["exists_now"] for r in chain["planned_components"]))
    ep=json.loads((HERE/"engineering-validation-plan.json").read_text())
    keys=[k for r in ep["issues"] for k in r["original_evidence_keys"]]
    check("all17_findings_and20_counterexamples_mapped",len(ep["issues"])==17 and len(keys)==len(set(keys))==20)
    check("six_architecture_controls_retained",len(ep["architecture_controls"])==6)
    refs=json.loads((HERE/"references.json").read_text())["sources"]
    check("direct_neighbors_and_risk_sources",{r["id"] for r in refs}>={"RESPOND","DMW","SubjectiveRiskIRL","DriveCoT","DiLu","DRF","RSS"})
    provenance=json.loads((HERE/"input-provenance.json").read_text())
    src=json.loads((ROOT/provenance["source_identity"]["path"]).read_text())
    check("all186_original_sources_tests_scripts_unchanged",all(hashlib.sha256((ROOT/p).read_bytes()).hexdigest()==h for p,h in src.items()))
    summary={"scope":"W0 specification/schema examples and independent hand calculations; no runtime behavior/experiment acceptance",
        "result":"PASS" if all(r["passed"] for r in RESULTS) else "FAIL","checks":RESULTS,
        "passed":sum(r["passed"] for r in RESULTS),"total":len(RESULTS),"real_network_calls":0,"business_sources_changed":False}
    return summary

if __name__=="__main__":
    result=run()
    if len(sys.argv)>1:
        Path(sys.argv[1]).write_text(json.dumps(result,ensure_ascii=False,indent=2,allow_nan=False)+"\n")
    print(json.dumps({k:v for k,v in result.items() if k!="checks"},ensure_ascii=False))
    raise SystemExit(0 if result["result"]=="PASS" else 1)
