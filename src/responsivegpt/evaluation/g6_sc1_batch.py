"""Scorer-side SC1 trace review. No controller, transport or dispatch port."""
from collections import Counter
from contextlib import closing
from importlib import import_module
import json
from math import fsum
from pathlib import Path
import sqlite3
import sys

from ..application import g6_window_candidate as r4
from ..application.effective_snapshot import EffectiveSnapshot
from ..application.g6_sc1 import ARRIVAL, FIRST, HEADWAY, SPEED, WINDOW
from ..application.g6_sc1_runner_v2 import method_namespace
from ..domain.preference_state import PARAMETERS, content_hash
from ..infrastructure.execution_store import unpack_body
from ..simulation.feedback_evaluator import ControlledEvaluator
from ..simulation.g6_sc1_score import Cell, audit_window_actions, judge_coordinate, joint_recommendation, score_window
from .preference_fixed_windows import _physical_row


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def read(path):
    return json.loads(path.read_bytes())


def rows(path, sql):
    require(path.is_file() and not Path(str(path)+"-wal").exists(), "closed journal required")
    with closing(sqlite3.connect(path.resolve().as_uri()+"?mode=ro&immutable=1", uri=True)) as db:
        db.row_factory = sqlite3.Row
        return list(db.execute(sql))


def body(row):
    obj = unpack_body(row["body"])
    require(content_hash(obj) == row["body_hash"], "journal hash mismatch")
    return obj


def replay_first(inputs):
    # The archived replay has a sibling import. Bind both modules to the sealed
    # source locations, and do not leave its import path installed in the caller.
    r4.method_contract()
    old = list(sys.path)
    try:
        sys.path[:0] = [str(r4.CLOCK), str(r4.REPLAY)]
        replay = import_module("replay")
        clock = import_module("clock_replay")
        require(Path(replay.__file__).resolve() == r4.REPLAY/"replay.py" and
                Path(clock.__file__).resolve() == r4.CLOCK/"clock_replay.py", "foreign replay module")
        return clock.replay_window(inputs["capsule"],inputs["window"],inputs["feedback"],inputs["owner"])
    finally:
        sys.path[:] = old


