"""Explicit actions on frozen current observations, never inferred from risk labels."""

import hashlib
import json
import math
from dataclasses import replace
from urllib.parse import urlsplit

from .dilu_protocol import ACTION_DESCRIPTIONS
from .online_inputs import current_input_metadata as current_action_metadata


ACTION_PROTOCOL = "explicit_action_v1"
ACTION_INPUT_PROTOCOL = "current_observation_only_v1"


def current_action_scene(scene):
    """Remove retrospective annotations before any action module sees the scene."""
    snapshot = observation_snapshot(scene)
    observed_vrus = any(
        actor["class"].strip().lower() in {"pedestrian", "bicycle", "cyclist"}
        for actor in [snapshot["ego"], *snapshot["vehicles"]]
    )
    return replace(scene, min_ttc_raw=None, min_thw_raw=None, min_dhw_raw=None,
                   event_type=None, duration_s=None, lane_change=None,
                   lane_change_direction=None, vrus_present=observed_vrus,
                   traffic_observation={key: snapshot[key] for key in
                                        ("ego", "vehicles", "available_actions")})


def action_generation_settings(llm, *, dilu):
    model = llm.primary_model
    transport = getattr(llm, "transport", "openai_chat")
    endpoint = urlsplit(str(llm.anthropic_client.base_url if transport == "anthropic_messages" else llm.client.base_url))
    supports_sampling = not model.startswith("gpt-5")
    return {"model": model, "endpoint_host": endpoint.hostname,
            "fallback_model": llm.fallback_model,
            "temperature": (0.0 if dilu else 0.4) if supports_sampling else None,
            "seed": llm.seed if supports_sampling and transport == "openai_chat" and llm.seed else None,
            "transport": transport, "endpoint_path": endpoint.path,
            "thinking_mode_requested": "disabled" if transport == "anthropic_messages" else "not_requested",
            "seed_supported": supports_sampling and transport == "openai_chat",
            "max_completion_tokens": 2000 if dilu else llm.max_completion_tokens}


def canonical_hash(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"),
                                     ensure_ascii=False, allow_nan=False).encode()).hexdigest()


def observation_snapshot(scene):
    values = scene if isinstance(scene, dict) else vars(scene)
    frame = values.get("frame_index")
    observation = values.get("traffic_observation")
    if type(frame) is not int or frame < 0 or not isinstance(observation, dict):
        raise ValueError("Explicit actions require source frames and current multi-actor observations")
    actions = observation.get("available_actions")
    if (not isinstance(actions, list) or not actions
            or any(type(a) is not int or a not in range(5) for a in actions)
            or len(set(actions)) != len(actions)):
        raise ValueError("Invalid observed action mask")

    def actor(value):
        result = {k: str(value.get(k, "unknown")) for k in ("id", "class", "lane_id")}
        for key in ("x", "y", "vx", "vy", "ax", "ay"):
            number = value.get(key)
            if number is None and key in {"ax", "ay"}:
                result[key] = None
            elif type(number) not in (int, float) or not math.isfinite(number):
                raise ValueError(f"Invalid current actor {key}")
            else:
                result[key] = float(number)
        return result

    vehicles = [actor(v) for v in observation["vehicles"]]
    vehicles.sort(key=lambda v: (v["id"], v["x"], v["y"]))
    return {"schema_version": "action_observation_v1", "dataset": str(values["scene_type"]).lower(),
            "frame_index": frame, "ego": actor(observation["ego"]), "vehicles": vehicles,
            "available_actions": sorted(actions), "scope": "observed_clip_actors_not_complete_road"}


def action_prompt(snapshot):
    return (
        "\n[Explicit Action Output]\nChoose the next discrete maneuver from the available actions. "
        "Return an additional JSON field action_id as an integer. This is a maneuver choice, "
        "not a conversion of risk_level or is_potential_violation. Keep recommended_action consistent. "
        "Lane changes are not intersection turns. Do not assume unseen lanes or actors.\n"
        + json.dumps({"observation": snapshot,
                      "actions": {a: ACTION_DESCRIPTIONS[a] for a in snapshot["available_actions"]}},
                     ensure_ascii=False, allow_nan=False)
    )


def attach_action_contract(decision, snapshot):
    action = decision.get("action_id")
    if type(action) is not int or action not in snapshot["available_actions"]:
        raise ValueError("Missing, invalid or unavailable native action_id; no risk-to-action fallback")
    decision["_action_contract"] = {
        "version": ACTION_PROTOCOL, "observation_sha256": canonical_hash(snapshot),
        "source_frame_index": snapshot["frame_index"], "available_actions": snapshot["available_actions"],
        "origin": "native_model_action",
    }
    return decision
