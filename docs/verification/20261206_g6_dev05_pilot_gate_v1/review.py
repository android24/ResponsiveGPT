"""Recheck public admission evidence; no capability to construct a run or issue a release."""
import ast
from datetime import datetime
import inspect
import json
from pathlib import Path
import sys
from textwrap import dedent
from unittest.mock import patch

from responsivegpt.application import g6_sdk_release as sdk
from responsivegpt.interface import g6_cloud_development as ordinary
from scripts.audit_g6_dev04_criteria import require, sealed
from scripts.audit_g6_dev05_evaluator_handoff import guard
from scripts.g6_dev05_frame_evaluation import ev, permit

HERE = Path(__file__).resolve().parent
AS_OF = "2026-12-06T21:51:23+08:00"


def public_record(manifest):
    return json.loads(sealed(manifest["path"],manifest["sha256"]))


def public_member(manifest, name):
    source = sealed(manifest["path"],manifest["sha256"])
    pins = {path: digest for digest,path in (line.split("  ",1) for line in source.decode().splitlines())}
    path = str(Path(manifest["path"]).parent/name)
    return json.loads(sealed(path,pins[path]))


def required_keys(verifier):
    """Extract the actual exact-set predicate, not the set of names in the whole file."""
    tree = ast.parse(dedent(inspect.getsource(verifier)))
    found = [ast.literal_eval(n.comparators[0]) for n in ast.walk(tree)
             if isinstance(n,ast.Compare) and len(n.ops)==1 and isinstance(n.ops[0],ast.Eq)
             and isinstance(n.left,ast.Call) and isinstance(n.left.func,ast.Name)
             and n.left.func.id=="set" and isinstance(n.comparators[0],ast.Set)]
    require(len(found)==1,"manifest predicate changed; re-review source")
    return sorted(found[0])


def refusal(probe, reason):
    try:
        probe()
    except PermissionError as exc:
        require(str(exc)==reason, "unexpected rejection: "+str(exc))
        return str(exc)
    raise ValueError("gate unexpectedly opened")


def review():
    evidence = json.loads((HERE/"before/DEV-05.json.txt").read_bytes())
    matrix = public_member(evidence["isolated_controls_v1"],"matrix.json")
    previous = public_member(evidence["prospective_admission_v1"],"decision.json")
    design = public_record(evidence["pilot_design"])
    window = public_record(evidence["start_window_v1"])["machine_window"]
    draw = public_record(evidence["offline_preparation"]["receipt"])
    roster = ev.public_catalog()
    arms = design["order_within_each_unit"]
    require(matrix["research_slots"]==matrix["new_qualified_pairs"]==matrix["external_requests"]==0
            and [r["arm"] for r in matrix["rows"]]==arms and
            [r["origin"] for r in matrix["rows"]]==["new_control"]*4+["sealed_full"] and
            all(len(r["feedback"])==8 and r["frozen_feedback_withheld"]==4
                and len(r["window_losses"])==2 and r["frames"]==900 for r in matrix["rows"]),
            "disclosed matrix provenance changed")
    require(draw["indices"]==[1,2] and draw["redraws"]==0 and not any(draw["overlap_counts"].values())
            and len(roster)==10 and [r["arm"] for r in roster.values()]==arms*2,"prospective roster changed")
    probes = []
    # A change that reaches plan/config lookup fails this audit, never runs an experiment.
    with patch.object(ordinary,"slot_config",side_effect=AssertionError("reached config lookup")) as lookup:
        for sid, row in roster.items():
            block = refusal(lambda:ordinary.execute_slot("NO_PLAN","NO_AUTH",sid),
                            "DEV-05 native selection is offline only; no dispatch")
            frame = refusal(lambda:permit(dict(row,purpose="verify_research_evaluator_no_dispatch")),
                            "not a substitute-only opening")
            probes.append(dict(slot=sid,ordinary_entry=block,substitute_permit=frame))
        lookup.assert_not_called()
    no_send, execute = required_keys(ev.handoff.Anchors.checked), required_keys(sdk.checked_manifest)
    require(set(execute)-set(no_send)=={"execution"} and set(no_send)<set(execute)
            and ev.handoff.DOMAIN!=sdk.DOMAIN,"same-manifest incompatibility changed; reassess")
    seconds = max(0,int((datetime.fromisoformat(window["end"])-datetime.fromisoformat(AS_OF)).total_seconds()))
    need = design["limits_not_permission"]["entire_pilot"]["wall_s"]
    require(not window["rolling"] and datetime.fromisoformat(AS_OF)>=datetime.fromisoformat(window["start"])
            and seconds < need==18000,"time assumption no longer applies")
    require(not evidence["dispatchable"] and not evidence["units_executed"] and not evidence["complete_new_pairs"]
            and previous["cost"]["current_signed_cap_in_reviewed_records"] is None and evidence["formal_N"] is None,
            "registered pilot inventory changed")
    return dict(as_of=AS_OF, decision="HOLD_NO_DISPATCH", first_runtime_stop="ordinary.execute_slot -> routing.reject_dispatch",
                primary_engineering_gap="No supervised research entry binds an independent evaluator and both SDK roles to the same approved plan and native run.",
                owner="G6 launcher/supervisor and evaluator integration maintainers", public_probes=probes,
                manifest_contracts=dict(evaluator_no_send=no_send,sdk_execution=execute,same_plan_can_satisfy_both=False,
                                        no_send_is_execution_authority=False),
                substitute_evidence=dict(units=1,controls=4,reused_full=1,observed_windows=10),
                minimum_next_artifact="Non-dispatching public research run-identity verifier, shared plan digest with distinct evaluation and execution signature purposes; negative tests reject all fixture/no-send credentials as execution authority.",
                later_requirements=["isolated owner-side target resolver and two metered SDK roles in the same supervised run",
                                    "external single-use production release and funded policy/book for this exact batch",
                                    "a fresh contiguous authorized machine window and verified stop/reconciliation controls"],
                authorization_in_reviewed_records="NOT_EVIDENCED; historical user budget and intent retained",
                recorded_window_end=window["end"],available_s_at_review=seconds,required_contiguous_s=need,
                research_slots_started=0,planned_research_slots=len(roster),new_pairs_by_control={arm:0 for arm in arms[:-1]},
                formal_N=None,scientific_claims="NOT_EVALUATED",new_frame_runs=0,external_requests=0)


if __name__=="__main__":
    if len(sys.argv)!=1:
        raise SystemExit("Fixed, public, read-only evidence only.")
    sys.addaudithook(guard)
    print(json.dumps(review(),indent=2,sort_keys=True,allow_nan=False))
