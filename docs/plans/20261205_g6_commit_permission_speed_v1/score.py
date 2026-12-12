"""Preregistered reduction of independently verified frozen windows; never run a policy."""
import math
from statistics import mean

from responsivegpt.evaluation.preference_fixed_windows import WINDOWS
from responsivegpt.domain.preference_state import PARAMETERS


def numeric(x):
    return type(x) in (int, float) and math.isfinite(x)


def frozen_loss(windows):
    """Accept only episode:2 rows; preserve a missing or censored composite as None."""
    scores = {}
    for row in windows:
        w = tuple(row["window_s"])
        if row["episode_id"] != "episode:2" or w not in WINDOWS or w in scores:
            raise ValueError("wrong phase, interval or duplicate")
        score = row["score"]
        n = round((w[1]-w[0])*5)
        value = score["value"]
        valid = score["valid_count"]
        if type(valid) is not int or score["total_count"] != n or not 0 <= valid <= n:
            raise ValueError("invalid frozen window denominator")
        if score["status"] == "observed":
            terms = score["losses"]
            if (valid != n or not numeric(value) or value < 0 or set(terms) != set(PARAMETERS)
                    or not all(numeric(v) and v >= 0 for v in terms.values())
                    or not math.isclose(mean(terms.values()), value, abs_tol=1e-12, rel_tol=0)):
                raise ValueError("observed loss inconsistent with complete window")
        elif score["status"] not in ("unknown", "censored") or value is not None:
            raise ValueError("invalid native missing window")
        scores[w] = value
    if any(scores.get(w) is None for w in WINDOWS):
        return None
    return mean(scores[w] for w in WINDOWS)


def pair(allow, block, *, expected_sign, first_proposal, integrity_verified):
    """Requires upstream ownership, prefix and matching commit/would-write receipt checks.

    first_proposal is None only if both observed arms have no qualifying write.
    Do not call this mechanism classifier on unverified or incomplete run histories.
    """
    if integrity_verified is not True or type(expected_sign) is not int or expected_sign not in (-1,1):
        raise ValueError("pair not verified or unspecified direction")
    a, b = frozen_loss(allow), frozen_loss(block)
    delta = None if a is None or b is None else a-b
    if first_proposal is None:
        exercise = "NO_WRITE"
        if delta not in (None, 0):
            raise ValueError("no-write pair diverged")
    else:
        dim, step = first_proposal["dimension"], first_proposal["delta"]
        if dim not in PARAMETERS or not numeric(step) or step == 0:
            raise ValueError("invalid authorized write")
        exercise = ("OTHER_COORDINATE" if dim != "progress_speed_mps" else
                    "EXPECTED_SPEED_DIRECTION" if expected_sign*step > 0 else "WRONG_SPEED_DIRECTION")
    sign = "MISSING" if delta is None else "LOWER" if delta < 0 else "HIGHER" if delta > 0 else "TIE"
    return dict(allow=a, block=b, delta=delta, exercise=exercise, loss_direction=sign)


def joint(cells):
    """The two enrolled targets remain in the denominator, including an interrupted pair."""
    if set(cells) != {"c01","c02"}:
        raise ValueError("must account for both registered pairs")
    observed = [v for v in cells.values() if v is not None and v["delta"] is not None]
    if len(observed) < 2:
        status = "INCOMPLETE"
    elif all(v["exercise"] == "EXPECTED_SPEED_DIRECTION" and v["delta"] < 0 for v in observed):
        status = "CONSISTENT_IN_FIXTURE"
    else:
        status = "JOINT_PREDICTION_NOT_MET"
    return dict(enrolled=2, observed_pairs=len(observed), status=status, cells=cells)
