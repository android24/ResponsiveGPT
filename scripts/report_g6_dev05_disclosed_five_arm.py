"""Replay the five disclosed arms, preserving every planned position on a stopped batch."""
import json
from pathlib import Path
import sys

from responsivegpt.domain.preference_state import content_hash
from responsivegpt.evaluation.preference_fixed_windows import WINDOWS
from responsivegpt.application.pattern_preference_baseline import VERSION as PATTERN
from responsivegpt.infrastructure.execution_store import unpack_body
from scripts import g6_dev05_bound_evaluation as bound
from scripts.audit_g6_dev05_evaluator_handoff import guard
from scripts.g6_dev05_sdk_supervisor import connection
from tests.g6_disclosed_five_arm import verify_study
from tests.g6_disclosed_full_runner import read, public_goal


owner, ev = bound.owner, bound.ev


def stopped_row(root, slot, terminal):
    if terminal.startswith("NOT_STARTED"):
        owner.require(not root.exists(),"unstarted slot has runtime artifacts")
    windows = [dict(window_s=list(w),status="unavailable",loss=None) for w in WINDOWS]
    outcome = read(root,"disclosed-study-outcome.json") if (root/"disclosed-study-outcome.json").is_file() else {}
    row = dict(slot=slot["slot_id"],arm=slot["arm"],terminal=terminal,qualified=False,
               source_frames=outcome.get("source_frames"),native_status=outcome.get("status"),windows=windows,loss=None)
    if (root/"disclosed-score.json").is_file():
        score=read(root,"disclosed-score.json")
        owner.require(outcome.get("arm")==slot["arm"] and score["run_id"]==outcome["run_id"] and
                      [w["window_s"] for w in score["windows"]]==[list(w) for w in WINDOWS],
                      "foreign stopped score")
        row["windows"]=[dict(window_s=w["window_s"],status=w["status"],loss=w["preference_loss"]) for w in score["windows"]]
    return row


def pattern_actions(decisions):
    matched = applied = changed = 0
    for d in decisions:
        selected = d["pattern_memory"]["selected"]
        matched += int(selected is not None)
        if selected is not None and d["native_status"] == "valid":
            native = d["native_control_proposal"]
            expected = dict(native,longitudinal_bias_mps2=selected["preferred_bias_mps2"])
            owner.require(d["control_policy_source"] == PATTERN and d["control_proposal"] == expected,
                          "selected pattern did not reach the control proposal")
            applied += 1
            changed += int(expected != native)
        else:
            owner.require(d["control_policy_source"]=="native_control" and "native_control_proposal" not in d,
                          "unmatched or invalid decision used a pattern")
    return dict(matched=matched,applied=applied,changed_from_native=changed)


