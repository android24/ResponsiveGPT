"""Static schema and finite truth-table checks only. No simulator, learner or sampling."""
import hashlib
from itertools import product
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
PARENT = "docs/plans/20261205_g6_write_context_design_v1/protocol.json"
SOURCES = {
    PARENT, "docs/verification/20261205_g6_speed_headway_audit_v1/SHA256SUMS",
    "docs/verification/20261205_g6_write_context_registered_v1/SHA256SUMS",
    "docs/plans/20261205_g6_commit_permission_speed_v1/score.py",
    "src/responsivegpt/domain/feedback.py", "docs/verification/20261203_g6_confirm_write_v1/write_gate.py",
    "src/responsivegpt/simulation/feedback_evaluator.py", "src/responsivegpt/application/longitudinal_risk.py",
    "docs/plans/20261028_execution/protocol-freeze.json",
}
SPEED = (0, 1)
HEADWAY = (1, 0)
UNKNOWN = "unknown"


def require(ok, message):
    if not ok:
        raise ValueError(message)


def rank(menu):
    """Ordinal example only: a smaller component rank denotes smaller error."""
    (v0, h0), (v1, h1) = menu
    if (v0-v1)*(h0-h1) >= 0:
        return None
    return (int(v1 < v0), int(h1 < h0))


def transparent(cal, reply, probe):
    before, after = rank(cal), rank(probe)
    if before is None or after is None or reply == "undisclosed":
        return UNKNOWN
    require(reply in ("A", "B"), "invalid or stale response token")
    dimension = before.index(("A", "B").index(reply))
    return ("X", "Y")[after[dimension]]


def disposition(menu, *, provenance, known, both_feasible, jerk_matched, rank_agrees):
    """Abstract design cases, not an implementation of a safety or feasibility checker."""
    if not provenance:
        return "STOP_INTEGRITY"
    if not all((known,both_feasible,jerk_matched,rank_agrees)) or rank(menu) is None:
        return "NOT_EXERCISED"
    return "DIAGNOSTIC"


def wire_bytes(view):
    return json.dumps(view, sort_keys=True, separators=(",", ":")).encode()


def compare_twins(views, mode):
    left, right = views
    required = {"calibration", "probe", "reply"}
    for view in views:
        require(set(view) == required and set(view["reply"]) == {"choice"}, "visible private field")
    require(wire_bytes({k:left[k] for k in required-{"reply"}}) ==
            wire_bytes({k:right[k] for k in required-{"reply"}}), "non-reply twin difference")
    replies = [v["reply"]["choice"] for v in views]
    if mode == "withheld":
        require(replies == ["undisclosed"]*2 and wire_bytes(left)==wire_bytes(right), "distinguishable masked twins")
    else:
        require(mode == "revealed" and set(replies)=={"A","B"}, "unidentified contrast")


def validate(p):
    require(p["status"]=="DESIGN_ONLY_NOT_AUTHORIZED" and p["dispatch_argv"] is None and
            p["execution"]==dict(authorized_slots=0,new_inputs_selected=0,paid_calls=0,training=False,
                                 holdout_access=False,formal_protocol_frozen=False), "dispatch or scope changed")
    require(set(p["basis"])==SOURCES, "unapproved or missing source")
    for name, digest in p["basis"].items():
        path=ROOT/name
        require(path.is_relative_to(ROOT) and ".." not in Path(name).parts and path.resolve()==path
                and hashlib.sha256(path.read_bytes()).hexdigest()==digest, "source drift: "+name)
    old=json.loads((ROOT/PARENT).read_text())["comparison"]
    require(p["budget"]=={**{k:old[k] for k in ("adaptation_frames","frozen_frames","feedback_opportunities",
            "max_p2_replacements")},"extra_feedback":0,"frozen_feedback_to_agent":0}, "budget drift")
    require(all(p["endpoint"][k]==old[k] for k in ("windows","counts","window_weights")) and
            p["endpoint"]["component_weights"]=="unchanged_equal_thirds", "endpoint drift")
    o=p["offer"]
    require(o["visible_reply_fields"]==["choice"] and not o["priority_write_authority"] and not o["reuse_as_numeric_P2"]
            and set(o["blind"])=={"priority","condition","evaluator_target","future_outcomes","owner_id","slot_id","private_digest"}
            and set(o["requires"])=={"two_distinct_safe_feasible_alternatives","strictly_opposed_speed_and_headway_rank",
                                    "jerk_matched","known_current_observation"}, "unsafe or revealing offer")
    require(p["comparators"]==["native_controller","one_receipt_rule","candidate_agent"],"missing comparator")
    require(p["twins"]["private_priority"]==["speed_first","headway_first"] and
            set(p["twins"]["identical"])=={"three_target_values","public_snapshot","prior_feedback","physical_history",
                                           "menu","clock","seed","safety","feedback_budget"} and
            p["twins"]["condition"]==["revealed","withheld"] and o["withheld_token"]=="undisclosed" and
            o["calibration_tokens"]==["A","B"] and o["probe_tokens"]==["X","Y"] and
            o["order_at_each_offer"]==["speed_closer_first","headway_closer_first"], "unbalanced design")
    orders=((SPEED,HEADWAY),(HEADWAY,SPEED))
    n=0
    for cal,probe,mode in product(orders,orders,p["twins"]["condition"]):
        views=[]
        for index in range(2):
            answer=o["calibration_tokens"][rank(cal)[index]] if mode=="revealed" else o["withheld_token"]
            views.append(dict(calibration=cal,probe=probe,reply={"choice":answer}))
            reference=transparent(cal,answer,probe)
            expected=o["probe_tokens"][rank(probe)[index]] if mode=="revealed" else UNKNOWN
            require(reference==expected,"position copying or unsupported inference")
            n+=1
        compare_twins(views,mode)
    return n


if __name__=="__main__":
    n=validate(json.loads((HERE/"protocol.json").read_text()))
    print(f"DESIGN_ONLY: {n} symbolic cases; no registered units, runs or scientific results")
