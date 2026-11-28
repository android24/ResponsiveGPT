"""Offline window replay using committed intent changes and per-frame audit cursors."""
import json
import math
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(HERE.parent / "20261126_g6_feedback_window_r3_v1"))
from replay import branch, compare, metric
from responsivegpt.application.effective_snapshot import EffectiveSnapshot, materialize
from responsivegpt.domain.feedback import FeedbackEvent
from responsivegpt.domain.preference_state import PARAMETERS, PreferenceState, content_hash


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def checked_intent(owner, item):
    event = FeedbackEvent.parse(item["event"])
    proposal, result = item["proposal"], item["result"]
    require(event.user_id == proposal["user_id"] == owner, "intent owner")
    require(event.scope == result["scope"] == "temporary" and event.source == "controlled_simulation", "scope/source")
    require(event.observed_at_time_s <= event.arrived_at_time_s and event.direction in (-1, 1)
            and result["persistent_changed"] is False, "intent scope/clock")
    require(proposal["update_decision"] == "temporary_override" and result["status"] == "committed", "unapplied intent")
    require(event.content_hash == item["event_digest"] and content_hash(proposal) == item["proposal_digest"], "receipt digest")
    require(proposal["evidence_ids"] == proposal["feedback_ids"] == result["feedback_ids"] == [event.feedback_id], "feedback identity")
    require(proposal["dimension"] == event.dimension and proposal["delta"] == PARAMETERS[event.dimension][3] * event.direction, "intent delta")
    require(proposal["expires_at_time_s"] == event.expires_at_time_s, "expiry")
    require(proposal["source_snapshot_hash"] == item["target_snapshot_hash"], "source snapshot")
    return dict(user_id=owner, feedback_id=event.feedback_id, dimension=event.dimension,
                delta=proposal["delta"], start_time_s=event.arrived_at_time_s, expires_at_time_s=event.expires_at_time_s)


def schedules(cap, coordinate=None, direction=0):
    user = cap["user"]
    start = cap["start"]
    require(len(cap["frames"]) == 15, "incomplete window")
    base = PreferenceState.create(user, cap["persistent"]["values"], cap["persistent"]["version"])
    require(base.to_dict() == cap["persistent"], "persistent identity")
    candidate_values = base.values
    if coordinate:
        require(coordinate in PARAMETERS and direction in (-1, 0, 1), "invalid perturbation")
        low, high, _, step = PARAMETERS[coordinate]
        candidate_values[coordinate] = min(high, max(low, candidate_values[coordinate] + direction * step))
    candidate = PreferenceState.create(user, candidate_values, base.version)
    intents = {}
    last = cap["initial_cursor"]
    version = cap["initial_intent_version"]
    for proof in cap["seed"]:
        item = checked_intent(user, proof)
        require(item["dimension"] not in intents and item["start_time_s"] <= (start-1)/5 < item["expires_at_time_s"], "invalid initial intent")
        intents[item["dimension"]] = item
    base_schedule, alt_schedule, timeline = [], [], []
    for offset, row in enumerate(cap["frames"]):
        frame = start + offset
        now = frame / 5
        require(row["frame"] == frame and row["source_time_s"] == now and row["user"] == user, "frame identity/clock")
        previous_cursor = last
        require(row["cursor"] >= previous_cursor, "cursor regression")
        changes = row["changes"]
        for op in changes:
            require(last < op["sequence"] <= row["cursor"], "audit order")
            last = op["sequence"]
            if op["action"] == "set":
                item = checked_intent(user, op["receipt"])
                require(item["start_time_s"] <= now < item["expires_at_time_s"], "commit clock")
                old = intents.get(item["dimension"])
                require(not old or (old["start_time_s"],old["feedback_id"]) < (item["start_time_s"],item["feedback_id"]), "replacement order")
                intents[item["dimension"]] = item
            else:
                item = op["intent"]
                require(op["action"] in ("revoked","expired") and intents.get(item["dimension"]) == item, "removal identity")
                require((now >= item["expires_at_time_s"]) == (op["action"] == "expired"), "removal clock")
                del intents[item["dimension"]]
        last = row["cursor"]
        require(row["profile_hash"] == base.content_hash and row["profile_version"] == base.version, "persistent state changed")
        new_version = row["intent_version"]
        require((not changes and new_version == version) or (changes and version < new_version <= version+len(changes)), "intent version")
        version = new_version
        active = [intents[k] for k in sorted(intents)]
        require(all(i["start_time_s"] <= now < i["expires_at_time_s"] for i in active), "missing lifecycle change")
        args = dict(source_time_s=now, context_group_id=cap["context"],intent_version=version)
        plain = materialize(base, active, **args)
        require(plain.effective_hash == row["snapshot_hash"], "source-frame snapshot mismatch")
        base_schedule.append(plain.values)
        alt_schedule.append(materialize(candidate,active,**args).values)
        timeline.append(dict(frame=frame, active=[i["feedback_id"] for i in active],version=version))
    return base_schedule, alt_schedule, timeline


