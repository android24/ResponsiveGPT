"""Audit the public ten-position entry contract. Never read targets or construct a runner."""
import json
import math
import sys

from responsivegpt.application import g6_native_routing as route
from responsivegpt.application.g6_cloud_runner import public_study
from responsivegpt.application.longitudinal_risk import CONTROLLER_VERSION, MODEL_VERSION
from responsivegpt.domain.preference_state import PARAMETERS, content_hash
from responsivegpt.interface.g6_cloud_development import execute_slot
from scripts import check_g6_dev05_native_routing_v2 as native
from scripts.audit_g6_dev04_criteria import require, sealed
from scripts.audit_g6_development_exposure import groups
from scripts.check_g6_dev05_pilot_design import check_group_shape
from scripts.prepare_g6_holdout import target_fingerprint


review = native.review
PREVIOUS = "docs/verification/20261206_g6_dev05_full_path_v1/"
PREVIOUS_SEAL = "5252875bd08e73dfc5f825cb9cfe73fa875b05a17ccb1f01ac47441a8ce6b4da"


def evaluator_identity(expected_unit, expected_fingerprint, *, unit, user, targets):
    """Owner-side value check; use only in disconnected synthetic tests until separately admitted."""
    require(unit == expected_unit and isinstance(user,str) and user and set(targets)=={user},
            "foreign evaluator unit or user")
    values = targets[user]
    require(isinstance(values,dict) and set(values)==set(PARAMETERS) and
            all(type(v) in (float,int) and math.isfinite(v) and PARAMETERS[k][0]<=v<=PARAMETERS[k][1]
                for k,v in values.items()), "invalid evaluator coordinates")
    require(target_fingerprint(values)==expected_fingerprint, "foreign target commitment")
    return content_hash(dict(targets=targets,program="P1"))


def public_contract(catalog, units, design, fairness):
    arms=design["order_within_each_unit"]
    order=[(u,a) for u in units for a in arms]
    require([(slot["unit_id"],slot["arm"]) for _,_,slot in catalog]==order and
            list(units)==list(route.UNITS) and arms==list(route.ARMS), "missing, duplicated or reordered position")
    common=fairness["common"]
    obs=design["observation"]
    policies={a["arm"]:a for a in fairness["arms"]}
    protocol=common["public_inputs"]
    require((common["controller"],common["risk_model"],common["metric"])==
            (CONTROLLER_VERSION,MODEL_VERSION,review.METRIC) and
            obs["windows_s_half_open"]==common["frozen_windows_s"]==list(map(list,review.frozen.WINDOWS)),
            "controller, risk model or scoring window drift")
    rows=[]
    shared={}
    for spec,binding,slot in catalog:
        uid,arm=slot["unit_id"],slot["arm"]
        public,commit=units[uid]
        cfg=native.normalize(slot,binding)
        study=public_study(cfg,slot)
        policy=policies[arm]
        selection=route.select(route.SCOPE,slot)
        runner=native.symbol(selection.runner_type())
        require((spec["unit"],spec["arm"],spec["runner"],spec["policy"])==
                (uid,arm,runner,policy["preference_policy"]) and
                (cfg["reasoning_mode"],cfg["update_rule"])==(policy["reasoning_mode"],policy["update_rule"]) and
                spec["scorer"]==native.symbol(review.frozen.slot_report) and spec["windows"]==obs["windows_s_half_open"]
                and spec["score_schema"]==review.frozen.VERSION, "arm or scoring route mismatch")
        require(commit.unit==uid and commit.public_hash==spec["public_input_sha256"]==content_hash(public)
                and cfg["programs"]==public["programs"]==design["sampling"]["programs"]
                and cfg["initial"]==public["adaptation_initial"] and study["evaluation_initial"]==public["evaluation_initial"],
                "wrong public unit contexts")
        contexts=groups(cfg["initial"],study["evaluation_initial"])
        a,f=study["phases"]
        require(contexts==a["context_groups"]+f["context_groups"] and contexts[-1]==commit.evaluation_context
                and a["source_frames"]==obs["adaptation"] and f["source_frames"]==obs["frozen"]
                and a["learning"] is True and f["learning"] is False and
                study["evaluation_feedback"]==common["frozen_feedback"], "phase or feedback boundary drift")
        require(cfg["feedback_program"]==obs["feedback_program"] and
                study["adaptation_feedback_limit"]==policy["adaptation_feedback_limit"]==obs["adaptation_opportunities_max"]
                and study["feedback_query_indices"]==common["query_indices_per_episode"]
                and cfg["max_frames"]==obs["frames_per_arm"] and cfg["protocol"]==protocol["protocol"]
                and cfg["run_limits"]==protocol["run_limits"] and not cfg["initial_preferences"]
                and study["collision_rule"]==common["collision_rule"] and study["resume"] is False,
                "feedback, prior, budget or collision handling drift")
        require(all(binding[k]==v for k,v in obs["real_model_reference"].items()) and
                binding["max_wall_time_s"]==design["limits_not_permission"]["per_slot"]["wall_s"],
                "model or resource mismatch")
        # Compare every normalized public setting except the two treatment fields and slot metadata.
        common_id=content_hash(dict(config={k:v for k,v in cfg.items() if k not in ("reasoning_mode","update_rule","g6_binding")},
                                    binding=binding,study={k:v for k,v in study.items() if k!="arm"}))
        require(shared.setdefault(uid,common_id)==common_id, "within-unit config or learner alias mismatch")
        rows.append(dict(position=len(rows)+1,unit=uid,arm=arm,slot_id=slot["slot_id"],runner=runner,
                         policy=policy["preference_policy"],matched_settings_sha256=common_id,
                         expected_target_fingerprint=commit.target_fingerprint,context_fingerprints=contexts))
    check_group_shape([(r["expected_target_fingerprint"],r["context_fingerprints"]) for r in rows if r["arm"]=="full"],
                      set(),set())
    return rows


