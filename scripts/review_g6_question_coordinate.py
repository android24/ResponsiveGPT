"""Scorer-side G6 review: outcome-neutral, no policy or transport execution."""
from collections import Counter
from copy import deepcopy
import json

from scripts import prepare_g6_question_coordinate as plan
from scripts import review_g6_commit_permission as shared
from responsivegpt.domain.preference_state import PARAMETERS, content_hash
from responsivegpt.evaluation.g6_sc1_batch import read, require, rows, body
from responsivegpt.evaluation.preference_fixed_windows import WINDOWS, _physical_row
from responsivegpt.simulation.feedback_evaluator import ControlledEvaluator

SPEED = plan.parent.SPEED
SLOTS = (0,60,120,180,300,360,420,480)


def information(req, answer):
    if answer is None:
        return 0, ("NO_RESERVATION" if req is None else "NO_DUE_QUESTION")
    if answer["dimension"] != SPEED:
        return 0, "OTHER_DIMENSION"
    return (1,"SIGNED_SPEED") if answer["direction"] else (0,"NEUTRAL_SPEED")


def joint(cells):
    require(set(cells) == {"c01","c02"}, "incomplete enrollment")
    ds = [v["delta_I"] for v in cells.values() if v is not None]
    status = ("INCOMPLETE" if len(ds)<2 else "PREDICTION_MET" if min(ds)>=0 and max(ds)>0
              else "PREDICTION_NOT_MET")
    return dict(enrolled=2, observed_pairs=len(ds), status=status, cells=cells)


def pair(a,b):
    by_arm = {r["question_arm"]:r for r in (a,b)}
    require(set(by_arm)=={"native","speed"} and a["run_id"]!=b["run_id"] and a["cell"]==b["cell"]
            and a["matched"]==b["matched"], "unmatched histories or ownership")
    a,b = by_arm["native"],by_arm["speed"]
    if a["matched"]["cut"] == 900:
        require(a["answer"]==b["answer"] and a["versions"]==b["versions"] and a["windows"]==b["windows"],
                "same question or no question diverged")
    x,y = a["loss"],b["loss"]
    return dict(native_I=a["I"],speed_I=b["I"],delta_I=b["I"]-a["I"],
                D=None if x is None or y is None else y-x)


