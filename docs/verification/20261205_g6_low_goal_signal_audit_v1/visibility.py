"""Algebraic sensitivity check on the observed messages; no agent or counterfactual rollout."""
import argparse
import json
from pathlib import Path

from audit import H, V, J, DEADZONES, differences, read, require
from responsivegpt.domain.preference_state import PARAMETERS

HERE = Path(__file__).resolve().parent


def visibility(profile, messages, reserved_s, reply_s, reply):
    # Only source-window measurements and delivered signs, never the evaluator's hidden goal.
    pre = [(w["observed"],w["delivered_direction"]) for w in messages
           if w["arrival_s"] <= reserved_s and w["delivered_dimension"] == H]
    require(len(pre) == sum(w["arrival_s"] <= reserved_s for w in messages)
            and {s for _,s in pre} == {-1,1}, "certificate only applies to this headway-only prefix")
    require(reply_s > reserved_s and reply == 0, "neutral headway answer must be later")
    # Is a speed above the public setting by MORE than one P2 deadzone still compatible?
    speed = profile[V]+DEADZONES[V]+.01
    low, high = PARAMETERS[H][:2]
    for obs, sign in pre:
        required = DEADZONES[H]*max(1.,abs(speed-obs[V])/DEADZONES[V],max(0.,obs[J]-profile[J])/DEADZONES[J])
        if sign > 0:
            low=max(low,obs[H]+required)
        else:
            high=min(high,obs[H]-required)
    require(low < high, "no strict opposite-direction witness")
    witness={H:(low+high)/2, V:speed, J:profile[J]}
    for obs,sign in pre:
        residual, norm = differences(obs,witness)
        require(norm[H]>max(1+1e-12,norm[V],norm[J]) and residual[H]*sign<0,"witness does not encode the trace")
    # For a +headway winner, |g_v-v|/dz_v <= (g_h-h)/dz_h.
    # A neutral P2 bounds g_h from above, but this bound did not exist at reservation.
    max_h=profile[H]+DEADZONES[H]+1e-12
    upper=min(obs[V]+DEADZONES[V]*(max_h-obs[H])/DEADZONES[H] for obs,s in pre if s>0)
    return dict(compatible_faster_target_before_answer=witness,feasible_headway_interior=[low,high],
                conditional_speed_target_upper_after_answer=upper, public_setting=profile[V],
                assumptions="exact known P1/P2 encoder, reconstructed mean observations, stable targets; other latent coordinates not disclosed to the learner")


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode",choices=("record","check"))
    mode=parser.parse_args().mode
    data=read(HERE/"audit.json")
    p1=[r for r in data["windows"] if r["feedback_id"].startswith("P1:")]
    p2,=[r for r in data["windows"] if r["feedback_id"].startswith("P2:")]
    require(p2["delivered_dimension"]==H,"answer on different coordinate")
    r=visibility(data["profile"],p1,data["request"]["at_s"],p2["arrival_s"],p2["delivered_direction"])
    path=HERE/"visibility.json"
    if mode=="record":
        with path.open("x") as f:
            json.dump(r,f,sort_keys=True,indent=2,allow_nan=False)
            f.write("\n")
    else:
        require(read(path)==r,"visibility certificate changed")
    print(r)
