"""Bounded highway-env validation using the hash-verified upstream scenario code."""

import argparse
import importlib
import importlib.metadata
import json
from pathlib import Path
import sys

from ..application.dilu_closed_loop import run_episode, candidate_batch
from ..application.dilu_memory import DiLuMemory
from ..application.dilu_protocol import DiLuAgent, DiLuExperience, UPSTREAM_COMMIT
from ..infrastructure.account_config import load_private_env, compatible_api_settings
from .import_dilu_seed import git_blob_sha, write_artifact
from .experiment_fingerprint import _method_source_hashes, METHOD_VERSION


UPSTREAM_FILES = {
    "dilu/__init__.py": "e69de29bb2d1d6434b8b29ae775ad8c2e48c5391",
    "dilu/scenario/__init__.py": "e69de29bb2d1d6434b8b29ae775ad8c2e48c5391",
    "dilu/scenario/envScenario.py": "b4a3d268f4d973745b66bba873e67887f3f26965",
    "dilu/scenario/DBBridge.py": "a68d68279583335ba7d016705e31a5892f2305d9",
    "dilu/scenario/envPlotter.py": "93ca42c15c44c036df5137c9881118403db63e74",
    "run_dilu.py": "67931c646def98f8f30d76b1623885d0cc1f9288",
    "config.yaml": "eac89f72c4f1c0335f4a2f4381ddbdfce259ad75",
    "requirements.txt": "e5d347f8721e4056482891df55d87656f55a806e",
    "LICENSE": "261eeb9e9f8b2b4b0d119366dda99c6fd7d35c64",
}


def verify_upstream(root):
    root = Path(root).resolve()
    for name, expected in UPSTREAM_FILES.items():
        if git_blob_sha((root / name).read_bytes()) != expected:
            raise ValueError(f"Upstream file differs from pinned revision: {name}")
    return root


def load_simulator(root):
    root = verify_upstream(root)
    for package, expected in {"gymnasium": "0.28.1", "highway-env": "1.8.2"}.items():
        if importlib.metadata.version(package) != expected:
            raise ValueError(f"Use isolated DiLu simulator dependencies: {package}=={expected}")
    for name, module in tuple(sys.modules.items()):
        if name == "dilu" or name.startswith("dilu."):
            if not Path(module.__file__).resolve().is_relative_to(root):
                raise ValueError("Another DiLu checkout is already imported; use a fresh process")
    sys.path.insert(0, str(root))
    try:
        scenario = importlib.import_module("dilu.scenario.envScenario").EnvScenario
    finally:
        sys.path.remove(str(root))
    import gymnasium as gym
    import highway_env  # noqa: F401 - register the pinned simulator environments
    return gym, scenario


def official_environment_config():
    return {
        "observation": {"type": "Kinematics", "features": ["presence", "x", "y", "vx", "vy"],
                        "absolute": True, "normalize": False, "vehicles_count": 15, "see_behind": True},
        "action": {"type": "DiscreteMetaAction", "target_speeds": [5 + 27 * i / 8 for i in range(9)]},
        "lanes_count": 4, "other_vehicles_type": "highway_env.vehicle.behavior.IDMVehicle",
        "duration": 20, "vehicles_density": 2.0, "show_trajectories": True, "render_agent": True,
        "scaling": 5, "initial_lane_id": None, "ego_spacing": 4,
    }


