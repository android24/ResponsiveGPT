"""Current-frame kinematics only; no clip labels, minima or future trajectories."""

import math


def _number(row, *keys):
    for key in keys:
        try:
            value = float(row.get(key))
        except (TypeError, ValueError):
            continue
        if math.isfinite(value):
            return value
    return None


def _actor(row):
    return {
        "id": str(row.get("trackId", row.get("id", "unknown"))),
        "class": str(row.get("class", "unknown")),
        "x": _number(row, "xCenter", "x"), "y": _number(row, "yCenter", "y"),
        "vx": _number(row, "xVelocity", "vx"), "vy": _number(row, "yVelocity", "vy"),
        "ax": _number(row, "xAcceleration", "ax"), "ay": _number(row, "yAcceleration", "ay"),
        "lane_id": str(row.get("laneId", "unknown")),
    }


def traffic_observation(frame_rows, ego_row, *, mirrored_row=None):
    if ego_row is not None:
        ego = _actor(ego_row)
    else:
        row = mirrored_row or {}
        ego = _actor({
            "trackId": row.get("egoTrackId", "ego"),
            **{key: row.get("ego_" + key) for key in (
                "xCenter", "yCenter", "xVelocity", "yVelocity", "xAcceleration", "yAcceleration",
            )},
        })
    vehicles = []
    for row in frame_rows:
        if row is ego_row or str(row.get("is_ego", "")).lower() in {"1", "true", "yes"}:
            continue
        actor = _actor(row)
        if actor["id"] != "unknown" and actor["id"] == ego["id"]:
            continue
        vehicles.append(actor)
    return {"ego": ego, "vehicles": vehicles, "available_actions": [1, 3, 4],
            "action_space_reason": "lane topology unavailable; longitudinal actions only",
            "observation_scope": "current_frame_clip_actors"}
