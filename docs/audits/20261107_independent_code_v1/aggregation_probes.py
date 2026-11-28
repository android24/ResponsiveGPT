"""Historical shard utility counterexamples; these do not add execution tasks."""
from run_checks import HERE, write
from responsivegpt.experiments.aggregate_shards import _group_key, _rollup_group

if (HERE / "aggregation-probes.json").exists():
    raise RuntimeError("Use a new version for new evidence")

base = dict(dataset="highd", profile_name="balanced", rag_variant="none", rag_mode="none",
            planning_variant="off", llm_policy_variant="always", frame_selection="all",
            total_events=1, total_frames=100, llm_attempts=100, num_shards=2)
a = dict(base, baseline_variant="responsivegpt_full", use_profile_learner=1, shard_id=0,
         reactive_latency_ms_p95=1)
b = dict(base, baseline_variant="risk_rule", use_profile_learner=0, shard_id=1,
         reactive_latency_ms_p95=100)
assert _group_key(a) == _group_key(b)
rollup = _rollup_group([a, b])
assert rollup["total_events"] == 2
assert rollup["reactive_latency_ms_p95"] == 50.5
write("aggregation-probes.json", {
    "method_mixing": {"rows": [a, b], "same_group": True, "rollup": rollup},
    "percentile_averaging": {"synthetic_raw_samples": {"A": [1] * 100, "B": [100] * 100},
        "reported_merged_p95": rollup["reactive_latency_ms_p95"], "actual_pooled_p95": 100,
        "quantile_definitions": "both nearest rank and linear interpolation give 100 for this fixture"}
})
print("2 aggregation counterexamples confirmed")