def accepted(root,slot,batch,witness):
    raw=owner.receipt.read(root/ev.CLAIM)
    claim=json.loads(raw)
    body=claim["body"]
    key=bytes.fromhex(claim["evaluator_key"])
    msg=bytes.fromhex(witness["delegation_message"])
    owner.check_signature(bytes.fromhex(witness["authority_key"]),msg,bytes.fromhex(claim["delegation_signature"]))
    owner.check_signature(key,ev.message(body),bytes.fromhex(claim["signature"]))
    prefix=ev.DOMAIN+b"delegate\x00"
    owner.require(msg.startswith(prefix),"foreign delegation domain")
    grant=json.loads(msg[len(prefix):])
    cfg=read(root,"config.json")
    user,=cfg["users"]
    goals=public_goal(user)
    identity=ev.evaluator_identity(slot["unit_id"],ev.GOALS[slot["unit_id"]],unit=body["unit"],user=user,targets=goals)
    signed=read(root,"disclosed-bound-export.json")
    marker=read(root,"run_identity.json")
    owner.require(grant["evaluator_key"]==key.hex() and grant["goals"]==ev.GOALS and
                  grant["draw"]==body["draw"]==ev.review.prepared.RECEIPT and
                  grant["release"]==body["release"]==batch["authorization_sha256"] and grant["grant"]==body["grant"] and
                  body["plan"]==batch["plan_sha256"] and body["purpose"]=="disclosed_evaluator_only" and
                  body["slot"]==slot["slot_id"] and body["arm"]==slot["arm"] and body["user"]==user and
                  body["fixture_commitment"]==ev.GOALS[slot["unit_id"]] and body["program"]==cfg["feedback_program"] and
                  body["marker_sha256"]==owner.digest(owner.receipt.read(root/"run_identity.json")) and
                  marker["identity_hash"]==body["run_identity"] and marker["run_id"]==body["run_id"],"foreign signed arm")
    score=verify_study(root,marker["run_id"],marker["identity_hash"],slot)
    handoff=read(root,bound.TRANSFER)
    owner.require(all(signed[k]==v for k,v in handoff.items()) and signed["target_identity"]==body["target_identity"]==
                  identity==score["target_identity"] and signed["claim_sha256"]==owner.digest(raw) and
                  signed["run_id"]==score["run_id"] and signed["evaluation_context"]==body["context"]==score["evaluation_context"]
                  and signed["frozen_score_sha256"]==content_hash(score),"foreign frozen export")
    _,counts=bound.journal(root,score["run_id"],identity)
    replay=bound.replay_frozen_receipts(root/"evaluation/scores.sqlite",root/"trajectory.jsonl.gz",user,goals)
    owner.require(counts==signed["score_receipts_by_episode"] and replay==signed["frozen_online_scores_replayed"] and
                  [w["window_s"] for w in score["windows"]]==[list(w) for w in WINDOWS],"frozen receipt mismatch")
    study=read(root,"study.json")
    shared=content_hash(dict(cfg={k:v for k,v in cfg.items() if k not in ("g6_binding","reasoning_mode","update_rule")},
                             model=cfg["g6_binding"]["binding"],study={k:v for k,v in study.items() if k!="arm"}))
    policy=read(root,"disclosed-policy.json")
    if slot["arm"]=="respond_pattern_plus_transparent":
        with connection(root/"execution.sqlite") as db:
            actions=pattern_actions(unpack_body(raw)["payload"]["decision"] for raw, in
                                    db.execute("SELECT body FROM phases WHERE phase='after_reactive'"))
        owner.require(actions["matched"]==policy["pattern_matches"],"pattern replay mismatch")
        policy["pattern_actions"]=actions
    return dict(slot=slot["slot_id"],arm=slot["arm"],run_id=marker["run_id"],terminal="COMPLETED",qualified=True,
                source_frames=900,frozen_frames=score["safety"]["observed_frames"],online_scores_replayed=replay,
                shared_settings=shared,target_identity=identity,evaluation_context=body["context"],
                policy=policy,status=score["status"],loss=score["preference_loss"],
                windows=[dict(window_s=w["window_s"],status=w["status"],loss=w["preference_loss"]) for w in score["windows"]])


def report(folder,witness):
    batch=read(folder,"batch-status.json")
    plan=read(folder,"development-plan.json")
    order=[uid+"__"+a for uid in owner.routing.UNITS for a in owner.routing.ARMS]
    owner.require(plan["scope"]==owner.routing.SCOPE and batch["execution_kind"]=="OFFLINE_SDK_PROBE" and
                  batch["research_slots"]==batch["external_requests"]==0 and
                  owner.digest(owner.receipt.read(folder/"development-plan.json"))==batch["plan_sha256"] and
                  [s["slot_id"] for s in plan["slots"]]==[s["slot_id"] for s in batch["runs"]]==order,"wrong batch roster")
    rows=[]
    for s,t in zip(plan["slots"],batch["runs"],strict=True):
        owner.routing.select(plan["scope"],s)
        if s["unit_id"]!=next(iter(owner.routing.UNITS)):continue
        root=folder/"runs"/s["slot_id"]
        rows.append(accepted(root,s,batch,witness) if t["status"]=="COMPLETED" else stopped_row(root,s,t["status"]))
    good=[r for r in rows if r["qualified"]]
    owner.require(len({r["run_id"] for r in good})==len(good) and all(len({r[k] for r in good})<=1
                  for k in ("shared_settings","target_identity","evaluation_context")),"unmatched five-arm comparison")
    return dict(scope="first_disclosed_unit_engineering_only",declared_arms=len(rows),verified_arms=len(good),
                research_slots=0,external_requests=0,scientific_support="NOT_EVALUATED",rows=rows)


if __name__=="__main__":
    sys.addaudithook(guard)
    print(json.dumps(report(Path(sys.argv[1]).resolve(),json.loads(Path(sys.argv[2]).read_bytes())),
                     indent=2,sort_keys=True,allow_nan=False))
