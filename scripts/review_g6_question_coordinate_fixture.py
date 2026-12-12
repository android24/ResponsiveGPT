"""Read-only end-to-end audit of the exposed question-coordinate fixture."""
from collections import Counter
from copy import deepcopy
import json
from pathlib import Path
import sys

from scripts import g6_question_coordinate_fixture as fixture
from scripts.review_g6_commit_permission import normalize_owner
from responsivegpt.domain.preference_state import PARAMETERS, content_hash
from responsivegpt.evaluation.g6_sc1_batch import rows, body, require, read
from responsivegpt.evaluation.preference_fixed_windows import WINDOWS
from responsivegpt.simulation.feedback_evaluator import ControlledEvaluator

HERE = fixture.ROOT / "docs/verification/20261205_g6_question_coordinate_fixture_v1"
SLOTS = (0, 60, 120, 180, 300, 360, 420, 480, 600, 660, 720, 780)


def review_arm(arm):
    root = fixture.RAW / arm
    q, summary, capsule, owner, windows = [read(root / n) for n in (
        "question.json", "summary.json", "freeze-capsule.json", "run_identity.json", "candidate-windows.json")]
    rid = owner["run_id"]
    req, gen = q["request"], q["generated"]
    require(q["arm"] == arm and q["frozen_denials"] == 2 and q["run_id"] == req["run_id"] == rid
            == summary["run_id"] == capsule["run_id"] and capsule["writer_token_revoked"]
            and summary["source_frames"] == 900 and summary["technical_complete"]
            and summary["frozen_state_checks"] == 300 and summary["frozen_store_unchanged"]
            and read(root/"worker_state.json")["status"] == "stopped", "owner, freeze or completion")
    require({k:fixture.digest(root/k) for k in fixture.PINS} == fixture.PINS, "paired input identity")
    cfg = read(root/"config.json")
    user, = cfg["users"]
    binding = read(root/"persistent-permission.json")
    cache = read(root/"sc1-cache-v2.json")
    require(binding["permission"] == "allow" and binding["run_id"] == cache["run_id"] == rid and
            owner["identity_hash"] == content_hash(owner["identity"]) == binding["identity_hash"] and
            owner["identity"]["config"] == cfg and binding["base_sha256"] == fixture.digest(root/"sc1-cache-v2.json")
            and cache["semantic_key"] == content_hash(cache["method"]), "writer or cache method not bound")
    goal = read(root/"evaluation/targets.json")["targets"]
    pref, journal, slow, ev = (root/n for n in ("preferences.sqlite", "execution.sqlite", "slow.sqlite",
                                                "evaluation/scores.sqlite"))
    for db in (journal, slow, ev):
        binding, = rows(db, "SELECT body FROM owner")
        require(json.loads(binding["body"])["run_id"] == rid, "foreign journal")
    require(fixture.digest(pref) == capsule["preference_store_sha256"] and
            dict(rows(pref, "SELECT key,value FROM meta"))["run_id"] == rid, "preference ownership or frozen bytes")
    def phases(name):
        return {r["frame_id"]: body(r) for r in rows(journal, f"SELECT * FROM phases WHERE phase='{name}'")}
    checked, outcomes, fast = map(phases, ("checked","outcome","before_reactive"))
    require(set(checked) == set(outcomes) == set(range(900)) and set(fast) == set(range(0,900,5)), "frame gaps")
    observed = {r["feedback_id"]:r for r in rows(ev, "SELECT * FROM deliveries")}
    receipts = {r["decision_id"]:body(r) for r in rows(ev, "SELECT * FROM receipts")}
    learner = {r["feedback_id"]:body(r) for r in rows(pref, "SELECT * FROM feedback")}
    require(sorted(learner) == capsule["feedback_ids"] and len(learner) == 8 and len(observed) == 12, "feedback budget")
    p2_start = req["slot"]
    asked = req["dimension"] if arm == "native" else "progress_speed_mps"
    require(req["dimension"] == "following_margin_s" and gen["question"] == dict(start=p2_start,
            candidate=req["dimension"], asked=asked) and gen["frame"] == p2_start+14
            and p2_start == next(s for s in SLOTS[:8] if s/5 > req["at_s"]), "wrong reservation or question")
    prefix_events = []
    for f in SLOTS:
        program = "P2" if f == p2_start else "P1"
        model = ControlledEvaluator(goal, program=program)
        decision = f"episode:{f//300}:frame:{f}"
        score = model.score(user,[outcomes[i]["execution"] for i in range(f,f+15)],required_frames=15)
        snap = checked[f]["effective_snapshot"]
        orig = receipts[decision]
        require(orig["score"] == score and orig["source_snapshot_hash"] == snap["effective_hash"]
                and orig["scored_at_time_s"] == (f+15)/5, "independent score clock or state")
        event = model.feedback(user_id=user,decision_id=decision,source_snapshot=snap,window_score=score,
                               observed_at_s=(f+15)/5,query_index=sorted(PARAMETERS).index(asked) if program=="P2" else 0)
        fid = program+":"+decision
        row = observed[fid]
        result = json.loads(row["result"])
        require(body(row) == event and row["arrived_at"] == event["arrived_at_time_s"] == (f+16)/5, "wrong delivery")
        if f < 600:
            require(learner[fid] == event and result["status"] == "queued", "not delivered to learner")
        else:
            require(fid not in learner and result["status"] == "withheld_frozen_evaluation", "frozen receipt ingested")
        if f < p2_start:
            prefix_events.append(event)
        if program == "P2":
            answer, task_id = event, result["task_id"]
            require(content_hash(answer) == gen["event_sha256"], "different generated and delivered P2")
    tasks, linked = {}, []
    cut = p2_start+16  # compare through the frame before the answer enters the learner
    for r in rows(slow,"SELECT * FROM tasks"):
        t = body(r)
        evidence = t["payload"].get("evidence",[])
        if t["task_id"] == task_id:
            # Slow evidence omits raw_text; its feedback_hash binds the full delivered event.
            typed_answer = {k:v for k,v in answer.items() if k != "raw_text"}
            require(r["status"] == "collected" and t["snapshot"]["source_time_s"] == cut/5 and
                    any(i.get("feedback") == typed_answer and i["feedback_hash"] == content_hash(answer) for i in evidence),
                    "P2 not processed by the actual slow worker")
            linked.append((t["payload"]["required_conclusions"]["eligibility"],
                           t["payload"]["permitted_proposal"]["update_decision"], json.loads(r["result"])))
        if t["snapshot"]["source_time_s"]*5 >= cut:
            continue
        for i in evidence:
            if qual := i.get("window_qualification"):
                data = deepcopy(windows["inputs"][i["feedback"]["feedback_id"]])
                require(content_hash(data) == qual["input_hash"], "unbound evidence")
                normalize_owner(data, rid)
                qual["input_hash"] = content_hash(data)
        tasks[t["task_id"]] = t
    (eligibility, action, result), = linked
    versions = {r["version"]:json.loads(r["body"]) for r in rows(pref,"SELECT * FROM versions")}
    base = cfg["initial_preferences"][user]
    commits = [json.loads(r["body"]) for r in rows(pref,"SELECT body FROM audits WHERE action='proposal_committed'")]
    if arm == "native":
        rec, = commits
        step = rec["proposal"]["delta"]
        require(step == PARAMETERS[asked][3] and req["sign"] == answer["direction"] == 1 and
                rec["proposal"]["dimension"] == asked and rec["proposal"]["feedback_ids"] == [answer["feedback_id"]]
                and rec["result"] == result and result["persistent_changed"] and eligibility == "permitted"
                and action == "propose_persistent_update" and q["attested"]["digest"] == content_hash(answer)
                and gen["route"] == "native_attestation" and versions == {0:base,1:{**base,asked:base[asked]+step}},
                "native confirmation/commit failed")
    else:
        require(answer["direction"] == -1 and gen["route"] == "information_only" and q["attested"] is None
                and eligibility == "clarification_does_not_authorize_write" and action == "hold"
                and result["status"] == "held" and not result["persistent_changed"] and not commits
                and versions == {0:base}, "cross-coordinate permission or effective profile changed")
    state = capsule["state"]
    require(state["version"] == max(versions) and state["values"] == versions[max(versions)], "wrong freeze state")
    frozen = []
    for lo,hi in WINDOWS:
        w = [outcomes[f]["execution"] for f in range(600,900)
             if lo <= outcomes[f]["execution"]["outcome"]["episode_time_s"] < hi]
        frozen.append(dict(episode_id="episode:2",window_s=[lo,hi],score=model.score(user,w,required_frames=round((hi-lo)*5))))
    require(frozen == [w for w in summary["declared_preference_windows"] if w["episode_id"]=="episode:2"],"frozen score drift")
    prefix = []
    for f in range(900):
        c, ex = checked[f], outcomes[f]["execution"]
        if f >= 600:
            require(c["effective_snapshot"]["profile_hash"] == state["content_hash"] and
                    ex["effective_snapshot"]["values"] == state["values"] and not ex["sc1"]["offset"], "frozen control drift")
        if f < cut:
            normalize_owner(c,rid)
            normalize_owner(ex,rid)
            for key in ("before","after"):
                del ex["contract_outcome"][key]["clock"]["wall_arrival_s"]
            if f in fast:
                del fast[f]["payload"]["clock"]["wall_arrival_s"]
            prefix.append(content_hash([f,c,ex,fast.get(f)]))
    normalize_owner(req,rid)
    costs = summary["cost"]
    models = Counter(json.loads(line)["request"]["model"] for line in (root/"provider_calls.jsonl").read_text().splitlines())
    require(set(models) <= {"contract-local-v1","contract-embedding-v1"} and not costs["unresolved_requests"]
            and not costs["failures"] and sum(models.values()) == costs["attempts"] <= cfg["run_limits"]["max_attempts"]
            and costs["total_tokens"] <= cfg["run_limits"]["max_tokens"], "unexpected transport/budget")
    return dict(run_id=rid, matched=dict(frames=cut, fast_ticks=sum(f<cut for f in fast),slow_tasks=len(tasks),
                slow_hash=content_hash(tasks), frame_hash=content_hash(prefix),delivery_hash=content_hash(prefix_events),
                request=req,semantic_cache=cache["semantic_key"]),
                answer=answer, eligibility=eligibility, action=action, result=result, versions=versions,
                frozen_checks=300,frozen_withheld=4,adaptation_feedback=8,local_calls=models,frozen_windows=frozen)


