from .planning_context import build_planning_context
from .planning_prompts import PLANNING_SYSTEM_PROMPT, PLANNING_USER_TEMPLATE
from .planning_schema import validate_planning_output, default_planning_output
from ..infrastructure.json_disk_cache import JsonDiskCache
from ..infrastructure.llm_jiekou import is_fatal_api_error
from .call_identity import model_call_identity
from .cache_scope import scoped_model_cache
import json


class PlanningService:
    def __init__(
        self,
        chat_model,
        *,
        cache_dir: str | None = None,
        cache_enabled: bool = True,
    ):
        self.chat_model = chat_model
        self.cache = JsonDiskCache(cache_dir, enabled=cache_enabled)
        self.last_cache_hit = False
        self.last_error = None

    def plan(
        self,
        *,
        dataset: str,
        driver_type: str,
        feedback: str,
        planning_interval: int,
        current_frame: int,
        time_horizon_s: float,
        recent_scene_summaries: str,
        recent_safety_summaries: str,
        recent_decision_summaries: str,
        current_safety_snapshot: str,
        event_type: str = "",
        pair_type: str = "",
        vrus_present: bool = False,
        cache_context: dict | None = None,
        effective_snapshot=None,
        feedback_memory=None,
    ) -> dict:
        self.last_error = None
        ctx = build_planning_context(
            dataset=dataset,
            event_type=event_type,
            pair_type=pair_type,
            vrus_present=vrus_present,
        )

        dataset_profile = ctx["dataset_profile"]
        scenario_guidance = ctx["scenario_guidance"]

        user = PLANNING_USER_TEMPLATE.format(
            dataset=dataset,
            scenario_type=ctx["scenario_type"],
            dataset_context=dataset_profile,
            scenario_context=scenario_guidance,
            primary_metrics=dataset_profile.get("primary_risk_metrics", []),
            secondary_metrics=dataset_profile.get("secondary_risk_metrics", []),
            driver_type=driver_type,
            feedback=feedback,
            planning_interval=planning_interval,
            current_frame=current_frame,
            time_horizon_s=time_horizon_s,
            recent_scene_summaries=recent_scene_summaries,
            recent_safety_summaries=recent_safety_summaries,
            recent_decision_summaries=recent_decision_summaries,
            current_safety_snapshot=current_safety_snapshot,
        )
        if effective_snapshot is not None:
            if (cache_context or {}).get('user_id') != effective_snapshot.user_id:
                raise ValueError('Planning snapshot owner mismatch')
            if feedback_memory is not None:
                from .feedback_memory import validate_memory_view
                validate_memory_view(feedback_memory, effective_snapshot)
                user += '\n[Private Feedback Memory; read only, never a new vote]\n' + json.dumps(feedback_memory, sort_keys=True)
            user += '\n[Effective Preference Snapshot]\n' + json.dumps(effective_snapshot.to_dict(), ensure_ascii=False, sort_keys=True)
            cache_context=effective_snapshot.bind_cache_context(cache_context)
        call_identity = model_call_identity(self.chat_model)
        cache_key = JsonDiskCache.stable_hash({
            "cache_version": "planning_output_v5_private_scope",
            "call_identity": call_identity,
            "context": cache_context or {},
            "system": PLANNING_SYSTEM_PROMPT,
            "user": user,
        })
        self.last_cache_hit = False
        cached = self.cache.get(cache_key) if call_identity is not None else None
        if isinstance(cached, dict):
            self.last_cache_hit = True
            try:out = validate_planning_output(cached)
            except ValueError as exc:
                if hasattr(self.chat_model,'record_validation_failure'):self.chat_model.record_validation_failure(exc)
                out=default_planning_output(str(exc))
                out['diagnostics']['response_status']='invalid_response'
                return out
            if hasattr(self.chat_model,'record_cache_use'):self.chat_model.record_cache_use(cache_key,self.cache.last_metadata.get('request_source'))
            out.setdefault("diagnostics", {})
            out["diagnostics"]["planning_cache_hit"] = True
            out["diagnostics"]["planning_cache_key"] = cache_key
            return out

        try:
            with scoped_model_cache(self.chat_model,cache_context):
                raw = self.chat_model.complete_json(PLANNING_SYSTEM_PROMPT, user)
            out = validate_planning_output(raw)
            out.setdefault("diagnostics", {})
            out["diagnostics"]["planning_cache_hit"] = False
            out["diagnostics"]["planning_cache_key"] = cache_key
            if call_identity is not None:
                self.cache.set(
                    cache_key,
                    out,
                    metadata={
                        "cache_version": "planning_output_v5_private_scope",
                        "dataset": dataset,
                        "driver_type": driver_type,
                        "request_source":getattr(self.chat_model,"_cache_source",None),
                        "current_frame": current_frame,
                        "event_type": event_type,
                        "pair_type": pair_type,
                        "vrus_present": bool(vrus_present),
                    },
                )
            return out
        except Exception as e:
            self.last_error = e
            if hasattr(self.chat_model,'record_validation_failure'):self.chat_model.record_validation_failure(e)
            if is_fatal_api_error(e):
                print(f"[ERROR] PlanningService fatal API error: {e}")
                raise
            print(f"[WARN] PlanningService failed: {e}")
            out=default_planning_output(str(e))
            out['diagnostics']['response_status']='invalid_response'
            return out

    def cache_stats(self) -> dict:
        return self.cache.stats()