def review(root,entry,cfg,initial,goals,source):
    user, = cfg["users"]
    arm = entry["question_arm"]
    q,summary,cap,owner,binding,cache,study,private = (read(root/name) for name in (
        "question.json","summary.json","freeze-capsule.json","run_identity.json","persistent-permission.json",
        "sc1-cache-v2.json","study.json","evaluation/targets.json"))
    rid = owner["run_id"]
    pref,journal,slow,ev = (root/name for name in ("preferences.sqlite","execution.sqlite","slow.sqlite","evaluation/scores.sqlite"))
    require(all(v["run_id"]==rid for v in (q,summary,cap,binding,cache)) and q["arm"]==arm and
            binding["permission"]=="allow" and binding["identity_hash"]==owner["identity_hash"]==content_hash(owner["identity"])
            and plan.audit.identity(owner["identity"]["source"])==source and cfg==read(root/"config.json")==owner["identity"]["config"]
            and study==owner["identity"]["study"] and study["evaluation_initial"]==initial and private["targets"]==goals
            and cache["method"]==shared.method_namespace("B",SPEED) and cache["semantic_key"]==content_hash(cache["method"])
            and binding["base_sha256"]==plan.audit.sha(root/"sc1-cache-v2.json"),"input, source, owner or method drift")
    for db in (journal,slow,ev):
        row, = rows(db,"SELECT body FROM owner")
        o = json.loads(row["body"])
        require(o["run_id"]==rid and (db!=ev or o["target_identity"]==private["identity"]==
                content_hash(dict(targets=goals,program="P1"))), "foreign ledger")
    require(dict(rows(pref,"SELECT key,value FROM meta"))["run_id"]==rid and cap["writer_token_revoked"]
            and q["frozen_denials"]==2 and summary["technical_complete"] and summary["source_frames"]==900
            and summary["frozen_state_checks"]==300 and summary["frozen_store_unchanged"]
            and cap["preference_store_sha256"]==plan.audit.sha(pref) and read(root/"worker_state.json")["status"]=="stopped",
            "incomplete or frozen-state drift")
    def phase(k):
        return {r["frame_id"]:body(r) for r in rows(journal,"SELECT * FROM phases WHERE phase='"+k+"'")}
    checked,out,fast = map(phase,("checked","outcome","before_reactive"))
    require(set(checked)==set(out)==set(range(900)) and set(fast)==set(range(0,900,5)), "frame gaps")
    learner = {r["feedback_id"]:body(r) for r in rows(pref,"SELECT * FROM feedback")}
    ingestion = {}
    for r in rows(pref,"SELECT action,body FROM audits WHERE action IN ('feedback_pending','feedback_no_change','feedback_held')"):
        item=json.loads(r["body"]); fid=item["feedback_id"]
        require(fid not in ingestion,"duplicate ingestion")
        ingestion[fid]=(r["action"].removeprefix("feedback_"),item)
    deliveries = {r["feedback_id"]:r for r in rows(ev,"SELECT * FROM deliveries")}
    receipts = {r["decision_id"]:body(r) for r in rows(ev,"SELECT * FROM receipts")}
    req,gen = deepcopy(q["request"]),q["generated"]
    due = None
    tasks = [(body(r),r) for r in rows(slow,"SELECT * FROM tasks")]
    task_by_id={t["task_id"]:t for t,_ in tasks}
    reservations = sorted((t for t,_ in tasks if t["payload"].get("required_conclusions",{}).get("eligibility")
                          =="long_term_setting_not_confirmed"),key=lambda t:t["snapshot"]["source_time_s"])
    require(bool(reservations)==bool(req), "reservation missing or invented")
    if req:
        t = reservations[0]
        ids = t["payload"]["required_conclusions"]["feedback_ids"]
        require(req["user"]==user and req["run_id"]==rid and req["at_s"]==t["snapshot"]["source_time_s"] and
                req["version"]==t["snapshot"]["profile_version"] and req["profile_hash"]==t["snapshot"]["profile_hash"]
                and req["evidence"]==sorted(ids) and all(learner[i]["dimension"]==req["dimension"] and
                learner[i]["direction"]==req["sign"] for i in ids) and req["slot"]==
                next((s for s in SLOTS if s/5>req["at_s"]),None), "unbound native candidate")
        s=req["slot"]
        if s is not None:
            snap=checked[s]["effective_snapshot"]
            if (snap["user_id"],snap["profile_version"],snap["profile_hash"])==(user,req["version"],req["profile_hash"]):
                due=s
    asked = ("progress_speed_mps" if arm=="speed" else req["dimension"]) if due is not None else None
    require((gen is not None)==(due is not None), "missing/unexpected question")
    answer = None
    expected, feedback = {}, {}
    physical_windows={}
    for f in (*SLOTS,600,660,720,780):
        p2 = f==due
        model = ControlledEvaluator(goals,program="P2" if p2 else "P1")
        d = f"episode:{f//300}:frame:{f}"
        snap = checked[f]["effective_snapshot"]
        w = model.score(user,[out[i]["execution"] for i in range(f,f+15)],required_frames=15)
        r=receipts[d]
        require(r["score"]==w and r["source_snapshot_hash"]==snap["effective_hash"] and r["scored_at_time_s"]==(f+15)/5,
                "independent score mismatch")
        event=model.feedback(user_id=user,decision_id=d,source_snapshot=snap,window_score=w,observed_at_s=(f+15)/5,
                             query_index=sorted(PARAMETERS).index(asked) if p2 else 0)
        if event is None:
            continue
        fid=event["feedback_id"]
        row=deliveries[fid]
        res=json.loads(row["result"])
        expected[fid]=event
        require(body(row)==event and row["arrived_at"]==event["arrived_at_time_s"]==(f+16)/5,"delivery mismatch")
        if f<600:
            feedback[fid]=event
            require(res["status"]!="withheld_frozen_evaluation","adaptation delivery withheld")
            status,ingested=ingestion[fid]
            if status=="pending":
                if res["status"] in ("queued","busy"):
                    require(res.get("task_id") in task_by_id,"delivery has no native task")
                    at=task_by_id[res["task_id"]]["snapshot"]["source_time_s"]
                    require(at==event["arrived_at_time_s"] if res["status"]=="queued" else at<=event["arrived_at_time_s"],
                            "task acknowledgement clock")
                else:
                    require(res==dict(status="held",reason="no_new_eligible_evidence"),"unexplained pending delivery")
            else:
                require(res==dict(status=status,reason=ingested["reason"],profile_version=ingested["profile_version"]),
                        "ingestion acknowledgement mismatch")
            if not p2:
                physical=[out[i]["execution"]["outcome"] for i in range(f,f+15)]
                signature=content_hash([[v[k] for k in ("before","after","actual_accel_mps2","actual_jerk_mps3",
                                                         "lead_actual_accel_mps2")] for v in physical])
                physical_windows.setdefault(signature,[]).append(dict(source=f,context=snap["context_group_id"]))
        else:
            require(res["status"]=="withheld_frozen_evaluation","frozen feedback accepted")
        if p2:
            answer=event
            require(gen["question"]==dict(start=f,candidate=req["dimension"],asked=asked) and gen["frame"]==f+14 and
                    gen["event_sha256"]==content_hash(event) and gen["route"]==
                    ("native_attestation" if req["dimension"]==asked else "information_only"),"unbound P2")
    require(set(expected)==set(deliveries) and feedback==learner and set(ingestion)==set(learner)
            and sorted(learner)==cap["feedback_ids"], "feedback budget or binding")
    attested = (dict(slot=due,id=answer["feedback_id"],digest=content_hash(answer),sign=answer["direction"])
                if answer and req["dimension"]==asked else None)
    require(attested==q["attested"],"native attestation mismatch")
    decisions={}
    if answer:
        for t,row in tasks:
            if any(i.get("feedback_hash")==content_hash(answer) for i in t["payload"].get("evidence",[])):
                require(t["snapshot"]["source_time_s"]>=answer["arrived_at_time_s"] and row["status"] in ("collected","stale"),
                        "P2 task not accounted for")
                decisions["slow:"+t["task_id"]]=dict(eligibility=t["payload"]["required_conclusions"]["eligibility"],
                                                    result=json.loads(row["result"]))
    writes=[json.loads(r["body"]) for r in rows(pref,"SELECT body FROM audits WHERE action='proposal_committed'")]
    versions={r["version"]:json.loads(r["body"]) for r in rows(pref,"SELECT * FROM versions")}
    base=cfg["initial_preferences"][user]
    want={0:base}
    if writes:
        rec,=writes
        p,result=rec["proposal"],rec["result"]
        step=p["delta"]
        require(attested and decisions.get(p["proposal_id"])==dict(eligibility="permitted",result=result)
                and p["dimension"]==asked and attested["sign"]==req["sign"]
                and step==attested["sign"]*PARAMETERS[asked][3] and p["feedback_ids"]==p["evidence_ids"]==[attested["id"]]
                and result["scope"]=="persistent",
                "unauthorized write")
        if result["persistent_changed"]:
            lo,hi,*_=PARAMETERS[asked]
            want[1]={**base,asked:min(hi,max(lo,base[asked]+step))}
        stored,=[r for r in rows(pref,"SELECT * FROM proposals") if r["proposal_id"]==p["proposal_id"]]
        require(stored["body_hash"]==content_hash(p) and json.loads(stored["result"])==result, "write receipt drift")
    require(versions==want and cap["state"]["values"]==want[max(want)] and cap["state"]["version"]==max(want),"hidden profile change")
    if len(versions)>1:
        first=min(f for f in checked if checked[f]["effective_snapshot"]["profile_version"]==1)
        require(round(answer["arrived_at_time_s"]*5)<=first<600 and all(checked[f]["effective_snapshot"]["profile_version"]
                ==int(f>=first) for f in checked), "write outside adaptation or before answer")
    # If the question does not differ between arms, compare all 900 frames, not just the reservation prefix.
    cut=due+16 if due is not None and req["dimension"]!=SPEED else 900
    frames=[]; safety=Counter(); active=[]
    for f in range(900):
        ex,c=out[f]["execution"],checked[f]
        s=c["effective_snapshot"]
        require(s["values"]==versions[s["profile_version"]] and s==ex["sc1"]["base_snapshot"] and
                ex["sc1"]["arm"]=="B" and ex["sc1"]["coordinate"]==SPEED and ex["effective_snapshot"]["values"]==
                {**s["values"],SPEED:s["values"][SPEED]+ex["sc1"]["offset"]} and
                (f not in fast or fast[f]["payload"]["snapshot"]==s),"wrong control snapshot")
        if f>=600:
            require(s["profile_hash"]==cap["state"]["content_hash"] and not ex["sc1"]["offset"],"frozen control drift")
        if ex["sc1"]["offset"]:
            active.append(f)
        require(_physical_row(ex,user).source_frame==f,"physical frame mismatch")
        safety.update(dict(observed=1,collision=int(ex["outcome"]["collision"]),
                hard_violation=ex["decision_result"]["compliance"]=="violation",unknown=ex["risk"]["validity"]!="valid",
                infeasible=ex["risk"]["feasibility"]=="known_infeasible",
                intervention="common_constraint_projection" in ex["controller"]["intervention_reasons"]))
        if f<cut:
            shared.normalize_owner(c,rid); shared.normalize_owner(ex,rid)
            for k in ("before","after"):
                del ex["contract_outcome"][k]["clock"]["wall_arrival_s"]
            if f in fast:
                del fast[f]["payload"]["clock"]["wall_arrival_s"]
            frames.append(content_hash([f,c,ex,fast.get(f)]))
    require(not safety["collision"],"collision stop")
    slow_prefix={}
    inputs=read(root/"candidate-windows.json")["inputs"]
    for t,_ in tasks:
        if t["snapshot"]["source_time_s"]*5>=cut:
            continue
        for i in t["payload"].get("evidence",[]):
            if qual:=i.get("window_qualification"):
                data=deepcopy(inputs[i["feedback"]["feedback_id"]])
                require(qual["input_hash"]==content_hash(data),"unbound slow evidence")
                shared.normalize_owner(data,rid)
                qual["input_hash"]=content_hash(data)
        slow_prefix[t["task_id"]]=t
    shared.normalize_owner(req,rid)
    frozen=[]
    for lo,hi in WINDOWS:
        w=[out[f]["execution"] for f in range(600,900) if lo<=out[f]["execution"]["outcome"]["episode_time_s"]<hi]
        frozen.append(dict(episode_id="episode:2",window_s=[lo,hi],score=model.score(user,w,required_frames=round((hi-lo)*5))))
    require(frozen==[w for w in summary["declared_preference_windows"] if w["episode_id"]=="episode:2"],"frozen score mismatch")
    cost=summary["cost"]
    models=Counter(json.loads(line)["request"]["model"] for line in (root/"provider_calls.jsonl").read_text().splitlines())
    require(not cost["unresolved_requests"] and not cost["failures"] and set(models)<={"contract-local-v1","contract-embedding-v1"}
            and sum(models.values())==cost["attempts"]<=cfg["run_limits"]["max_attempts"] and
            cost["total_tokens"]<=cfg["run_limits"]["max_tokens"], "nonlocal or over budget")
    I,reason=information(req,answer)
    return dict(slot=entry["slot"],cell=entry["evaluator_cell"],question_arm=arm,run_id=rid,I=I,reason=reason,
                answer=answer,p2_tasks=decisions,writes=writes,versions=versions,windows=frozen,loss=shared.score.frozen_loss(frozen),
                repeated_physical_windows=[group for group in physical_windows.values() if len(group)>1],
                safety=safety,active_frames=active,cost=cost,adaptation_feedback=len(learner),frozen_checks=300,
                matched=dict(cut=cut,frames=content_hash(frames),tasks=content_hash(slow_prefix),request=req,
                    cache=cache["semantic_key"],config=content_hash([cfg,initial,goals]),
                    delivery=content_hash({k:v for k,v in expected.items() if v["arrived_at_time_s"]*5<cut})))