def report():
    receipt=review.load(review.prepared.BASE+"receipt.json",review.prepared.RECEIPT)
    design,fairness=(review.load(*review.INPUTS[k]) for k in ("design","fairness"))
    require(receipt["design_sha256"]==review.INPUTS["design"][1] and design["fairness_sha256"]==review.INPUTS["fairness"][1],
            "unmatched design and draw")
    units=review.sealed_units()
    rows=public_contract(list(native.inputs()),units,design,fairness)
    # No attempt to open the owner file; only compare its sealed package commitment.
    exposure=review.load(review.prepared.BASE+"exposure-after.json",receipt["package_sha256"]["exposure-after.json"])
    require([(r["unit"],r["expected_target_fingerprint"],r["context_fingerprints"]) for r in rows if r["arm"]=="full"]==
            [(g["unit"],g["target"],g["contexts"]) for g in exposure["drawn_groups"]], "exposure mapping drift")
    require(receipt["redraws"]==0 and not any(receipt["overlap_counts"].values()),"unexpected exposure overlap or redraw")
    pins={path:h for h,path in (s.split("  ",1) for s in sealed(PREVIOUS+"SHA256SUMS",PREVIOUS_SEAL).decode().splitlines())}
    batch,audit=(review.load(PREVIOUS+n,pins[PREVIOUS+n]) for n in ("fixture-batch.json","review.json"))
    require(batch["research_slots"]==batch["external_requests"]==audit["research_units"]==audit["paid_calls"]==0 and
            batch["execution_kind"]=="OFFLINE_SDK_PROBE" and audit["adaptation_frames"]+audit["frozen_frames"]==900,
            "prior evidence is not the disconnected full fixture")
    from scripts.g6_dev05_sdk_supervisor import SDKProbe
    from tests.g6_disclosed_full_runner import public_goal
    helper="tests/g6_disclosed_full_runner.py"
    sealed(helper,pins[helper])
    synthetic=target_fingerprint(public_goal("disclosed")["disclosed"])
    # full_slot depends only on workload and sid. No authority is supplied or opened.
    probe=SDKProbe(None,b"",workload="disclosed_full")
    for row,previous in zip(rows,batch["runs"],strict=True):
        sid=row["slot_id"]
        full=probe.full_slot(sid)
        require(previous["slot_id"]==sid and previous["status"]=="COMPLETED" and previous["exit_code"]==0 and
                previous["cost"]["attempts"]==(sum(audit["local_attempts"].values()) if full else 3),
                "fixture roster, workload or cost mismatch")
        row["prior_fixture"]="disclosed_full_900" if full else "transport_only"
        try:
            execute_slot("NO_PLAN","NO_AUTH",sid)
        except PermissionError as e:
            require(str(e)=="DEV-05 native selection is offline only; no dispatch", "unexpected entry refusal")
        else:
            raise ValueError("unreviewed research entry opened")
        row["ordinary_entry"]="REFUSED"
    return dict(schema="dev05_matched_entry_review_v1",decision="HOLD_NO_RESEARCH_DISPATCH",rows=rows,
                declared_units=len(units),declared_contrasts=len(design["order_within_each_unit"])-1,
                feedback=common_feedback(fairness),draw_sha256=review.prepared.RECEIPT,
                prior_disclosed_goal_matches=[u for u,(_,b) in units.items() if b.target_fingerprint==synthetic],
                owner_package_commitment=receipt["package_sha256"]["owner/hidden-targets.json"],
                research_target_runtime_binding="NOT_VERIFIED",observed_research_pairs=0,
                hidden_targets_read=False,new_runs=0,paid_calls=0,scientific_support="NOT_EVALUATED")


def common_feedback(fairness):
    common=fairness["common"]
    return dict(program=common["public_inputs"]["feedback_program"],queries_per_episode=common["query_indices_per_episode"],
                frozen=common["frozen_feedback"],windows=common["frozen_windows_s"])


if __name__=="__main__":
    if len(sys.argv)!=1:
        raise SystemExit("Fixed public inputs only")
    sys.addaudithook(native.guard)
    print(json.dumps(report(),sort_keys=True,indent=2,allow_nan=False))