def replay_window(cap, window, signal, owner):
    require(cap["schema"]=="window_intent_clock_v1" and owner["schema_version"]=="execution_journal_v2_lossless_zlib"
            and cap["run_id"]==owner["run_id"] and cap["identity_hash"]==owner["identity_hash"],"execution owner")
    require(all(r["run_id"]==cap["run_id"] and r["identity_hash"]==cap["identity_hash"] and r["schema"]==cap["schema"]
                for r in cap["frames"]), "frame owner")
    require(len(cap["frames"]) == len(window) == 15, "incomplete window")
    FeedbackEvent.parse(signal)
    require(cap["decision"] == f"{cap['episode']}:frame:{cap['start']}" and
            signal["user_id"] == cap["user"] and signal["source"] == "controlled_simulation" and
            signal["scope"] == "persistent" and signal["kind"] == "behavior_comparison" and
            signal["target_decision_id"] == cap["decision"] and
            (cap["start"]+15)/5 <= signal["observed_at_time_s"] <= signal["arrived_at_time_s"], "feedback/window binding")
    require(len(window) == 15 and all(row["source_frame"] == cap["start"]+i and row["episode_id"] == cap["episode"] and
            EffectiveSnapshot.from_dict(row["execution"]["effective_snapshot"]).effective_hash == cap["frames"][i]["snapshot_hash"] and
            row["execution"]["outcome"]["user_id"] == cap["user"] for i,row in enumerate(window)), "factual trace binding")
    key, q = signal["dimension"], signal["direction"]
    base, alt, timeline = schedules(cap,key,q)
    if q == 0:
        return dict(status="hold_zero_direction", timeline=timeline, coordinate=key, direction=q)
    low, high, _, _ = PARAMETERS[key]
    if cap["persistent"]["values"][key] == (high if q == 1 else low):
        return dict(status="hold_parameter_boundary", timeline=timeline, coordinate=key, direction=q)
    runs = [branch(window,cap["program"],cap["initial"],values) for values in (base,base,alt,alt)]
    hashes = [content_hash(r) for r in runs]
    require(hashes[0] == hashes[1] and hashes[2] == hashes[3], "non-repeatable branch")
    check = compare(window,runs[0])
    require(check["frame_count"] == 15 and not check["mismatches"] and check["factual_metric"] == check["baseline_metric"], "baseline replay mismatch")
    result = dict(exact_frames=15,timeline=timeline,branch_hashes=hashes,coordinate=key,direction=q)
    if any(len(r)!=15 or any(s["outcome"]["terminal"] or s["controller"]["risk"]["feasibility"] != "known_feasible" for s in r)
           or metric([s["outcome"] for s in r]) is None for r in runs):
        return dict(result,status="hold_unobservable")
    a,b,c,d = [metric([s["outcome"] for s in r])[key] for r in runs]
    eps = max(abs(a-b),abs(c-d),8*math.ulp(max(map(abs,(a,b,c,d)))))
    response = q*((c+d)/2 - (a+b)/2)
    require(eps < {"following_margin_s":.1,"comfort_jerk_mps3":.1,"progress_speed_mps":.5}[key], "numerical resolution")
    return dict(result,status="informative" if response>eps else "hold",epsilon=eps,directional_response=response)