def verify_slot(root, *, config, target, coordinate, arm, legacy_fixture=False):
    """Reconstruct next-window loss, first directions and physical opportunity from owned raw files."""
    root = Path(root)
    owner = read(root/"run_identity.json")
    uid, = config["users"]
    profile = config["initial_preferences"][uid]
    rid = owner["run_id"]
    summary = read(root/"summary.json")
    bound = read(root/"sc1-binding.json")
    ident = bound["identity"]
    if legacy_fixture:
        require(root.resolve() == r4.ROOT/"runs/g6_fixture_20261204_sc1_runner_v1_take2"/arm,
                "legacy exception is limited to the sealed nonregistered fixture")
    require(summary["run_id"] == ident["binding"]["run_id"] == rid and ident["arm"] == arm and
            ident["coordinate"] == coordinate and content_hash(ident) == bound["sha256"] and
            owner["identity"]["config"] == read(root/"config.json") == config and
            owner["identity"]["study"]["evaluation_initial"] == config["initial"] and
            config["inference_mode"] == "offline_contract" and config["fixture_bias"] == 0, "slot binding mismatch")
    if not legacy_fixture:
        seal = read(root/"sc1-cache-v2.json")
        public_method = method_namespace(arm, coordinate)
        require(seal == dict(method=public_method, semantic_key=content_hash(public_method), run_id=rid,
                             owner_binding_sha256=r4.digest(root/"sc1-binding.json")), "v2 cache seal mismatch")
    private = read(root/"evaluation/targets.json")
    goal = {uid:target}
    require(private["targets"] == goal and private["identity"] == content_hash(dict(targets=goal,program="P1")),
            "evaluator target mismatch")
    evaluation, pref, journal = root/"evaluation/scores.sqlite", root/"preferences.sqlite", root/"execution.sqlite"
    ev_owner, = rows(evaluation,"SELECT body FROM owner")
    require(json.loads(ev_owner["body"])["run_id"] == rid and
            json.loads(ev_owner["body"])["target_identity"] == private["identity"], "wrong evaluation store")
    def phases(phase):
        return {r["frame_id"]:body(r) for r in rows(journal,f"SELECT * FROM phases WHERE phase='{phase}'")}
    base, actual = phases("checked"), {i:v["execution"] for i,v in phases("outcome").items()}
    n = len(actual)
    require(n > 0 and n == summary["source_frames"] and set(actual) == set(base) == set(range(n)),
            "lost or nonconsecutive journal")
    collision_stop = (summary["status"] == "invalid_execution_stop" and
                      actual[n-1]["outcome"]["collision"] and actual[n-1]["outcome"]["terminal"] == "collision")
    require((n == 900 and summary["technical_complete"] and summary["status"] == "technical_complete")
            or (collision_stop and n <= 900), "unexplained partial run")
    cost = summary["cost"]
    require(not cost["unresolved_requests"] and not cost["failures"] and
            cost["attempts"] <= config["run_limits"]["max_attempts"] and
            cost["total_tokens"] <= config["run_limits"]["max_tokens"], "transport or budget failure")
    models = Counter(json.loads(line)["request"]["model"] for line in (root/"provider_calls.jsonl").read_text().splitlines())
    require(set(models) <= {"contract-local-v1","contract-embedding-v1"} and sum(models.values()) == cost["attempts"],
            "unexpected provider or attempt count")
    if n > 600:
        freeze = read(root/"freeze-capsule.json")
        require(summary["frozen_store_unchanged"] and freeze["run_id"] == rid and
                summary["frozen_state_checks"] == n-600 and r4.digest(pref) == freeze["preference_store_sha256"],
                "frozen state mismatch")
        if not legacy_fixture:
            require(all(freeze[k]["sc1_study"] == seal["semantic_key"] for k in ("old_cache_context","new_cache_context")),
                    "frozen cache namespace drift")
    versions = {r["version"]:json.loads(r["body"]) for r in rows(pref,"SELECT * FROM versions")}
    require(versions[0] == profile, "initial profile mismatch")
    prefix, safety = [], Counter()
    for i in range(n):
        b, a = base[i], actual[i]
        ob = _physical_row(a,uid)
        sc, out = a["sc1"], a["outcome"]
        s, v = (EffectiveSnapshot.from_dict(x["effective_snapshot"]) for x in (b,a))
        require(i == ob.source_frame and b["observation"] == a["observation"] and sc["base_snapshot"] == s.to_dict()
                and sc["arm"] == arm and sc["coordinate"] == coordinate and sc["base_decision"] == b["decision_result"]
                and sc["control_hash"] == v.effective_hash and s.profile_hash == v.profile_hash
                and s.profile_version == v.profile_version and a["bias_origin"] == b["bias_origin"]
                and v.values == {**s.values,coordinate:s.values[coordinate]+sc["offset"]}, "altered base or control")
        if sc["offset"]:
            require(arm != "A" and ARRIVAL <= i < ARRIVAL+WINDOW and s.profile_version == 0 and
                    sc["source"] == ("P1:"+FIRST if arm == "B" else "public_window:0"), "unauthorized offset")
        else:
            require(v.effective_hash == s.effective_hash and
                    abs(out["executed_accel_mps2"]-b["decision_result"]["final_accel_mps2"]) <= 1e-9, "residual action")
        if b["bias_origin"]:
            origin = b["bias_origin"]
            at = round(origin["source_time_s"]*5)
            require(0 <= at <= i and origin["proposal"]["snapshot_hash"] == base[at]["effective_snapshot"]["effective_hash"],
                    "held proposal references a foreign control view")
        if i < ARRIVAL+WINDOW:
            require(s.values == profile and s.profile_version == 0 and b["sc1_arbiter"] ==
                    dict(frozen=False,active_intent_ids=[],explicit_veto=False), "unexpected first-window authority")
        if i < ARRIVAL:
            prefix.append(content_hash([a["observation"],s.effective_hash,a["bias_mps2"],out["executed_accel_mps2"],out["after"]]))
        safety.update(dict(collision=bool(out["collision"]), hard_violation=a["decision_result"]["compliance"]=="violation",
                           unknown=a["risk"]["validity"]!="valid", infeasible=a["risk"]["feasibility"]=="known_infeasible",
                           intervention="common_constraint_projection" in a["controller"]["intervention_reasons"],
                           terminated=bool(out["terminal"])))

    # Rebuild permitted P1/P2 from the scorer's goal and the arm's own outcomes.
    responder = {k:ControlledEvaluator(goal,program=k) for k in ("P1","P2")}
    gates, q = read(root/"cw1.json"), read(root/"candidate-windows.json")
    require(q["run_id"] == rid and q["method_hash"] == r4.METHOD,"foreign R4 receipt")
    receipts = {r["decision_id"]:body(r) for r in rows(evaluation,"SELECT * FROM receipts")}
    deliveries = {r["feedback_id"]:r for r in rows(evaluation,"SELECT * FROM deliveries")}
    learned = {r["feedback_id"]:body(r) for r in rows(pref,"SELECT * FROM feedback")}
    events = {}
    delivered_ids = set()
    for start in (0,60,120,180,300,360,420,480,600,660,720,780):
        if start+WINDOW > n:
            continue
        did = f"episode:{start//300}:frame:{start}"
        snap = base[start]["effective_snapshot"]
        request = gates["request"]
        p2 = (request is not None and start == request["slot"] and request["version"] == snap["profile_version"]
              and request["profile_hash"] == snap["profile_hash"])
        ev = responder["P2" if p2 else "P1"]
        score = ev.score(uid,[actual[f] for f in range(start,start+WINDOW)],required_frames=WINDOW)
        require(receipts[did]["score"] == score and receipts[did]["source_snapshot_hash"] == snap["effective_hash"],
                "factual score mismatch")
        event = ev.feedback(user_id=uid, decision_id=did, source_snapshot=snap, window_score=score,
                            observed_at_s=(start+WINDOW)/5,query_index=sorted(PARAMETERS).index(request["dimension"]) if p2 else 0)
        if event is None:
            continue
        fid = event["feedback_id"]
        row = deliveries[fid]
        require(body(row) == event and row["arrived_at"] == (start+ARRIVAL)/5, "false native event")
        events[fid] = event
        if start+ARRIVAL < n:
            delivered_ids.add(fid)
            require(row["result"] is not None and (learned.get(fid)==event if start<600 else
                    json.loads(row["result"])["status"]=="withheld_frozen_evaluation"), "delivery or freeze leak")
        else:
            require(row["result"] is None, "early delivery")
    require(set(events)==set(deliveries) and set(learned)=={f for f in delivered_ids if events[f]["arrived_at_time_s"]<120},
            "missing or extra feedback")
    commits = [json.loads(r["body"]) for r in rows(pref,"SELECT body FROM audits WHERE action='proposal_committed'")]
    persistent = [c for c in commits if c["result"]["scope"]=="persistent"]
    require(set(versions)==set(range(len(persistent)+1)) and len(persistent)<=1, "unauthorized version")
    if persistent:
        answer, req = gates["answer"], gates["request"]
        event = learned[answer["id"]]
        proposal = persistent[0]["proposal"]
        require(event["kind"]=="explicit_preference" and proposal["evidence_ids"]==[answer["id"]] and
                event["dimension"]==proposal["dimension"]==req["dimension"] and
                answer["digest"]==content_hash(event) and answer["sign"]==req["sign"]==event["direction"] and
                proposal["delta"]*answer["sign"]>0 and abs(proposal["delta"])<=PARAMETERS[event["dimension"]][3] and
                versions[1]=={**profile,event["dimension"]:profile[event["dimension"]]+proposal["delta"]} and
                all(base[f]["effective_snapshot"]["profile_version"]==0 for f in range(answer["slot"]+ARRIVAL)),
                "unconfirmed persistent write")
    fid = "P1:"+FIRST
    event = learned.get(fid)
    p1 = event["direction"] if event and event["dimension"]==coordinate else None
    qualification = q["qualifications"].get(fid)
    pending = [json.loads(r["body"]) for r in rows(pref,"SELECT body FROM audits WHERE action='feedback_pending'")]
    qualified = any(v["feedback_id"]==fid and v["profile_version"]==0 and v["reason"]=="window_informative" for v in pending)
    held = [json.loads(r["body"]) for r in rows(pref,"SELECT body FROM audits WHERE action='feedback_held'")]
    if any(v["feedback_id"]==fid and v["reason"]=="window_hold" for v in held):
        require(qualification is not None,"missing held qualification")
    if qualification is not None:
        inputs = q["inputs"][fid]
        require(inputs["feedback"]==event and inputs["owner"]["run_id"]==rid and inputs["capsule"]["run_id"]==rid and
                qualification["method_hash"]==r4.METHOD and qualification["input_hash"]==content_hash(inputs) and
                qualification["result_hash"]==content_hash(qualification["result"]) and
                qualification["result"]==replay_first(inputs) and
                qualified==(qualification["result"]["status"]=="informative"), "unbound qualification")
    if qualified:
        require(qualification is not None and qualification["result"]["status"]=="informative"
                and qualification["result"]["direction"]==event["direction"] and
                qualification["result"]["coordinate"]==event["dimension"], "missing informative receipt")
    road = 0
    if n >= WINDOW and all(actual[i]["risk"]["validity"]=="valid" for i in range(WINDOW)):
        after = [actual[i]["outcome"]["after"] for i in range(WINDOW)]
        if coordinate==SPEED or all(v["ego_speed_mps"]>1 for v in after):
            observed = [v["ego_speed_mps"] if coordinate==SPEED else (v["lead_x_m"]-v["ego_x_m"])/v["ego_speed_mps"] for v in after]
            diff = profile[coordinate]-fsum(observed)/WINDOW
            road = int(diff>1e-9)-int(diff < -1e-9)
    sign = {"A":0,"B":(p1 or 0) if qualified else 0,"C":road}[arm]
    audit = audit_window_actions(((i,base[i],actual[i],True) for i in range(ARRIVAL,min(n,ARRIVAL+WINDOW))),
                                 coordinate=coordinate,source_direction=sign)
    metric = score_window(actual.items(),user_id=uid,episode_id="episode:0",targets=target,coordinate=coordinate)
    return dict(run_id=rid, arm=arm, coordinate=coordinate, prefix=prefix, public_hash=content_hash(config),
                target_hash=content_hash(target), first_feedback=content_hash(event) if event else None,
                p1_sign=p1, qualified=qualified, direction=sign, audit=audit, metric=metric, safety=dict(safety),
                first_action=actual[ARRIVAL]["outcome"]["executed_accel_mps2"] if n>ARRIVAL else None,
                source_frames=n, collision_stop=bool(collision_stop), persistent_writes=len(persistent))


