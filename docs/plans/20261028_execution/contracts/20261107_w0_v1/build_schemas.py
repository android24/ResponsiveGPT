"""Build versioned interface schemas and deterministic contract fixtures."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path

HERE=Path(__file__).resolve().parent
if (HERE/"manifest.json").exists(): raise RuntimeError("sealed")
P=json.loads((HERE/"parameters.json").read_text())
V=P["schema_version"]
def obj(props,required=None): return {"type":"object","properties":props,"required":list(props) if required is None else required,"additionalProperties":False}
def text(): return {"type":"string","minLength":1}
def num(lo=None,hi=None):
    x={"type":"number"}
    if lo is not None:x["minimum"]=lo
    if hi is not None:x["maximum"]=hi
    return x
def integer():return {"type":"integer","minimum":0}
def enum(*values):return {"enum":list(values)}
def nullable(x):return {"anyOf":[x,{"type":"null"}]}
def array(x):return {"type":"array","items":x,"uniqueItems":True}
def ref(name):return {"$ref":"#/$defs/"+name}
def versioned(props):return obj({"schema_version":{"const":V},**props})
H={"type":"string","pattern":"^[0-9a-f]{64}$"}
DIM=list(P["preferences"])
preferences=obj({d:num(c["minimum"],c["maximum"]) for d,c in P["preferences"].items()})
defs={}
defs["ObservationClock"]=versioned({"source_frame":integer(),"source_time_s":num(0),"frame_rate_hz":nullable(num(0.000001)),"wall_arrival_s":num(0)})
defs["TrafficObservation"]=versioned({"clock":ref("ObservationClock"),"ego_x_m":nullable(num()),"lead_x_m":nullable(num()),
    "gap_m":nullable(num()),"ego_speed_mps":nullable(num(0)),"lead_speed_mps":nullable(num(0)),
    "a_prev_mps2":nullable(num(-8,2)),"validity":enum("valid","invalid","unknown")})
defs["PreferenceState"]=versioned({"user_id":text(),"version":integer(),"content_hash":H,"values":preferences})
defs["FeedbackEvent"]=versioned({"feedback_id":text(),"user_id":text(),"target_decision_id":text(),
    "observed_at_time_s":num(0),"arrived_at_time_s":num(0),"source":enum("controlled_simulation","model_inference"),
    "kind":enum("behavior_comparison","explicit_preference","environment_notice"),
    "scope":enum("persistent","temporary","environment","uncertain"),"dimension":nullable(enum(*DIM)),
    "direction":enum(-1,0,1),"expires_at_time_s":nullable(num(0)),"raw_text":{"type":"string"}})
defs["UpdateProposal"]=versioned({"proposal_id":text(),"user_id":text(),"source_profile_version":integer(),
    "source_snapshot_hash":H,"feedback_ids":array(text()),"evidence_ids":array(text()),
    "update_decision":enum("hold","temporary_override","propose_persistent_update","uncertain"),
    "dimension":nullable(enum(*DIM)),"delta":num(),"expires_at_time_s":nullable(num(0)),"summary":{"type":"string","maxLength":600}})
defs["EffectiveSnapshot"]=versioned({"snapshot_id":text(),"user_id":text(),"profile_version":integer(),
    "profile_hash":H,"intent_version":integer(),"risk_version":text(),"context_group_id":text(),
    "source_time_s":num(0),"effective_hash":H,"values":preferences,"composition_reasons":array(text())})
defs["ControlProposal"]=versioned({"decision_id":text(),"user_id":text(),"snapshot_hash":H,
    "longitudinal_bias_mps2":num(-1,1)})
defs["RiskContext"]=versioned({"user_id":text(),"source_frame":integer(),"model_version":{"const":"longitudinal_braking_constraint_v1"},
    "risk_level":enum("low","medium","high","unknown"),"shortfall":nullable(num(0)),
    "feasibility":enum("known_feasible","known_infeasible","unknown"),"feasible_accel_interval":nullable({"type":"array","items":num(-8,2),"minItems":2,"maxItems":2}),
    "validity":enum("valid","invalid","unknown"),"reasons":array(text())})
defs["DecisionResult"]=versioned({"decision_id":text(),"user_id":text(),"snapshot_hash":H,"source_time_s":num(0),
    "native_status":enum("valid","invalid_response","unknown"),"execution_status":enum("candidate_only","executed","fallback","best_effort_infeasible","unknown_fallback","invalid"),
    "raw_response_sha256":H,"candidate_accel_mps2":nullable(num(-8,2)),"final_accel_mps2":nullable(num(-8,2)),
    "compliance":enum("compliant","violation","unknown"),"intervention_reasons":array(text())})
defs["ExecutionOutcome"]=versioned({"decision_id":text(),"user_id":text(),"snapshot_hash":H,
    "before":ref("TrafficObservation"),"after":ref("TrafficObservation"),"actual_accel_mps2":num(-8,2),
    "collision":{ "type":"boolean"},"termination":enum("running","collision","time_limit_survival","invalid","resource_limit")})
defs["RequestAttempt"]=versioned({"attempt_id":text(),"logical_request_id":text(),"run_id":text(),"call_identity_hash":H,
    "state":enum("prepared","dispatch_started","response_recorded","parsed","invalid_response","unknown"),
    "usage_status":enum("not_sent","known","unknown"),"known_tokens":nullable(integer()),"reserved_tokens":integer(),
    "response_sha256":nullable(H),"latency_ms":nullable(num(0)),"latency_status":enum("observed","unknown","censored","not_sent")})
defs["MetricObservation"]=versioned({"metric_version":text(),"metric":text(),"unit":text(),"value":nullable(num()),
    "status":enum("observed","invalid","unknown","censored","not_applicable","not_computable"),
    "valid_count":integer(),"total_count":integer(),"window_start_s":num(0),"window_end_s":num(0)})
defs["RunIdentity"]=versioned({"run_id":text(),"method_version":{"const":P["method_version"]},"source_sha256":H,
    "config_sha256":H,"metric_version":text(),"protocol_version":text(),"mode":enum("engineering","adapt_then_freeze","online_predict_then_feedback"),
    "max_paid_requests":integer(),"resume_run_id":nullable(text())})
defs["SelectionManifest"]=versioned({"source_sha256":H,"start_index":integer(),"end_index":nullable(integer()),
    "shard_id":nullable(integer()),"num_shards":nullable(integer()),"selected_ids":array(text()),
    "adaptation_ids":array(text()),"evaluation_ids":array(text()),"order_seed":integer()})
defs["HiddenTarget"]=versioned({"user_id":text(),"target_family":enum("P1","P2"),
    "h_star":num(1.0,3.5),"j_cap_star":num(0.5,3.0),"v_star":num(10,30)})
schema={"$schema":"https://json-schema.org/draft/2020-12/schema","$id":"urn:responsivegpt:contracts:v1","$defs":defs}
(HERE/"schemas.json").write_text(json.dumps(schema,ensure_ascii=False,indent=2)+"\n")

zero="0"*64
vals={d:c["initial"] for d,c in P["preferences"].items()}
S=lambda **k:{"schema_version":V,**k}
examples={
 "ObservationClock":S(source_frame=5,source_time_s=1.0,frame_rate_hz=5,wall_arrival_s=2),
 "PreferenceState":S(user_id="sim-A",version=0,content_hash=zero,values=vals),
 "FeedbackEvent":S(feedback_id="f-1",user_id="sim-A",target_decision_id="d-1",observed_at_time_s=4,
    arrived_at_time_s=4.2,source="controlled_simulation",kind="behavior_comparison",scope="persistent",
    dimension="following_margin_s",direction=1,expires_at_time_s=None,raw_text="prefer more following margin"),
 "UpdateProposal":S(proposal_id="p-1",user_id="sim-A",source_profile_version=0,source_snapshot_hash=zero,
    feedback_ids=["f-1","f-2"],evidence_ids=["d-1","d-2"],update_decision="propose_persistent_update",
    dimension="following_margin_s",delta=0.1,expires_at_time_s=None,summary="two distinct contexts with consistent feedback"),
 "EffectiveSnapshot":S(snapshot_id="s-1",user_id="sim-A",profile_version=0,profile_hash=zero,intent_version=0,
    risk_version="longitudinal_braking_constraint_v1",context_group_id="constant_init_15_18_40",source_time_s=1,
    effective_hash=zero,values=vals,composition_reasons=["persistent_values"]),
 "ControlProposal":S(decision_id="d-1",user_id="sim-A",snapshot_hash=zero,longitudinal_bias_mps2=0),
 "RiskContext":S(user_id="sim-A",source_frame=5,model_version="longitudinal_braking_constraint_v1",risk_level="unknown",
    shortfall=None,feasibility="unknown",feasible_accel_interval=None,validity="unknown",reasons=["missing_observation"]),
 "DecisionResult":S(decision_id="d-1",user_id="sim-A",snapshot_hash=zero,source_time_s=1,native_status="invalid_response",
    execution_status="fallback",raw_response_sha256=hashlib.sha256(b"{}").hexdigest(),candidate_accel_mps2=None,
    final_accel_mps2=0,compliance="unknown",intervention_reasons=["invalid_response"]),
 "RequestAttempt":S(attempt_id="a-1",logical_request_id="q-1",run_id="run-1",call_identity_hash=zero,state="unknown",
    usage_status="unknown",known_tokens=None,reserved_tokens=100,response_sha256=None,latency_ms=None,latency_status="unknown"),
 "MetricObservation":S(metric_version="metric_v2",metric="physical_risk_exposure",unit="index",value=None,status="unknown",
    valid_count=0,total_count=1,window_start_s=0,window_end_s=3),
 "RunIdentity":S(run_id="run-1",method_version=P["method_version"],source_sha256=zero,config_sha256=zero,
    metric_version="metric_v2",protocol_version=P["contract_version"],mode="engineering",max_paid_requests=0,resume_run_id=None),
 "SelectionManifest":S(source_sha256=zero,start_index=0,end_index=4,shard_id=0,num_shards=2,
    selected_ids=["row-0","row-2"],adaptation_ids=["row-0"],evaluation_ids=["row-2"],order_seed=0),
 "HiddenTarget":S(user_id="sim-A",target_family="P1",h_star=2,j_cap_star=1.5,v_star=20)}
examples["TrafficObservation"]=S(clock=examples["ObservationClock"],ego_x_m=0,lead_x_m=40,gap_m=40,
    ego_speed_mps=15,lead_speed_mps=18,a_prev_mps2=0,validity="valid")
after=S(clock=S(source_frame=6,source_time_s=1.2,frame_rate_hz=5,wall_arrival_s=2.2),ego_x_m=3.02,lead_x_m=43.6,
    gap_m=40.58,ego_speed_mps=15.2,lead_speed_mps=18,a_prev_mps2=1,validity="valid")
examples["ExecutionOutcome"]=S(decision_id="d-1",user_id="sim-A",snapshot_hash=zero,
    before=examples["TrafficObservation"],after=after,actual_accel_mps2=1,collision=False,termination="running")
def canon_hash(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,separators=(",",":"),allow_nan=False).encode()).hexdigest()
examples["PreferenceState"]["content_hash"]=canon_hash({"schema_version":V,"values":vals})
snapshot=examples["EffectiveSnapshot"]
snapshot["profile_hash"]=examples["PreferenceState"]["content_hash"]
snapshot["effective_hash"]=canon_hash({k:v for k,v in snapshot.items() if k!="effective_hash"})
for name,key in [("ControlProposal","snapshot_hash"),("UpdateProposal","source_snapshot_hash"),("DecisionResult","snapshot_hash"),("ExecutionOutcome","snapshot_hash")]:
    examples[name][key]=snapshot["effective_hash"]
cases=[{"id":"valid_"+name,"type":name,"value":value,"expected":"valid"} for name,value in examples.items()]
def bad(name,updates,case_id):
    value=deepcopy(examples[name]);value.update(updates)
    cases.append(dict(id=case_id,type=name,value=value,expected="invalid"))
bad("ControlProposal",{"h_star":2},"hidden_goal_in_control_rejected")
bad("EffectiveSnapshot",{"target_family":"P1"},"hidden_target_family_in_snapshot_rejected")
bad("FeedbackEvent",{"target_values":[2,1.5,20]},"hidden_target_values_in_feedback_rejected")
bad("FeedbackEvent",{"direction":"increase"},"untyped_feedback_direction_rejected")
bad("FeedbackEvent",{"user_id":""},"empty_user_rejected")
bad("ControlProposal",{"longitudinal_bias_mps2":2},"out_of_bounds_bias_rejected")
bad("PreferenceState",{"values":dict(vals,comfort_jerk_mps3=10)},"out_of_bounds_preference_rejected")
bad("ObservationClock",{"source_frame":-1},"negative_source_frame_rejected")
bad("ObservationClock",{"source_frame":True},"boolean_frame_rejected")
bad("RunIdentity",{"schema_version":"old"},"unsupported_schema_rejected")
bad("DecisionResult",{"native_status":"valid_low"},"invented_success_state_rejected")
bad("FeedbackEvent",{"source":"human"},"human_feedback_source_not_current_scope")
bad("UpdateProposal",{"update_decision":"overwrite"},"arbitrary_write_operation_rejected")
bad("SelectionManifest",{"selected_ids":["row-0","row-0"]},"duplicate_selected_ids_rejected")
empty={"id":"empty_native_response_rejected","type":"DecisionResult","value":{},"expected":"invalid"}
cases.append(empty)
(HERE/"schema-cases.json").write_text(json.dumps({"examples":examples,"cases":cases},ensure_ascii=False,indent=2)+"\n")
print(f"Built {len(defs)} schema definitions and {len(cases)} schema fixtures")
