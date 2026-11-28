"""Baseline protocols and deterministic controllers for episode replay."""

from __future__ import annotations

import hashlib
import json
import math
from dataclasses import dataclass, field, replace
from pathlib import Path
from decimal import Decimal, InvalidOperation
from typing import Any

from ..interface.llm_call_policy import fallback_decision_from_physics
from .online_inputs import RISK_INPUT_PROTOCOL, current_risk_scene


LLM_BASELINE_VARIANT = "responsivegpt_full"
BASELINE_PROTOCOL_VERSION = "strong_baselines_v3"
DILU_BASELINE_VARIANTS = frozenset({
    "dilu_style_memory",
    "dilu_style_nomic_embed_text",
    "dilu_style_ada002_hypothesis",
    "dilu_style_zero_shot",
})
BASELINE_VARIANTS = {
    LLM_BASELINE_VARIANT,
    "rule_only",
    "trigger_only",
    "simple_risk_model",
    *DILU_BASELINE_VARIANTS,
    "rule_case_memory",
}


def normalize_baseline_variant(value: str | None) -> str:
    normalized = str(value or LLM_BASELINE_VARIANT).strip().lower()
    if normalized not in BASELINE_VARIANTS:
        supported = ", ".join(sorted(BASELINE_VARIANTS))
        raise ValueError(
            f"Unknown baseline variant {value!r}; supported variants: {supported}"
        )
    return normalized


def is_llm_method(value: str | None) -> bool:
    return normalize_baseline_variant(value) in {LLM_BASELINE_VARIANT, *DILU_BASELINE_VARIANTS}


def is_dilu_method(value: str | None) -> bool:
    return normalize_baseline_variant(value) in DILU_BASELINE_VARIANTS


def baseline_protocol(value: str | None) -> dict[str, Any]:
    """Return mandatory component isolation settings for each comparator."""
    variant = normalize_baseline_variant(value)
    if variant == LLM_BASELINE_VARIANT:
        return {}
    memory_llm = is_llm_method(variant)
    protocol = {
        "llm_policy": "stride" if memory_llm else "none",
        "use_planning_thread": 0,
        "planning_mode": "off",
        "use_retriever": 0,
        "rag_mode": "none",
        "require_grounded_decision": 0,
        "use_profile_learner": 0,
        "use_budget_governor": 0,
        "use_case_memory": int(variant == "rule_case_memory"),
        "case_memory_include_in_prompt": 0,
        "planning_peek": 0,
        "use_trigger": int(variant == "trigger_only"),
        "feedback_once_per_episode": 0,
    }
    if variant == "dilu_style_zero_shot":
        protocol.update(dilu_few_shot_num=0, dilu_memory_path="")
    return protocol


def _float(value: Any, default: float = 0.0) -> float:
    try:
        if value is None:
            return default
        return float(value)
    except (TypeError, ValueError):
        return default


def canonical_recording_id(value) -> str:
    if value is None or isinstance(value, bool) or not str(value).strip():
        raise ValueError("Recording ID is missing or invalid")
    text = str(value).strip()
    try:
        number = Decimal(text)
    except InvalidOperation:
        return text
    if not number.is_finite():
        raise ValueError("Recording ID must be finite")
    return str(int(number)) if number == number.to_integral_value() else str(number.normalize())


def recording_id_from_metadata(metadata: dict):
    for key in ("recordingId", "recording_prefix", "prefix"):
        value = metadata.get(key)
        if value is not None and str(value).strip():
            return canonical_recording_id(value)
    return None


def canonical_recording_ids(values) -> list[str]:
    """Return a stable, non-empty recording-ID set for split provenance."""
    return sorted({canonical_recording_id(value) for value in values})