def match(previous, current, sign):
    """Compare the observable common prefix, not feedback across opposite targets."""
    require(type(sign) is int and sign in (-1,1), "invalid evaluator stratum")
    for s, other in previous:
        require(other["run_id"] != current["run_id"], "reused run owner")
        if other["coordinate"] != current["coordinate"]:
            continue
        require(other["public_hash"] == current["public_hash"], "different public configuration")
        k = min(len(other["prefix"]),len(current["prefix"]))
        require(other["prefix"][:k] == current["prefix"][:k], "different physical prefix")
        require((other["target_hash"] == current["target_hash"]) == (s == sign), "wrong target pairing")
        if s == sign:
            require(other["arm"] != current["arm"], "duplicate arm")
            if min(other["source_frames"],current["source_frames"]) > ARRIVAL:
                require(other["first_feedback"] == current["first_feedback"], "first response differs within cell")
        elif other["arm"] == current["arm"] == "C" and min(other["source_frames"],current["source_frames"]) > ARRIVAL:
            require(other["direction"] == current["direction"] and other["first_action"] == current["first_action"],
                    "road-only first decision changed with hidden target")


def review_grid(slots, obtain, persist):
    """obtain returns verified evidence once per slot; an error prevents later calls."""
    keys = {(d,s,a) for d in (HEADWAY,SPEED) for s in (-1,1) for a in "ABC"}
    require(len(slots)==len(keys) and set(slots)==keys and all(type(s) is int for _,s,_ in slots),
            "incomplete or duplicated diagnostic grid")
    reports, prior = {}, []
    state = dict(status="CHECKING", slots=[dict(coordinate=d, expected_sign=s, arm=a,status="NOT_STARTED")
                                          for d,s,a in slots])
    persist(state)
    for i, key in enumerate(slots):
        d,s,a = key
        slot = state["slots"][i]
        slot["status"]="STARTED"
        persist(state)
        try:
            report = obtain(key)
            require((report["coordinate"],report["arm"])==(d,a), "wrong slot report")
            match(prior,report,s)
            reports[key]=report
            prior.append((s,report))
            slot.update(status="VERIFIED",report=report)
        except Exception as error:
            slot["status"]="ENGINEERING_FAILURE"
            state.update(status="STOPPED",error=f"{type(error).__name__}: {error}")
            persist(state)
            raise
        persist(state)
    try:
        verdicts, safety = {}, {}
        for d in (HEADWAY,SPEED):
            cells=[]
            for s in (-1,1):
                a,b,c = (reports[d,s,arm] for arm in "ABC")
                cells.append(Cell(b["p1_sign"], b["audit"]["opportunities"], True, True,
                                  *(r["metric"]["loss"] for r in (a,b,c))))
                safety[d,s] = {r["arm"]:(r["safety"]["collision"],r["safety"]["hard_violation"]) for r in (a,b,c)}
            verdicts[d]=judge_coordinate(d,*cells)
        state.update(status="REVIEWED", verdicts=verdicts, positive_recommendation=joint_recommendation(verdicts,safety_counts=safety))
    except Exception as error:
        state.update(status="STOPPED",error=f"{type(error).__name__}: {error}")
        persist(state)
        raise
    persist(state)
    return state
