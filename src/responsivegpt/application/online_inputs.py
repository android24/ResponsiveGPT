"""Input isolation for replay conditioned on curated clips and interaction targets."""

from dataclasses import replace


RISK_INPUT_PROTOCOL = "risk_current_observation_v1"
ACTOR_FIELDS = ("id", "class", "lane_id", "x", "y", "vx", "vy", "ax", "ay")


def current_input_metadata(metadata):
    from .baselines import recording_id_from_metadata

    recording = recording_id_from_metadata(metadata or {})
    return {"recordingId": recording} if recording is not None else {}


def current_risk_scene(scene):
    observation = getattr(scene, "traffic_observation", None)
    cleaned = None
    observed_vrus = None
    if observation is not None:
        def actor(value):
            return {key: value[key] for key in ACTOR_FIELDS if key in value}

        cleaned = {"ego": actor(observation["ego"]),
                   "vehicles": [actor(value) for value in observation["vehicles"]]}
        if "available_actions" in observation:
            cleaned["available_actions"] = list(observation["available_actions"])
        observed_vrus = any(
            str(value.get("class", "")).strip().lower() in {"pedestrian", "bicycle", "cyclist"}
            for value in [cleaned["ego"], *cleaned["vehicles"]]
        )
    return replace(scene, min_ttc_raw=None, min_thw_raw=None, min_dhw_raw=None,
                   event_type=None, duration_s=None, lane_change=None,
                   lane_change_direction=None, vrus_present=observed_vrus,
                   traffic_observation=cleaned)


def replay_input_policy(args):
    episode = args.mode == "episode"
    selection = str(getattr(args, "frame_selection", "all") or "all")
    return {
        "protocol": RISK_INPUT_PROTOCOL if episode else "retrospective_event_summary_v1",
        "mode": args.mode,
        "frame_selection": selection,
        "current_frame_input_eligible": episode and selection == "all",
        "selection_scope": ("all_source_frames" if episode and selection == "all" else
                            "retrospective_top_risk_frames" if episode else "event_summary_statistics"),
        "conditioning": "curated_clip_ego_and_interaction_target_not_online_actor_discovery",
    }