def review():
    batch = read(fixture.RAW/"batch.json")
    require(batch["arms"] == dict.fromkeys(fixture.ARMS,"COMPLETED") and batch["inputs"] == fixture.PINS and
            batch["source"] == fixture.digest(Path(fixture.__file__)), "batch identity")
    arms = {k:review_arm(k) for k in fixture.ARMS}
    a,b = arms.values()
    require(a["run_id"] != b["run_id"] and a["matched"] == b["matched"], "unmatched pre-answer prefix")
    files = {str(p.relative_to(fixture.RAW)):fixture.digest(p) for p in sorted(fixture.RAW.rglob("*")) if p.is_file()}
    return dict(scope="engineering fixture only", arms=arms,raw_sha256=files)


if __name__ == "__main__":
    report = review()
    path = HERE/"result.json"
    if sys.argv[1:] == ["record"]:
        with path.open("x") as f:
            json.dump(report,f,indent=2,sort_keys=True,allow_nan=False)
            f.write("\n")
    elif sys.argv[1:] == ["check"]:
        require(read(path) == json.loads(json.dumps(report)), "result or raw hash changed")
    else:
        raise SystemExit("use record or check")
    print("Matched frames:",report["arms"]["native"]["matched"]["frames"],"raw files:",len(report["raw_sha256"]))