def artifact_sha256(path: str | Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def validate_supervision_provenance(proof, *, dataset):
    if (not isinstance(proof, dict) or proof.get("schema_version") != "baseline_supervision_v1"
            or proof.get("dataset") != dataset or proof.get("input_protocol") != RISK_INPUT_PROTOCOL):
        raise ValueError("Formal supervised model requires verified independent annotation provenance")
    for field in ("feature_csv_sha256", "feature_manifest_sha256", "annotation_manifest_sha256",
                  "frame_labels_sha256", "bundle_sha256"):
        value = proof.get(field)
        if not isinstance(value, str) or len(value) != 64 or any(c not in "0123456789abcdef" for c in value):
            raise ValueError(f"Missing formal supervision hash: {field}")
    origin = proof.get("annotation_provenance") or {}
    reviewers, hashes = origin.get("annotators"), origin.get("review_sha256")
    adjudicator = origin.get("adjudicator")
    if (origin.get("source") != "independent_human_adjudication"
            or origin.get("blinded_to_predictions") is not True
            or not isinstance(reviewers, list) or len(reviewers) != 2
            or any(not isinstance(v, str) or not v.strip() for v in reviewers)
            or len({v.strip().casefold() for v in reviewers}) != 2
            or not isinstance(adjudicator, str) or not adjudicator.strip()
            or adjudicator.strip().casefold() in {v.strip().casefold() for v in reviewers}
            or not isinstance(hashes, list) or len(hashes) != 2):
        raise ValueError("Formal supervision requires two blinded reviewers and distinct adjudication")
    for value in [*hashes, origin.get("adjudication_sha256")]:
        if not isinstance(value, str) or len(value) != 64 or any(c not in "0123456789abcdef" for c in value):
            raise ValueError("Formal supervision review/adjudication hashes are missing")
    return proof


def model_artifact_sha256(path: str | Path) -> str:
    """Hash the entire routed artifact, including immutable fold files."""
    path = Path(path)
    payload = json.loads(path.read_text(encoding="utf-8"))
    if payload.get("schema_version") != "grouped_risk_model_v1":
        return artifact_sha256(path)
    parts = {"index": artifact_sha256(path), "folds": {
        key: artifact_sha256(path.parent / item["path"])
        for key, item in payload["models"].items()
    }}
    return hashlib.sha256(json.dumps(parts, sort_keys=True).encode()).hexdigest()


def finite_number(value, *, default=0.0) -> float:
    number = default if value is None or value == "" else float(value)
    if not math.isfinite(number):
        raise ValueError(f"Non-finite baseline feature or parameter: {value!r}")
    return number


def recording_ids_sha256(values) -> str:
    """Hash canonical recording IDs without depending on CSV row order."""
    payload = json.dumps(
        canonical_recording_ids(values),
        ensure_ascii=False,
        separators=(",", ":"),
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _risk_level(score: float) -> str:
    if score >= 0.65:
        return "high"
    if score >= 0.35:
        return "medium"
    return "low"


def _base_decision(frame_safety, *, source: str, reason: str) -> dict[str, Any]:
    decision = dict(fallback_decision_from_physics(frame_safety))
    score = _float(getattr(frame_safety, "physical_risk_index", None))
    decision.update({
        "is_potential_violation": bool(decision.get("is_potential_violation")),
        "risk_level": _risk_level(score),
        "recommended_action": (
            "减速并扩大安全间距，持续监测冲突对象"
            if decision.get("is_potential_violation")
            else "保持当前策略并持续监测"
        ),
        "warning": (
            "当前物理风险指标超过安全阈值"
            if decision.get("is_potential_violation") else ""
        ),
        "reason": reason,
        "confidence": 1.0,
        "source": source,
        "used_evidence_ids": [],
        "evidence_support_level": "none",
    })
    return decision


@dataclass(frozen=True)
class BaselineOutcome:
    decision: dict[str, Any]
    source: str
    triggers: list[Any] = field(default_factory=list)
    guardrails: dict[str, Any] = field(default_factory=dict)
    metadata: dict[str, Any] = field(default_factory=dict)


class SimpleRiskModel:
    """Portable logistic-risk inference with an explicitly saved model file."""

    REQUIRED_FEATURES = (
        "physical_risk_index",
        "unsafe_ttc",
        "unsafe_drac",
        "unsafe_dcpa",
        "unsafe_future_distance",
        "ego_speed_mps",
        "rel_speed_mps",
        "headway_m",
        "vrus_present",
        "lane_change",
        "dist_to_intersection_m",
    )

    def __init__(self, payload: dict[str, Any], path: str):
        if str(payload.get("schema_version")) != "simple_risk_model_v3":
            raise ValueError(
                "Regenerate isolated features and retrain with schema_version=simple_risk_model_v3"
            )
        features = tuple(payload.get("features") or ())
        if features != self.REQUIRED_FEATURES:
            raise ValueError(
                "simple_risk_model features must exactly match the documented "
                "current-observation feature schema"
            )
        weights = payload.get("weights") or []
        means = payload.get("means") or []
        scales = payload.get("scales") or []
        if not all(len(values) == len(features) for values in (weights, means, scales)):
            raise ValueError("simple_risk_model weights/means/scales length mismatch")
        self.path = str(path)
        self.features = features
        if any(value is None for values in (weights, means, scales) for value in values):
            raise ValueError("Model parameters must be numeric, not null")
        self.weights = [finite_number(value) for value in weights]
        self.means = [finite_number(value) for value in means]
        self.scales = [finite_number(value) for value in scales]
        self.intercept = finite_number(payload.get("intercept", 0.0))
        self.threshold = finite_number(payload.get("threshold", 0.5))
        if any(value <= 0 for value in self.scales) or not 0 <= self.threshold <= 1:
            raise ValueError("Model scales must be positive and threshold in [0, 1]")
        self.training_metadata = dict(payload.get("training_metadata") or {})
        if self.training_metadata.get("input_protocol") != RISK_INPUT_PROTOCOL:
            raise ValueError("Model input protocol is missing or incompatible; regenerate features and retrain")
        self.dataset = str(self.training_metadata.get("dataset", "")).lower()
        if self.dataset not in {"highd", "ind", "round"}:
            raise ValueError("Model must declare training_metadata.dataset")
        if not self.training_metadata.get("split_id"):
            raise ValueError(
                "simple_risk_model training_metadata.split_id is required to "
                "document a recording-disjoint training split"
            )
        recording_ids = self.training_metadata.get("training_recording_ids")
        if not isinstance(recording_ids, list):
            raise ValueError(
                "simple_risk_model training_metadata.training_recording_ids "
                "must list every training recording"
            )
        self.training_recording_ids = frozenset(
            canonical_recording_ids(recording_ids)
        )
        if not self.training_recording_ids:
            raise ValueError(
                "simple_risk_model must disclose at least one training recording"
            )
        expected_recording_hash = recording_ids_sha256(
            self.training_recording_ids
        )
        if (
            self.training_metadata.get("training_recording_ids_sha256")
            != expected_recording_hash
        ):
            raise ValueError(
                "simple_risk_model training recording IDs do not match their "
                "declared SHA-256"
            )
        self.validation_recording_ids = frozenset(canonical_recording_ids(
            self.training_metadata.get("validation_recording_ids", [])
        ))
        threshold_selection = self.training_metadata.get("threshold_selection")
        if threshold_selection == "held_out_validation_f1":
            if not self.validation_recording_ids or self.training_metadata.get("validation_recording_ids_sha256") != recording_ids_sha256(self.validation_recording_ids):
                raise ValueError("Tuned threshold requires a hashed validation recording manifest")
        elif threshold_selection != "fixed_0.5_no_tuning" or self.threshold != 0.5:
            raise ValueError("Threshold must be fixed at 0.5 or selected on disclosed validation recordings")
        if self.training_recording_ids & self.validation_recording_ids:
            raise ValueError("Training/validation recording overlap detected")
        self.artifact_sha256 = artifact_sha256(path) if Path(path).is_file() else ""

    @classmethod
    def load(cls, path: str) -> "SimpleRiskModel":
        model_path = Path(path)
        if not model_path.is_file():
            raise FileNotFoundError(
                "simple_risk_model requires a pre-trained --baseline_model_path; "
                f"not found: {model_path}"
            )
        with model_path.open("r", encoding="utf-8") as stream:
            payload = json.load(stream)
        if not isinstance(payload, dict):
            raise ValueError("simple_risk_model JSON must be an object")
        if payload.get("schema_version") == "grouped_risk_model_v1":
            return GroupedRiskModel(payload, str(model_path))
        return cls(payload, str(model_path))

    @staticmethod
    def extract_features(scene, frame_safety) -> dict[str, float]:
        scene = current_risk_scene(scene)
        raw = {
            "physical_risk_index": finite_number(
                getattr(frame_safety, "physical_risk_index", None)
            ),
            "unsafe_ttc": float(bool(getattr(frame_safety, "unsafe_ttc", False))),
            "unsafe_drac": float(bool(getattr(frame_safety, "unsafe_drac", False))),
            "unsafe_dcpa": float(bool(getattr(frame_safety, "unsafe_dcpa", False))),
            "unsafe_future_distance": float(
                bool(getattr(frame_safety, "unsafe_future_distance", False))
            ),
            "ego_speed_mps": finite_number(getattr(scene, "ego_speed_mps", None)),
            "rel_speed_mps": finite_number(getattr(scene, "rel_speed_mps", None)),
            "headway_m": finite_number(getattr(scene, "headway_m", None)),
            "vrus_present": float(bool(getattr(scene, "vrus_present", False))),
            "lane_change": float(bool(getattr(scene, "lane_change", False))),
            "dist_to_intersection_m": finite_number(
                getattr(scene, "dist_to_intersection_m", None)
            ),
        }
        return raw

    def predict_probability(self, scene, frame_safety) -> float:
        raw = self.extract_features(scene, frame_safety)
        score = self.intercept
        for name, weight, mean, scale in zip(
            self.features, self.weights, self.means, self.scales
        ):
            score += weight * ((raw[name] - mean) / scale)
        finite_number(score)
        score = max(-50.0, min(50.0, score))
        return 1.0 / (1.0 + math.exp(-score))

    def validate_evaluation_recordings(self, values, *, dataset: str) -> dict[str, Any]:
        """Reject a learned baseline when it sees a training recording again."""
        raw_values = list(values)
        if dataset.lower() != self.dataset:
            raise ValueError("Model and evaluation dataset do not match")
        if any(
            value is None or not str(value).strip()
            for value in raw_values
        ):
            raise ValueError(
                "simple_risk_model evaluation rows must all identify a "
                "recording so the split can be audited"
            )
        evaluation_recording_ids = canonical_recording_ids(raw_values)
        if not evaluation_recording_ids:
            raise ValueError(
                "simple_risk_model evaluation rows must include at least one "
                "recording"
            )
        overlap = sorted(
            (self.training_recording_ids | self.validation_recording_ids).intersection(evaluation_recording_ids)
        )
        if overlap:
            preview = ", ".join(overlap[:10])
            suffix = "..." if len(overlap) > 10 else ""
            raise ValueError(
                "simple_risk_model train/evaluation recording overlap detected: "
                f"{preview}{suffix}"
            )
        return {
            "dataset": self.dataset,
            "artifact_sha256": self.artifact_sha256,
            "split_id": self.training_metadata["split_id"],
            "training_recording_count": len(self.training_recording_ids),
            "training_recording_ids_sha256": self.training_metadata[
                "training_recording_ids_sha256"
            ],
            "evaluation_recording_count": len(evaluation_recording_ids),
            "evaluation_recording_ids_sha256": recording_ids_sha256(
                evaluation_recording_ids
            ),
            "overlap_count": 0,
        }

    def validate_formal_supervision(self):
        if self.training_metadata.get("label_sources") != ["frame_annotations"]:
            raise ValueError("Formal supervised baseline requires independently annotated frame labels")
        return validate_supervision_provenance(self.training_metadata.get("supervision_provenance"), dataset=self.dataset)


class GroupedRiskModel:
    """Recording-routed out-of-fold models, never a model fitted on this recording."""

    def __init__(self, payload, path):
        self.path = path
        self.dataset = str(payload["dataset"]).lower()
        self.routes = {}
        for key, fold in payload["recording_folds"].items():
            recording = canonical_recording_id(key)
            if recording in self.routes:
                raise ValueError("Duplicate canonical recording in fold routes")
            self.routes[recording] = str(fold)
        self.models = {}
        for fold, item in payload["models"].items():
            model_path = Path(path).parent / item["path"]
            if artifact_sha256(model_path) != item["sha256"]:
                raise ValueError("Fold model SHA-256 mismatch")
            model = SimpleRiskModel.load(str(model_path))
            if not isinstance(model, SimpleRiskModel) or model.dataset != self.dataset:
                raise ValueError("Invalid fold model dataset/schema")
            self.models[str(fold)] = model
        self.training_metadata = {"split_id": payload["split_id"], "dataset": self.dataset, "protocol": "recording_grouped_oof"}
        self.training_metadata["input_protocol"] = RISK_INPUT_PROTOCOL
        self.training_metadata["label_sources"] = sorted({
            source for model in self.models.values()
            for source in model.training_metadata.get("label_sources", [])
        })
        self.training_recording_ids = frozenset().union(*(m.training_recording_ids for m in self.models.values()))
        self.artifact_sha256 = model_artifact_sha256(path)
        self.active_model = None
        self.validate_evaluation_recordings(self.routes, dataset=self.dataset)

    def validate_evaluation_recordings(self, values, *, dataset):
        recordings = canonical_recording_ids(values)
        if not recordings:
            raise ValueError("No evaluation recordings")
        for recording in recordings:
            fold = self.routes.get(recording)
            if fold not in self.models:
                raise ValueError(f"No held-out fold for recording {recording}")
            self.models[fold].validate_evaluation_recordings([recording], dataset=dataset)
        return {"dataset": dataset, "protocol": "recording_grouped_oof", "overlap_count": 0,
                "evaluation_recording_count": len(recordings), "artifact_sha256": self.artifact_sha256}

    def select_recording(self, recording):
        recording = canonical_recording_id(recording)
        self.validate_evaluation_recordings([recording], dataset=self.dataset)
        self.active_model = self.models[self.routes[recording]]

    def validate_formal_supervision(self):
        proofs = [model.validate_formal_supervision() for model in self.models.values()]
        if not proofs or any(proof != proofs[0] for proof in proofs[1:]):
            raise ValueError("Grouped folds must share one verified supervision source")
        return proofs[0]

    @property
    def threshold(self):
        if self.active_model is None:
            raise ValueError("Select a held-out recording before inference")
        return self.active_model.threshold

    def predict_probability(self, scene, frame_safety):
        if self.active_model is None:
            raise ValueError("Select a held-out recording before inference")
        return self.active_model.predict_probability(scene, frame_safety)


class BaselineController:
    """A stateless per-frame baseline decision layer.

    Case memory state lives in ``CausalCaseMemory`` owned by the runner, so its
    strict prior-episode leakage guard remains the single source of truth.
    """

    def __init__(
        self,
        variant: str,
        *,
        trigger_manager=None,
        model_path: str = "",
    ):
        self.variant = normalize_baseline_variant(variant)
        if is_llm_method(self.variant):
            raise ValueError("BaselineController is only for non-LLM variants")
        self.trigger_manager = trigger_manager
        self.model = (
            SimpleRiskModel.load(model_path)
            if self.variant == "simple_risk_model" else None
        )

    def decide(
        self,
        *,
        scene,
        frame_safety,
        profile: dict[str, Any],
        recent_decisions: list[dict[str, Any]],
        case_memory_result: dict[str, Any] | None = None,
    ) -> BaselineOutcome:
        scene = current_risk_scene(scene)
        if self.variant == "rule_only":
            return BaselineOutcome(
                decision=_base_decision(
                    frame_safety,
                    source="rule_only",
                    reason="deterministic physical safety thresholds",
                ),
                source="rule_only",
            )

        if self.variant == "trigger_only":
            decision = _base_decision(
                frame_safety,
                source="trigger_only",
                reason="physical thresholds followed by trigger rules",
            )
            decision["_observed_risk"] = {
                "risk_level": decision["risk_level"],
                "is_potential_violation": decision["is_potential_violation"],
            }
            observed_history = [
                item["_observed_risk"] for item in recent_decisions
                if isinstance(item.get("_observed_risk"), dict)
            ]
            triggers, guardrails, _ = self.trigger_manager.evaluate(
                scene=scene,
                profile=profile,
                decision=decision,
                human_feedback="",
                recent_decisions=observed_history,
            )
            triggers = [
                replace(trigger, source="physical_rule", reason="Physical risk alert; not a verified legal violation")
                if trigger.source == "llm" else trigger
                for trigger in triggers
            ]
            if triggers:
                decision["is_potential_violation"] = True
                decision["risk_level"] = "high"
                decision["recommended_action"] = "执行触发器安全约束并减速让行"
                decision["warning"] = "触发器规则检测到潜在安全或合规风险"
            return BaselineOutcome(
                decision=decision,
                source="trigger_only",
                triggers=list(triggers),
                guardrails=(
                    dict(guardrails.__dict__)
                    if hasattr(guardrails, "__dict__") else dict(guardrails or {})
                ),
            )

        if self.variant == "simple_risk_model":
            probability = self.model.predict_probability(scene, frame_safety)
            predicted = probability >= self.model.threshold
            decision = _base_decision(
                frame_safety,
                source="simple_risk_model",
                reason=(
                    "recording-disjoint supervised logistic risk model; "
                    f"probability={probability:.4f}"
                ),
            )
            decision.update({
                "is_potential_violation": predicted,
                "risk_level": _risk_level(probability),
                "recommended_action": (
                    "减速并扩大安全间距，持续监测冲突对象"
                    if predicted else "保持当前策略并持续监测"
                ),
                "warning": "监督风险模型超过决策阈值" if predicted else "",
                "confidence": probability if predicted else 1.0 - probability,
            })
            return BaselineOutcome(
                decision=decision,
                source="simple_risk_model",
                metadata={
                    "risk_probability": probability,
                    "model_path": self.model.path,
                    "training_split_id": self.model.training_metadata["split_id"],
                },
            )

        # This comparator uses only summaries of completed prior episodes.
        decision = _base_decision(
            frame_safety,
            source="rule_case_memory",
            reason="causal prior-case retrieval plus deterministic safety rule",
        )
        case_memory_result = case_memory_result or {}
        base_signature = tuple(decision.get(key) for key in ("is_potential_violation", "risk_level", "recommended_action"))
        matches = list(case_memory_result.get("matches") or [])
        similarity = _float(case_memory_result.get("best_similarity"))
        accepted = False
        if matches:
            match = matches[0]
            remembered_risk = _float(match.get("max_physical_risk_index"))
            risk_action = str(match.get("risk_action") or "")
            # Never transfer a padded-window majority action to a risk frame.
            if remembered_risk >= 0.65 and risk_action and _float(getattr(frame_safety, "physical_risk_index", None)) >= 0.35:
                accepted = True
                decision.update({
                    "is_potential_violation": True,
                    "risk_level": "high",
                    "recommended_action": (
                        "减速并扩大安全间距，持续监测冲突对象"
                    ),
                    "warning": "相似历史高风险案例要求保守响应",
                    "reason": (
                        "causal prior-case retrieval; "
                        f"similarity={similarity:.4f}, source_event="
                        f"{match.get('source_event_index')}"
                    ),
                })
        return BaselineOutcome(
            decision=decision,
            source="rule_case_memory",
            metadata={
                "case_memory_hit": bool(matches),
                "case_memory_accepted": accepted,
                "case_memory_decision_changed": base_signature != tuple(decision.get(key) for key in ("is_potential_violation", "risk_level", "recommended_action")),
                "case_memory_similarity": similarity,
                "leakage_guard": case_memory_result.get("leakage_guard"),
            },
        )

    def validate_evaluation_recordings(self, values, *, dataset: str) -> dict[str, Any]:
        if self.model is None:
            return {}
        return self.model.validate_evaluation_recordings(values, dataset=dataset)

    def select_recording(self, recording):
        if isinstance(self.model, GroupedRiskModel):
            self.model.select_recording(recording)
