"""Exact coefficient and rank checks. No state input, sample generation or project imports."""
import ast
import hashlib
import json
from fractions import Fraction as F
from pathlib import Path

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[2]
PARENT="docs/plans/20261205_g6_conflict_feedback_design_v1"
SOURCE="src/responsivegpt/"
ALLOWED={PARENT+"/protocol.json",PARENT+"/SHA256SUMS"} | {SOURCE+p+".py" for p in (
    "application/longitudinal_risk","application/execution_runner","application/execution_service",
    "application/control_proposal","simulation/longitudinal_env","simulation/feedback_evaluator","domain/preference_state")}


def require(ok,message):
    if not ok:
        raise ValueError(message)


def constant(name,key):
    for node in ast.parse((ROOT/(SOURCE+name+".py")).read_text()).body:
        if isinstance(node,ast.Assign) and any(isinstance(t,ast.Name) and t.id==key for t in node.targets):
            return ast.literal_eval(node.value)
    raise ValueError("missing native constant: "+key)


def coefficients(dt,k,n):
    """Response coefficients per unit bias, not vehicle states."""
    q=1-k*dt
    gains=[(1-q**i)/k for i in range(n+1)]
    travel=dt*sum((a+b)/2 for a,b in zip(gains,gains[1:]))
    return gains[-1],travel


def error_extrema(left,right,reference,lower,upper):
    """Range of |left-reference| - |right-reference| over ONE common nuisance variable."""
    require(lower<=upper,"invalid uncertainty interval")
    ends={lower,upper}
    for intercept,slope in (left,right):
        if slope:
            cross=(reference-intercept)/slope
            if lower<=cross<=upper:
                ends.add(cross)
    def error(line,x):
        return abs(line[0]+line[1]*x-reference)
    values=[error(left,x)-error(right,x) for x in ends]
    return min(values),max(values)


def robust_order(interval,floor):
    lo,hi=interval
    require(floor>0 and lo<=hi,"invalid rank bounds")
    return 1 if lo>floor else -1 if hi < -floor else 0


def distinct_claim(calibration,probe):
    """Orders are signs of physical speed for the speed-favouring option, not display positions."""
    return calibration in (-1,1) and probe == -calibration


def validate(p):
    require(p["status"]=="PAPER_ONLY_PARTIAL_CERTIFICATE_NO_DISPATCH" and
            p["execution"]==dict(dispatch_argv=None,new_inputs=0,registered_slots=0,model_calls=0,
                                 holdout_access=False,change_primary_endpoint=False),"execution scope")
    require(set(p["sources"])==ALLOWED,"source allowlist")
    for name,digest in p["sources"].items():
        path=ROOT/name
        require(path.resolve()==path and hashlib.sha256(path.read_bytes()).hexdigest()==digest,"changed source: "+name)
    old=json.loads((ROOT/PARENT/"protocol.json").read_text())
    require(old["status"]=="DESIGN_ONLY_NOT_AUTHORIZED" and old["offer"]["priority_write_authority"] is False and
            old["budget"]["feedback_opportunities"]==8 and old["endpoint"]["counts"]==[45,75],"parent changed")
    cfg=p["prediction"]; dt,k,n=F(cfg["step_s"]),F(cfg["speed_gain"]),cfg["steps"]
    require(dt==F(str(constant("application/longitudinal_risk","DT"))) and k==F(2,5) and n==5
            and dt*n==1 and cfg["common_leader_travel"]=="[0,30*T]","wrong forecast boundary")
    require(cfg["outputs"]==["terminal_speed_error","terminal_headway_error","rms_actual_jerk"] and
            p["isolation"]["public_only"]==["current_observation","current_public_snapshot",
                                            "clock_and_binding_validity","common_constraints"] and
            p["isolation"]["private"]=="verify rank after menu commitment; no menu selection or private veto visible to agent",
            "prediction/visibility drift")
    dz=constant("simulation/feedback_evaluator","DEADZONES")
    floors=p["eligibility"]
    fv,fh,fj=(F(floors[k]) for k in ("min_speed_error_difference_mps","min_headway_error_difference_s",
                                      "max_rms_jerk_difference_mps3"))
    require([fv,fh,fj]==[F(str(dz[d])) for d in ("progress_speed_mps","following_margin_s","comfort_jerk_mps3")]
            and floors["strict_separation"] is True and floors["require_zero_comfort_loss_both"] is True,"tolerance drift")
    jr=constant("domain/preference_state","PARAMETERS")["comfort_jerk_mps3"]
    single_upper=2*F(str(jr[1]))*dt**2
    require(single_upper < fv,"single-step verdict changed")
    s,b=coefficients(dt,k,n)
    nominal_beta=F(str(jr[2]))*dt
    # At zero previous acceleration the native default comfort setting leaves a nonempty
    # bias/target-offset interval. This is an existence bound, not a selected observation.
    require(s>0 and b>0 and fv < 2*nominal_beta*s and nominal_beta*s < (1-nominal_beta)/k,
            "speed-separation or bias-headroom proof failed")
    require(p["gates"]==dict(one_step="INSUFFICIENT_SPEED_SEPARATION",
            one_tick_in_model_domain="CONDITIONALLY_FEASIBLE_WIDE_GAP",opposite_physical_order="NOT_ESTABLISHED",
            opportunity_frequency="NOT_MEASURED",realized_window_benefit="NOT_EVALUATED"),"unsupported claim")
    return single_upper,s,b


if __name__=="__main__":
    bound,s,b=validate(json.loads((HERE/"contract.json").read_text()))
    print(f"PAPER_ONLY: one-step upper={bound}; tick speed gain={s}; travel gain={b}; transfer not established")
