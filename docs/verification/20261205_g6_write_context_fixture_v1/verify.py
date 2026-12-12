"""Record the engineering verdict once, or independently rebuild it from closed files."""
from copy import deepcopy
import json
import sys

from fixture import DESIGN, HERE, OFFSETS, PIN, RAW, get, inputs, old, require
from scripts import review_g6_write_context as check
from responsivegpt.domain.preference_state import content_hash

RELEASE_PIN = "e32e5e62764c293f2b82a929389944bac8e7d5722b93c8db192a7a559e35ae3b"


def known_controls(source):
    require(old.sha(old.RELEASE)==RELEASE_PIN, "wrong engineering reference")
    ref = get(old.RELEASE)["members"]
    pairs, handles = {}, {}
    for s, cell, perm in (("s01","c01","allow"),("s02","c01","block"),("s03","c02","block"),("s04","c02","allow")):
        path = old.PROBE/s
        sealed = old.PROBE/(s+"-review.json")
        require(old.sha(sealed)==ref[str(sealed.relative_to(old.ROOT))] and get(sealed)["raw"]==old.inventory(path),
                "archived nonregistered control drift")
        cfg,initial,goal,sign = old.inputs("fixture",{"evaluator_cell":cell})
        report = old.reviewer.review(path,dict(slot=s,permission=perm),cfg,initial,goal,source)
        pairs.setdefault(cell,{})[perm] = report
        handles[cell] = sign
    result = {}
    for cell, arms in pairs.items():
        pair = old.reviewer.pair(arms,handles[cell])
        result[cell] = dict(exercise=pair["exercise"],prefix_frames=arms["block"]["prefix"]["cut"],
                            frozen_versions={k:v["frozen_state"]["version"] for k,v in arms.items()},
                            source="sealed historical engineering fixture; NOT a new matched context test")
    require(result["c01"]["exercise"]=="EXPECTED_SPEED_DIRECTION" and result["c02"]["exercise"]=="NO_WRITE",
            "unexercised historical branches")
    return result,pairs["c01"]


def injected(arms,inputs_a):
    # Operate on independent in-memory copies; never rewrite a sealed journal.
    corrupted = deepcopy(arms)
    corrupted["block"]["first_proposal"]["delta"] *= -1
    try:
        old.reviewer.pair(corrupted,-1)
    except ValueError as exc:
        require("receipts diverged" in str(exc), "unrelated error")
    else:
        raise AssertionError("receipt mismatch not stopped")
    partial = deepcopy(arms)
    partial["allow"]["frozen_windows"].pop()
    missing = old.reviewer.pair(partial,-1)
    require(missing["delta"] is None and missing["loss_direction"]=="MISSING", "missing replaced by a score")
    adversarial = deepcopy(inputs_a)
    place = next(i for i,r in enumerate(adversarial) if "messages" in r[2])
    adversarial[place][2]["messages"][0]["content"] += " future fixture condition: room"
    require(check.compare_requests(inputs_a,adversarial)["status"]=="STOP_INPUT_MISMATCH" and
            check.compare_requests(inputs_a,inputs_a)["status"]=="MATCH","wire-level leak check")
    return dict(future_condition_in_message="STOP_INPUT_MISMATCH", swapped_proposal="STOP_RECEIPT_MISMATCH",
                one_missing_window="RETAIN_PAIR_WITHOUT_DELTA", exact_request_copy="MATCH")


def collect():
    require(old.sha(DESIGN)==PIN and get(RAW/"batch.json")["status"]=="CLOSED_PENDING_COMPARISON","wrong fixture")
    source = old.plan.audit.identity(old.plan.source_identity())
    roots = [RAW/label for label in OFFSETS]
    views, histories, wire, slots = [], [], [], {}
    for label,root in zip(OFFSETS,roots,strict=True):
        cfg, initial, target = inputs(label)
        report = old.reviewer.review(root,dict(slot=label,permission="allow"),cfg,initial,target,source)
        history = check.observations(root,initial)
        histories.append(history)
        cap = get(root/"freeze-capsule.json")
        views.append({k:cap[k] for k in ("state","complete_feedback_history","production_private_memory","feedback_ids")})
        wire.append(check.requests(root))
        slots[label] = dict(run_id=report["run_id"],evaluation_initial=initial,cost=report["cost"],
                            frozen_checks=report["frozen_checks"],p1=report["p1"],p2=report["p2"],
                            frozen_state=report["frozen_state"],physical_trace_sha256=content_hash(history),
                            raw=old.inventory(root))
    wire_result = check.compare_requests(*wire)
    first = wire_result["first_difference_zero_based"]
    diagnosis = None
    if first is not None and first < min(map(len,wire)) and all(w[first][0]=="preference" for w in wire):
        evidence = [check.explain(root,w[first][2]) for root,w in zip(roots,wire,strict=True)]
        left,right = evidence
        require(left[3]==right[3], "different source feedback")
        path_set = sorted(set("/".join(p) for p in check.differences(left[1],right[1])))
        owner_only = bool(path_set) and all(p.split("/")[-1] in ("run_id","identity_hash") for p in path_set)
        diagnosis = dict(first_feedback=left[3], message_field_differences=check.differences(left[0],right[0]),
                         source_differences=path_set,first_receipt_source_differs_only_in_owner_fields=owner_only,
                         full_identity_differences=check.differences(left[2]["identity"],right[2]["identity"]))
    controls,arms = known_controls(source)
    equal_frames=sum(a==b for a,b in zip(*histories,strict=True))
    equal_capsule = views[0]==views[1]
    ok = wire_result["status"]=="MATCH" and equal_frames==600 and equal_capsule
    return dict(scope="nonregistered engineering; no new registered unit or cloud request",design_sha256=PIN,
                source_identity=source,status="SENTINEL_PASS_ONLY" if ok else "STOP_CONTEXT_ISOLATION",
                matched_adaptation_frames=equal_frames, semantic_capsule_and_feedback_equal=equal_capsule,
                wire=wire_result,diagnosis=diagnosis,offline_historical_controls=controls,
                fault_injections=injected(arms,wire[0]), slots=slots)


if __name__=="__main__":
    mode, = sys.argv[1:]
    report = collect()
    dest=HERE/"review.json"
    if mode=="record":
        old.exclusive_json(dest,report)
    else:
        require(mode in ("check","gate") and get(dest)==json.loads(json.dumps(report)),"report drift")
    print(report["status"],report["matched_adaptation_frames"],"matched frames;",report["wire"],flush=True)
    if mode=="gate" and report["status"]!="SENTINEL_PASS_ONLY":
        sys.exit(2)
