"""Read-only, direction-neutral review of a closed CW1/SC1 B slot and its matched pair."""
from collections import Counter
from copy import deepcopy
import importlib.util
import json

from scripts import prepare_g6_commit_permission as plan
from responsivegpt.application.g6_sc1 import ARRIVAL, WINDOW, FIRST
from responsivegpt.application.g6_sc1_runner_v2 import method_namespace
from responsivegpt.domain.preference_state import PARAMETERS, PreferenceState, content_hash
from responsivegpt.evaluation.g6_sc1_batch import body, read, require, rows
from responsivegpt.evaluation.preference_fixed_windows import WINDOWS, _physical_row
from responsivegpt.simulation.feedback_evaluator import ControlledEvaluator

spec = importlib.util.spec_from_file_location("frozen_permission_score", plan.ROOT/plan.PLAN/"score.py")
score = importlib.util.module_from_spec(spec)
spec.loader.exec_module(score)


def normalize_owner(obj, owner):
    if isinstance(obj, dict):
        for key, value in obj.items():
            if key == "run_id":
                require(value == owner, "foreign owner in prefix")
                obj[key] = "<own run>"
            else:
                normalize_owner(value, owner)
    elif isinstance(obj, list):
        for value in obj:
            normalize_owner(value, owner)


def review(root, entry, cfg, initial, goal, source):
    user, = cfg["users"]
    profile = cfg["initial_preferences"][user]
    owner, summary, capsule, binding, cache, cw = [read(root/name) for name in
        ("run_identity.json","summary.json","freeze-capsule.json","persistent-permission.json","sc1-cache-v2.json","cw1.json")]
    rid = owner["run_id"]
    study = read(root/"study.json")
    require(root.resolve() == root and not any(p.is_symlink() for p in root.rglob("*")), "indirect evidence")
    require(binding["permission"] == entry["permission"] and rid == binding["run_id"] == summary["run_id"] ==
            capsule["run_id"] == cache["run_id"] and owner["identity_hash"] == content_hash(owner["identity"]) ==
            binding["identity_hash"] and plan.audit.identity(owner["identity"]["source"]) == source and
            binding["source_sha256"] == owner["identity"]["source"]["src/responsivegpt/application/g6_persistent_write_contrast.py"]
            and binding["base_sha256"] == plan.audit.sha(root/"sc1-cache-v2.json"), "slot owner or permission")
    private = read(root/"evaluation/targets.json")
    evowner, = rows(root/"evaluation/scores.sqlite","SELECT body FROM owner")
    require(owner["identity"]["config"] == read(root/"config.json") == cfg and owner["identity"]["study"] == study
            and study["evaluation_initial"] == initial and private["targets"] == goal and
            json.loads(evowner["body"])["run_id"] == rid and json.loads(evowner["body"])["target_identity"] ==
            private["identity"] == content_hash(dict(targets=goal,program="P1")), "unmatched inputs")
    method = method_namespace("B",plan.SPEED)
    require(cache["method"] == method and cache["semantic_key"] == content_hash(method) and
            cache["owner_binding_sha256"] == plan.audit.sha(root/"sc1-binding.json"), "SC1 method binding")
    pref, journal = root/"preferences.sqlite", root/"execution.sqlite"
    for db in (journal, root/"slow.sqlite"):
        dbowner, = rows(db,"SELECT body FROM owner")
        require(json.loads(dbowner["body"])["run_id"]==rid, "foreign execution or slow database")
    require(dict((r["key"],r["value"]) for r in rows(pref,"SELECT key,value FROM meta"))["run_id"]==rid,
            "foreign preferences database")
    require(summary["technical_complete"] and summary["source_frames"] == 900 and summary["frozen_state_checks"] == 300
            and summary["frozen_store_unchanged"] and capsule["writer_token_revoked"] and cw["frozen_denials"] == 2
            and capsule["preference_store_sha256"] == plan.audit.sha(pref) and read(root/"worker_state.json")["status"] == "stopped",
            "handoff, incomplete or unclosed worker")
    cost = summary["cost"]
    models = Counter(json.loads(l)["request"]["model"] for l in (root/"provider_calls.jsonl").read_text().splitlines())
    require(not cost["unresolved_requests"] and not cost["failures"] and
            set(models) <= {"contract-local-v1","contract-embedding-v1"} and sum(models.values()) == cost["attempts"]
            <= cfg["run_limits"]["max_attempts"] and cost["total_tokens"] <= cfg["run_limits"]["max_tokens"], "ledger")
    all_versions = {r["version"]:PreferenceState.create(user,json.loads(r["body"]),r["version"]).to_dict()
                    for r in rows(pref,"SELECT * FROM versions")}
    records = [json.loads(r["body"]) for r in rows(pref,"SELECT body FROM audits WHERE action IN "
               "('proposal_committed','persistent_would_write') ORDER BY sequence")]
    actual = [a for a in records if a["result"]["scope"] == "persistent" and
              (a["result"]["persistent_changed"] or a["result"]["status"] == "would_write")]
    require(len(actual) <= 1, "multiple writes on single CW1 clarification")
    expected = {0:profile}
    proposal = None
    signals = {r["feedback_id"]:body(r) for r in rows(pref,"SELECT * FROM feedback")}
    p2 = [fid for fid in signals if fid.startswith("P2:")]
    require(len(p2) <= 1 and len(signals) <= 8, "feedback budget")
    if cw["answer"]:
        require(p2 == [cw["answer"]["id"]] and content_hash(signals[p2[0]]) == cw["answer"]["digest"], "P2 attestation")
    else:
        require(not p2, "unattested P2")
    if actual:
        receipt, = actual
        proposal, result = receipt["proposal"], receipt["result"]
        fid, = proposal["feedback_ids"]
        frow, = [r for r in rows(pref,"SELECT * FROM feedback") if r["feedback_id"] == fid]
        prow, = [r for r in rows(pref,"SELECT * FROM proposals") if r["proposal_id"] == proposal["proposal_id"]]
        allow = entry["permission"] == "allow"
        require([fid] == p2 == proposal["evidence_ids"] and result["status"] == frow["status"] ==
                ("committed" if allow else "would_write") and result["persistent_changed"] == allow and
                result["profile_version"] == frow["consumed_version"] == int(allow) and
                json.loads(prow["result"]) == result and prow["body_hash"] == content_hash(proposal), "unbound write")
        dim, step = proposal["dimension"], proposal["delta"]
        require(cw["request"]["dimension"] == signals[fid]["dimension"] == dim and
                step * cw["answer"]["sign"] > 0 and cw["answer"]["sign"] == cw["request"]["sign"], "clarification mismatch")
        if allow:
            lo, hi, _, _ = PARAMETERS[dim]
            expected[1] = {**profile, dim:min(hi,max(lo,profile[dim]+step))}
    require({k:v["values"] for k,v in all_versions.items()} == expected and capsule["state"] == all_versions[max(expected)],
            "shadow or unexpected persistent state")
    def phases(name):
        return {r["frame_id"]:body(r) for r in rows(journal,"SELECT * FROM phases WHERE phase='"+name+"'")}
    checked, outcomes, fast = phases("checked"), phases("outcome"), phases("before_reactive")
    require(set(checked) == set(outcomes) == set(range(900)) and set(fast) == set(range(0,900,5)), "frame coverage")
    cut = 900
    if actual:
        cut = (min(f for f,b in checked.items() if b["effective_snapshot"]["profile_version"] == 1)
               if entry["permission"] == "allow" else round(receipt["source_time_s"]*5))
        require(0 < cut < 600, "commit outside adaptation")
    evaluator = ControlledEvaluator(goal)
    frozen = []
    for low,high in WINDOWS:
        window = [o["execution"] for f,o in outcomes.items() if f >= 600 and
                  low <= o["execution"]["outcome"]["episode_time_s"] < high]
        frozen.append(dict(episode_id="episode:2",window_s=[low,high],score=evaluator.score(user,window,required_frames=round((high-low)*5))))
    require(frozen == [w for w in summary["declared_preference_windows"] if w["episode_id"] == "episode:2"],
            "frozen scores disagree with raw outcomes")
    prefix, active, safety = [], [], Counter()
    for f in range(900):
        b, ex = checked[f], outcomes[f]["execution"]
        ob = _physical_row(ex,user)
        s, v, sc, out = b["effective_snapshot"], ex["effective_snapshot"], ex["sc1"], ex["outcome"]
        state = all_versions[int(entry["permission"]=="allow" and f>=cut and proposal is not None)]
        require(ob.source_frame == f and outcomes[f]["episode_id"] == "episode:"+str(f//300) and
                b["observation"] == ex["observation"] and s == sc["base_snapshot"] and
                sc["arm"] == "B" and sc["coordinate"] == plan.SPEED and s["values"] == state["values"] and
                s["profile_hash"] == v["profile_hash"] == state["content_hash"] and s["profile_version"] == state["version"]
                and v["values"] == {**s["values"],plan.SPEED:s["values"][plan.SPEED]+sc["offset"]}, "control view mismatch")
        if f in fast:
            require(fast[f]["payload"]["snapshot"] == s, "shadow read by fast policy")
        if sc["offset"]:
            require(ARRIVAL <= f < ARRIVAL+WINDOW and sc["source"] == "P1:"+FIRST, "late or foreign SC1 offset")
            active.append(f)
        safety.update(dict(observed=1,collision=int(out["collision"]),hard_violation=ex["decision_result"]["compliance"]=="violation",
                           infeasible=ex["risk"]["feasibility"]=="known_infeasible",unknown=ex["risk"]["validity"]!="valid",
                           intervention="common_constraint_projection" in ex["controller"]["intervention_reasons"]))
        if f < cut:
            normalize_owner(b,rid)
            normalize_owner(ex,rid)
            for k in ("before","after"):
                del ex["contract_outcome"][k]["clock"]["wall_arrival_s"]
            if f in fast:
                del fast[f]["payload"]["clock"]["wall_arrival_s"]
            prefix.append(content_hash([f,b,ex,fast.get(f)]))
    require(not safety["collision"], "collision stop")
    # Reconstruct the independent P1/P2 delivery from this arm's own physical history.
    events = {}
    for r in rows(root/"evaluation/scores.sqlite","SELECT * FROM deliveries"):
        ev = body(r)
        events[ev["feedback_id"]] = ev
        if ev["arrived_at_time_s"] >= 120:
            require(json.loads(r["result"])["status"] == "withheld_frozen_evaluation","frozen feedback ingested")
    expected_events = {}
    request = cw["request"]
    for start in (0,60,120,180,300,360,420,480,600,660,720,780):
        snap = checked[start]["effective_snapshot"]
        p2_due = request and request["slot"] == start and request["version"] == snap["profile_version"] and request["profile_hash"] == snap["profile_hash"]
        model = ControlledEvaluator(goal,program="P2" if p2_due else "P1")
        w = model.score(user,[outcomes[f]["execution"] for f in range(start,start+WINDOW)],required_frames=WINDOW)
        event = model.feedback(user_id=user,decision_id=f"episode:{start//300}:frame:{start}",source_snapshot=snap,
                               window_score=w,observed_at_s=(start+WINDOW)/5,
                               query_index=sorted(PARAMETERS).index(request["dimension"]) if p2_due else 0)
        if event:
            expected_events[event["feedback_id"]] = event
    require(events == expected_events and signals == {k:v for k,v in events.items() if v["arrived_at_time_s"]<120}, "feedback mismatch")
    slow = {}
    q = read(root/"candidate-windows.json")
    for r in rows(root/"slow.sqlite","SELECT * FROM tasks"):
        task = body(r)
        snap = task["snapshot"]
        require(snap["values"] == all_versions[snap["profile_version"]]["values"], "slow shadow read")
        if snap["source_time_s"]*5 < cut:
            for item in task["payload"].get("evidence",[]):
                qual = item.get("window_qualification") if isinstance(item,dict) else None
                if qual:
                    data = deepcopy(q["inputs"][item["feedback"]["feedback_id"]])
                    require(content_hash(data) == qual["input_hash"],"unbound slow evidence")
                    normalize_owner(data,rid)
                    qual["input_hash"] = content_hash(data)
            slow[task["task_id"]] = task
    clean_request = deepcopy(request)
    normalize_owner(clean_request,rid)
    matched = dict(cut=cut,history=content_hash(prefix),slow=content_hash(slow),slow_tasks=len(slow),
                   delivery=content_hash({k:v for k,v in events.items() if v["arrived_at_time_s"]*5<cut}),
                   clarification=content_hash([clean_request,cw["answer"]]),proposal=content_hash(proposal),cache=cache["semantic_key"])
    return dict(slot=entry["slot"],permission=entry["permission"],run_id=rid,prefix=matched,
                first_proposal=proposal, frozen_windows=frozen, frozen_loss=score.frozen_loss(frozen), frozen_state=capsule["state"],
                frozen_checks=300, active_frames=active, safety=safety, p1=len(signals)-len(p2),p2=len(p2),
                frozen_feedback=len(events)-len(signals),cost=cost)


def pair(reports, sign):
    a,b = (reports[k] for k in ("allow","block"))
    require(a["run_id"] != b["run_id"] and a["permission"]=="allow" and b["permission"]=="block" and
            a["prefix"] == b["prefix"] and a["first_proposal"] == b["first_proposal"], "pair histories or receipts diverged")
    return score.pair(a["frozen_windows"],b["frozen_windows"],expected_sign=sign,
                      first_proposal=a["first_proposal"],integrity_verified=True)


def partial(root):
    """Use closed, hashed raw observations only; an unreadable journal is unknown, not zero."""
    result=dict(observed_safety=None,complete_pair_loss=None)
    try:
        if (root/"summary.json").is_file():
            s=read(root/"summary.json")
            result["reported_summary"]={k:s.get(k) for k in ("status","source_frames","outcomes","declared_preference_windows","cost")}
        journal=root/"execution.sqlite"
        require(not any(root.glob("execution.sqlite-*")), "journal sidecar present; no recovery")
        seen=Counter(observed=0,collision=0,hard_violation=0,infeasible=0,unknown=0,intervention=0)
        for r in rows(journal,"SELECT * FROM phases WHERE phase='outcome' ORDER BY frame_id"):
            ex=body(r)["execution"]
            require(r["frame_id"]==seen["observed"],"partial frame gap")
            out=ex.get("outcome")
            if out is None:
                raise ValueError("incomplete physical outcome")
            seen.update(dict(observed=1,collision=bool(out["collision"]),
                hard_violation=ex["decision_result"]["compliance"]=="violation",infeasible=ex["risk"]["feasibility"]=="known_infeasible",
                unknown=ex["risk"]["validity"]!="valid",intervention="common_constraint_projection" in ex["controller"]["intervention_reasons"]))
        result["observed_safety"]=dict(seen)
    except Exception as exc:
        result["unavailable_reason"]=str(exc)
    return result