class ScriptedSmokeAgent:
    """Exercises real simulator actions, but is not an LLM baseline."""
    llm = None

    def __init__(self, fixed_action=None):
        self.index = 0
        self.fixed_action = fixed_action

    def decide(self, description, available_actions):
        target = self.fixed_action if self.fixed_action is not None else (0, 2, 3, 4, 1)[self.index % 5]
        self.index += 1
        action = target if target in available_actions else 1
        return DiLuExperience(description, "SMOKE ONLY", f"SMOKE ONLY #### {action}", action,
                              tuple(available_actions)), {"controller": "scripted", "action_repair_response": None}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--upstream_root", required=True)
    parser.add_argument("--output_dir", required=True)
    parser.add_argument("--mode", choices=["smoke", "llm"], default="smoke")
    parser.add_argument("--smoke_action", type=int, choices=range(5))
    parser.add_argument("--seeds", type=int, nargs="+", default=[5838])
    parser.add_argument("--split", choices=["train", "evaluation"], default="evaluation")
    parser.add_argument("--max_steps", type=int, default=20)
    parser.add_argument("--max_wall_seconds", type=float, default=600)
    parser.add_argument("--memory_path")
    parser.add_argument("--few_shot_num", type=int, default=3)
    parser.add_argument("--model", default="gpt-4-1106-preview")
    parser.add_argument("--reflection_model", default="gpt-4-1106-preview")
    parser.add_argument("--reflection", action="store_true")
    parser.add_argument("--allow_model_requests", action="store_true")
    parser.add_argument("--api_backend", choices=["project", "openai"], default="project")
    parser.add_argument("--max_model_attempts", type=int, default=40)
    parser.add_argument("--max_reflection_attempts", type=int, default=3)
    parser.add_argument("--max_model_tokens", type=int, default=100000)
    args = parser.parse_args()
    if (not 1 <= args.max_steps <= 20 or args.max_wall_seconds <= 0
            or len(set(args.seeds)) != len(args.seeds) or any(s < 0 for s in args.seeds)
            or args.max_model_attempts <= 0 or args.max_reflection_attempts <= 0 or args.max_model_tokens <= 0):
        parser.error("Use distinct nonnegative seeds, 1..20 steps and positive budgets")
    if args.mode == "smoke" and (args.reflection or args.split == "train"):
        parser.error("Smoke is validation only; it cannot build reflection memory")
    if args.mode == "llm" and not args.allow_model_requests:
        parser.error("LLM rollouts require explicit --allow_model_requests")
    if args.mode == "llm" and args.smoke_action is not None:
        parser.error("--smoke_action is not an LLM controller")
    output = Path(args.output_dir)
    if output.exists():
        raise FileExistsError(output)
    gym, scenario_type = load_simulator(args.upstream_root)
    memory = None
    if args.mode == "llm":
        from ..infrastructure.llm_jiekou import JiekouChatModel
        from ..infrastructure.dilu_embedder import make_memory_embedder
        private_env = load_private_env()
        api_settings = compatible_api_settings(private_env, args.api_backend)
        if args.few_shot_num <= 0:
            parser.error("Controlled memory runs require a positive --few_shot_num")
        memory = DiLuMemory.load(args.memory_path)
        memory.validate_embedding_identity()
        if args.split == "evaluation":
            memory.validate_evaluation_recordings([f"seed:{s}" for s in args.seeds], dataset="highway_env")
        def model(name, context, attempts):
            llm = JiekouChatModel(**api_settings,
                                  primary_model=name, fallback_model=None, timeout_s=30, max_retries=0,
                                  cache_enabled=False)
            llm.configure_budget(context, max_attempts=attempts, max_tokens=args.max_model_tokens)
            return llm
        driver = model(args.model, "reactive", args.max_model_attempts)
        reflector = model(args.reflection_model, "reflection", args.max_reflection_attempts) if args.reflection else driver
        memory.embedder = make_memory_embedder(memory.embedding_spec, client=driver.client, env=private_env)
        agent = DiLuAgent(driver, memory, few_shot_num=args.few_shot_num, reflection_llm=reflector)
    else:
        agent = ScriptedSmokeAgent(args.smoke_action)
    output.mkdir(parents=True)
    environment = {"id": "highway-v0", "config": official_environment_config(),
                   "dependencies": {p: importlib.metadata.version(p) for p in
                                    ("gymnasium", "highway-env", "numpy", "pygame")},
                   "upstream_commit": UPSTREAM_COMMIT, "source_blobs": UPSTREAM_FILES}
    config = {"protocol": "dilu_controlled_v1", "method_version": METHOD_VERSION,
              "source_hashes": _method_source_hashes(), "arguments": vars(args),
              "environment": environment, "official_reproduction": False,
              "evidence_scope": "simulator_integration_smoke" if args.mode == "smoke" else "controlled_adapter",
              "memory_sha256": memory.artifact_sha256 if memory else None,
              "original_seed_overlap": "not_applicable" if memory is None else "unverified" if any(
                  origin.get("granularity") == "bundle" for origin in memory.provenance_records()) else "checked",
              "differences": ["modern SDK transport", "exact L2 instead of Chroma/HNSW", "explicit seeds",
                              "termination handling validated against vehicle state", "video recording disabled"]}
    write_artifact(output / "config.json", config)
    episodes = []
    for seed in args.seeds:
        env = None
        try:
            env = gym.make("highway-v0")
            env.unwrapped.configure(environment["config"])
            env.reset(seed=seed)
            scenario = scenario_type(env.unwrapped, "highway-v0", seed, str(output / f"seed_{seed}.db"))
            if args.mode == "smoke":
                agent = ScriptedSmokeAgent(args.smoke_action)
            with (output / f"seed_{seed}.steps.jsonl").open("x", encoding="utf-8") as log:
                def record(item):
                    log.write(json.dumps(item, allow_nan=False) + "\n")
                    log.flush()
                episode = run_episode(agent, env, scenario, seed=seed, max_steps=args.max_steps,
                                      max_wall_seconds=args.max_wall_seconds, reflection_enabled=args.reflection,
                                      split=args.split, controller=args.mode, on_step=record)
        except Exception as exc:
            episode = {"seed": seed, "status": "failed", "outcome": "unknown", "steps": [],
                       "error": {"type": type(exc).__name__, "message": str(exc)}}
        finally:
            if env is not None:
                env.close()
        episodes.append(episode)
        write_artifact(output / f"seed_{seed}.json", episode)
        print(f"seed={seed} status={episode['status']} outcome={episode['outcome']} steps={len(episode['steps'])}", flush=True)
        if episode["status"] != "completed":
            break
    summary = {"evidence_scope": config["evidence_scope"], "episodes": episodes,
               "requested_seeds": args.seeds, "executed_seeds": [e["seed"] for e in episodes],
               "all_completed": len(episodes) == len(args.seeds) and all(e["status"] == "completed" for e in episodes)}
    if memory:
        summary["driver_usage"] = driver.usage_summary()
        summary["reflection_usage"] = reflector.usage_summary() if args.reflection else {}
        summary["embedding_usage"] = {"requests": getattr(memory.embedder, "requests", None),
                                      "total_tokens": getattr(memory.embedder, "total_tokens", None)}
    write_artifact(output / "summary.json", summary)
    write_artifact(output / "candidate_batch.json", candidate_batch(
        episodes, memory_sha256=memory.artifact_sha256 if memory else None,
        split=args.split, controller=args.mode, environment=environment))
    if not summary["all_completed"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
