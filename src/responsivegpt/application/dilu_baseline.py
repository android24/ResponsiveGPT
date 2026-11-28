"""Offline observation/output adapters around the DiLu decision contract."""

from dataclasses import asdict
import math

from .dilu_protocol import ACTIONS, DiLuAgent, DILU_PROTOCOL_VERSION, UPSTREAM_COMMIT
from .action_contract import observation_snapshot, attach_action_contract
from .baselines import is_dilu_method
from .dilu_memory import DiLuMemory
from ..infrastructure.dilu_embedder import ADA002_PREPROCESSING
from ..domain.models import StepResult
from ..infrastructure.null_modules import NullRetriever, NullTriggerManager


def load_baseline_memory(variant, path, few_shot_num):
    """Bind named conditions to their actual retrieval behavior before any API call."""
    if not is_dilu_method(variant) or type(few_shot_num) is not int or few_shot_num < 0:
        raise ValueError("Invalid DiLu variant or few-shot count")
    if variant == "dilu_style_zero_shot":
        if few_shot_num != 0 or path:
            raise ValueError("Zero-shot DiLu requires zero shots and no memory path")
        return None
    if few_shot_num == 0:
        if variant != "dilu_style_memory":
            raise ValueError("Named embedding conditions require nonempty few-shot retrieval")
        return None  # Retained generic CLI zero-shot diagnostic.
    memory = DiLuMemory.load(path)
    memory.validate_embedding_identity()
    if len(memory.entries) < few_shot_num:
        raise ValueError("DiLu seed memory has fewer entries than requested shots")
    spec = memory.embedding_spec
    if variant == "dilu_style_nomic_embed_text" and (
        spec.get("provider") != "ollama"
        or spec.get("model") not in {"nomic-embed-text", "nomic-embed-text:latest"}
        or not spec.get("model_digest")
    ):
        raise ValueError("Nomic condition requires Ollama nomic-embed-text with a frozen model digest")
    if variant == "dilu_style_ada002_hypothesis" and (
        spec.get("provider") != "openai" or spec.get("model") != "text-embedding-ada-002"
        or spec.get("dimension") != 1536
        or spec.get("identity_status") != "hypothesis_substitution"
        or not spec.get("identity_reason")
        or spec.get("preprocessing") != ADA002_PREPROCESSING
    ):
        raise ValueError("Ada002 condition requires a disclosed 1536-dimensional hypothesis with pinned preprocessing")
    return memory


def describe_observation(scene):
    observation = scene.traffic_observation
    if not isinstance(observation, dict):
        raise ValueError("DiLu requires multi-actor current-frame traffic_observation")
    ego = observation["ego"]
    for actor in [ego, *observation["vehicles"]]:
        if any(type(actor.get(key)) not in (int, float) or not math.isfinite(actor[key])
               for key in ("x", "y", "vx", "vy")):
            raise ValueError("Incomplete current-frame actor kinematics")
    vehicles = sorted(observation["vehicles"], key=lambda a: (
        (a["x"] - ego["x"]) ** 2 + (a["y"] - ego["y"]) ** 2,
        a["id"],
    ))[:9]

    def describe(actor):
        speed = math.hypot(actor["vx"], actor["vy"])
        return (
            f"id={actor['id']}, class={actor.get('class', 'unknown')}, "
            f"position=({actor['x']:.2f}, {actor['y']:.2f}) m, "
            f"velocity=({actor['vx']:.2f}, {actor['vy']:.2f}) m/s, speed={speed:.2f} m/s, "
            f"acceleration=({actor.get('ax')}, {actor.get('ay')}) m/s^2, "
            f"lane_id={actor.get('lane_id', 'unknown')}"
        )
    description = f"Road dataset: {scene.scene_type}. Ego: {describe(ego)}.\n"
    description += "Coordinates are dataset coordinates; lane adjacency is not inferred.\n"
    description += "Nearby recorded actors:\n" + "\n".join(describe(a) for a in vehicles)
    if not vehicles:
        description += "No other actor is present in the observed clip frame."
    return description, tuple(observation["available_actions"])


