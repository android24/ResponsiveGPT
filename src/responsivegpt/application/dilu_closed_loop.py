"""Controlled DiLu rollouts; never infer outcomes from offline risk labels."""

from contextlib import nullcontext
from dataclasses import asdict
import hashlib
import json
import time

from .dilu_protocol import UPSTREAM_COMMIT, DILU_CANDIDATE_SCHEMA


def _usage_context(llm, name):
    return llm.usage_context(name) if hasattr(llm, "usage_context") else nullcontext()


def vehicle_state(env):
    vehicle = env.unwrapped.vehicle
    return {"position": [float(v) for v in vehicle.position], "speed": float(vehicle.speed),
            "lane_index": list(vehicle.lane_index), "crashed": bool(vehicle.crashed),
            "on_road": bool(vehicle.on_road), "time": float(env.unwrapped.time)}


def run_episode(agent, env, scenario, *, seed, max_steps=20, max_wall_seconds=600,
                reflection_enabled=False, split="evaluation", controller="llm", on_step=None):
    if type(max_steps) is not int or max_steps <= 0 or max_wall_seconds <= 0:
        raise ValueError("Positive rollout limits required")
    if split not in {"train", "evaluation"} or controller not in {"llm", "smoke"}:
        raise ValueError("Invalid split or controller")
    if controller == "smoke" and reflection_enabled:
        raise ValueError("Scripted smoke actions cannot create reflection training data")
    experiences, traces = [], []
    result = {"seed": seed, "status": "incomplete", "outcome": "unknown", "steps": traces,
              "reflection": {"status": "not_started", "candidates": [], "reflection_calls": 0}}
    started = time.monotonic()
    try:
        for index in range(max_steps):
            if time.monotonic() - started >= max_wall_seconds:
                raise TimeoutError("Controlled rollout wall-time budget exhausted")
            description = scenario.describe(index)
            available = tuple(int(a) for a in env.unwrapped.get_available_actions())
            before = vehicle_state(env)
            with _usage_context(agent.llm, "reactive"):
                experience, trace = agent.decide(description, available)
            # Keep the decision even when env.step fails; its API cost was already incurred.
            item = {"decision_index": index, **asdict(experience), "trace": trace, "before": before}
            traces.append(item)
            experiences.append(experience)
            _, reward, terminated, truncated, info = env.step(experience.action)
            after = vehicle_state(env)
            item.update({"after": after, "reward": float(reward), "terminated": bool(terminated),
                         "truncated": bool(truncated)})
            if on_step:
                on_step(item)
            if after["crashed"]:
                result.update(status="completed", outcome="collision")
                break
            if terminated or truncated:
                # A simulator time limit counts as survival, not a generic truncated/terminated flag.
                if (truncated and not terminated and after["on_road"]
                        and after["time"] >= float(env.unwrapped.config["duration"])):
                    result.update(status="completed", outcome="success")
                break
        if reflection_enabled and result["outcome"] != "unknown":
            with _usage_context(agent.reflection_llm, "reflection"):
                result["reflection"] = agent.finish_episode(
                    experiences, outcome=result["outcome"], closed_loop=True, approved=False,
                    collision_index=len(experiences) - 1 if result["outcome"] == "collision" else None,
                )
            for candidate in result["reflection"]["candidates"]:
                source_index = candidate["decision_index"]
                candidate["available_actions"] = list(experiences[source_index].available_actions)
                if result["outcome"] == "success":
                    candidate["action_repair_response"] = traces[source_index]["trace"].get("action_repair_response")
                candidate.update({"controlled_outcome": result["outcome"], "decision_index": source_index,
                                  "provenance": {"dataset": "highway_env", "recording_id": f"seed:{seed}",
                                                 "simulation_seed": seed, "split": split}})
                candidate["candidate_id"] = hashlib.sha256(
                    json.dumps(candidate, sort_keys=True, allow_nan=False).encode()).hexdigest()
        else:
            result["reflection"]["status"] = "disabled" if not reflection_enabled else "unavailable_unknown_outcome"
    except Exception as exc:
        result.update(status="failed", error={"type": type(exc).__name__, "message": str(exc)})
    result["elapsed_seconds"] = time.monotonic() - started
    result["decision_count"] = len(traces)
    return result


def candidate_batch(episodes, *, memory_sha256, split, controller, environment):
    return {"schema_version": DILU_CANDIDATE_SCHEMA, "upstream_commit": UPSTREAM_COMMIT,
            "source_memory_sha256": memory_sha256, "split": split, "controller": controller,
            "closed_loop": True, "environment": environment,
            "candidates": [candidate for ep in episodes if ep["status"] == "completed"
                           for candidate in ep["reflection"]["candidates"]]}
