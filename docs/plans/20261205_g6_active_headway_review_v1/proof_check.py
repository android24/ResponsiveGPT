"""Exact coefficient checks for the reverse-branch review, without states or trajectories."""
import ast
import hashlib
import json
from fractions import Fraction as F
from pathlib import Path

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[2]
PARENT=HERE.parent/"20261205_g6_conflict_menu_feasibility_v1"
SRC="src/responsivegpt/"


def require(ok,why):
    if not ok:
        raise ValueError(why)


def pinned(path,digest):
    require(path.resolve()==path and hashlib.sha256(path.read_bytes()).hexdigest()==digest,"source drift: "+str(path))


def literal(path,key):
    for node in ast.parse(path.read_text()).body:
        if isinstance(node,ast.Assign) and any(isinstance(x,ast.Name) and x.id==key for x in node.targets):
            return ast.literal_eval(node.value)
    raise ValueError("missing constant "+key)


def closer_high(lo,hi,ref,floor):
    """The higher endpoint beats the lower in absolute error by strictly more than floor."""
    require(lo<=hi and floor>0,"invalid order or tolerance")
    return hi-lo>floor and 2*ref>lo+hi+floor


def active_coefficients(d,k,c,h):
    # Coefficients of previous acceleration and leader increment in a2 - a1.
    return -(d*(k+c*h)+c*d*d/2),c


def width_slack(d,c,max_speed,comfort):
    return 2*comfort*d-c*max_speed*d


def leader_increment_columns(d,k,c,h,n):
    """Coefficient columns of terminal (ego travel, ego speed, leader travel); no input path."""
    columns=[]
    for j in range(n):
        x=v=F(0)
        for i in range(n):
            da=c*(int(j<i)-x)-(k+c*h)*v
            x,v=x+d*v+d*d*da/2,v+d*da
        columns.append((x,v,F(1)))
    return columns


def verify(record):
    pinned(PARENT/"SHA256SUMS",record["parent_inventory_sha256"])
    pinned(PARENT/"contract.json",record["parent_contract_sha256"])
    parent=json.loads((PARENT/"contract.json").read_text())
    risk=SRC+"application/longitudinal_risk.py"
    params=SRC+"domain/preference_state.py"
    env=SRC+"simulation/longitudinal_env.py"
    for name in (risk,params,env):
        pinned(ROOT/name,parent["sources"][name])
    cfg=parent["prediction"]
    d,k,n=F(cfg["step_s"]),F(cfg["speed_gain"]),cfg["steps"]
    c=F(1,5)  # Literal coefficient of min(0, gap-2-v*h) in the pinned controller.
    require(record["horizon"]==dict(step_s=str(d),steps=n,terminal_common_leader_travel=cfg["common_leader_travel"])
            and n*d==1,"horizon drift")
    limits=literal(ROOT/params,"PARAMETERS")
    jmax=F(str(limits["comfort_jerk_mps3"][1]))
    hmin,hmax=(F(str(x)) for x in limits["following_margin_s"][:2])
    vmax=F(30)  # Physical speed cap, independent of the public preference.
    eligibility=parent["eligibility"]
    require(eligibility==dict(min_speed_error_difference_mps="1/2",min_headway_error_difference_s="1/10",
        max_rms_jerk_difference_mps3="1/10",require_zero_comfort_loss_both=True,strict_separation=True),"tolerance drift")
    floor=F(eligibility["min_speed_error_difference_mps"])
    require(record["execution"]==parent["execution"] and record["scope"]=="G6_PAPER_ONLY","execution scope")
    slack=width_slack(d,c,vmax,jmax)
    require(slack==0 and jmax==3,"max comfort no longer equals the outer prefix width")
    lam_min=-active_coefficients(d,k,c,hmin)[0]
    require(lam_min>0,"no strict width penalty for distinct biases")
    # The induced infinity norm of the active affine difference matrix is bounded
    # at both h endpoints: each row's absolute sum is convex in h.
    norm=1+d
    for h in (hmin,hmax):
        K=k+c*h
        require(abs(1-c*d*d/2)+abs(d-K*d*d/2)<=norm and
                abs(c*d)+abs(1-K*d)<=norm,"matrix bound")
        fourth,last=leader_increment_columns(d,k,c,h,n)[-2:]
        require(tuple(x-y for x,y in zip(fourth,last))==(c*d*d/2,c*d,0),"terminal-only alias")
    gain=d*sum(norm**i for i in range(n))
    rounding=F(1,2*10**12)
    rounded_speed=gain*2*rounding/lam_min
    require(rounded_speed<floor and 2*jmax*d*d<floor,"speed separation not excluded")
    require(record["findings"]==dict(terminal_displacement_only="INSUFFICIENT_FOR_ACTIVE_DYNAMICS",
            uniform_affine_pair_over_outer_paths="RULED_OUT_AT_REQUIRED_SEPARATION",
            mixed_or_limited_native_pair="NOT_ESTABLISHED_NOT_RULED_OUT",
            opposite_physical_order="NO_CERTIFICATE",observed_frequency=None,scientific_transfer_result=None)
            and record["decision"]=="PARK_TRANSFER_KEEP_WITHIN_CLASS_RECOGNITION_AS_QUESTION","unsupported conclusion")
    return dict(prefix_accel_span=c*vmax*d,lambda_min=lam_min,
                last_prefix_speed_coefficient=c*d,rounding_only_speed_bound=rounded_speed)


if __name__=="__main__":
    r=verify(json.loads((HERE/"decision.json").read_text()))
    print("PAPER_ONLY; no reverse certificate;",{k:str(v) for k,v in r.items()})