class DiLuBaselineService:
    def __init__(self, *, llm, repo, memory=None, few_shot_num=3,
                 reflection_enabled=True, decision_interval_frames=25, frame_rate_hz=25.0,
                 variant="dilu_style_memory"):
        if (type(decision_interval_frames) is not int or decision_interval_frames < 1
                or not math.isfinite(frame_rate_hz) or frame_rate_hz <= 0):
            raise ValueError("DiLu cadence must be positive")
        self.llm = llm
        self.variant = variant
        self.repo = repo
        self.retriever = NullRetriever()
        self.trigger_manager = NullTriggerManager()
        self.reflection_enabled = reflection_enabled
        self.agent = DiLuAgent(llm, memory, few_shot_num=few_shot_num)
        self.memory = memory
        self.decision_interval_frames = decision_interval_frames
        self.frame_rate_hz = frame_rate_hz

    def protocol_metadata(self):
        return {
            "version": DILU_PROTOCOL_VERSION, "upstream_commit": UPSTREAM_COMMIT,
            "execution": "offline_action_replay", "official_reproduction": False,
            "baseline_variant": self.variant,
            "few_shot_num": self.agent.few_shot_num,
            "memory_sha256": self.memory.artifact_sha256 if self.memory else "",
            "embedding": self.memory.embedding_spec if self.memory else None,
            "memory_read_policy": "frozen_seed", "memory_write_policy": "separate_approved_store",
            "reflection_status": "unavailable_no_closed_loop_outcome" if self.reflection_enabled else "disabled",
            "risk_classification_available": False,
            "decision_model": getattr(self.llm, "primary_model", None),
            "decision_temperature": 0.0 if not str(getattr(self.llm, "primary_model", "")).startswith("gpt-5") else "provider_default",
            "decision_token_limit": 2000,
            "repeat_seed": getattr(self.llm, "seed", 0),
            "decision_interval_frames": self.decision_interval_frames,
            "frame_rate_hz": self.frame_rate_hz,
            "decision_interval_s": self.decision_interval_frames / self.frame_rate_hz,
            "prompt_compatibility": "pinned_upstream_templates_with_offline_observation",
            "action_space": "longitudinal_only_without_verified_lane_topology",
        }

    def embedding_usage(self):
        embedder = self.memory.embedder if self.memory else None
        return {
            "requests": getattr(embedder, "requests", 0),
            "total_tokens": getattr(embedder, "total_tokens", 0),
            "provider_token_usage_available": self.memory is None or self.memory.embedding_spec["provider"] == "openai",
        }

    def restore_embedding_usage(self, state):
        embedder = self.memory.embedder if self.memory else None
        if embedder is not None and hasattr(embedder, "requests"):
            embedder.requests = int(state.get("requests", 0))
            tokens = state.get("total_tokens")
            embedder.total_tokens = int(tokens) if tokens is not None else None

    def step(self, *, scene, **kwargs):
        snapshot = observation_snapshot(scene)
        description, actions = describe_observation(scene)
        embedder = self.memory.embedder if self.memory else None
        requests_before = getattr(embedder, "requests", 0)
        tokens_before = getattr(embedder, "total_tokens", 0)
        experience, trace = self.agent.decide(description, actions)
        trace["embedding_requests"] = getattr(embedder, "requests", 0) - requests_before
        tokens_after = getattr(embedder, "total_tokens", 0)
        trace["embedding_total_tokens"] = (tokens_after - tokens_before
                                           if tokens_before is not None and tokens_after is not None else None)
        # An action is not a risk/legality label. Unsupported metrics stay missing.
        decision = {
            "action_id": experience.action, "recommended_action": ACTIONS[experience.action],
            "is_potential_violation": None, "risk_level": "unknown", "warning": "",
            "reason": "DiLu discrete action; see _dilu trace for the original response",
            "confidence": None, "used_evidence_ids": [], "evidence_support_level": "none",
            "_used_memory_ids": [], "_risk_classification_available": False,
            "_dilu": {**asdict(experience), **trace},
        }
        attach_action_contract(decision, snapshot)
        return StepResult(profile=self.repo.load(), rules=[], decision=decision)
