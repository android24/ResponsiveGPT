import unittest
import copy
import json
import os
from pathlib import Path
import shutil
import tempfile
from tests.remediation_shard_fixture import shard_row

from responsivegpt.experiments.aggregate_shards import _group_key, _rollup_group


def legacy_row(method="responsivegpt_full", shard=0, p95=1):
    return dict(
        dataset="highd",
        profile_name="balanced",
        rag_variant="none",
        rag_mode="none",
        planning_variant="off",
        llm_policy_variant="always",
        frame_selection="all",
        total_events=1,
        total_frames=100,
        llm_attempts=100,
        num_shards=2,
        baseline_variant=method,
        use_profile_learner=int(method == "responsivegpt_full"),
        shard_id=shard,
        reactive_latency_ms_p95=p95,
    )


class ShardAggregationTests(unittest.TestCase):
    def test_unequal_shards_and_extremes_match_independent_sorted_reference(self):
        import math
        from responsivegpt.evaluation.request_latency import nearest_rank

        for values in ([], [0], [0, 1e12], [1] * 199 + [10000], [7, 3, 9, 1, 5]):
            for q in (0.01, 0.5, 0.95, 1.0):
                expected = (
                    sorted(values)[math.ceil(q * len(values)) - 1] if values else None
                )
                self.assertEqual(expected, nearest_rank(values, q))
        with tempfile.TemporaryDirectory() as tmp:
            a = shard_row(tmp, 0, latencies=[1] * 199)
            b = shard_row(tmp, 1, latencies=[10000])
            self.assertEqual(1, _rollup_group([a, b])["reactive_latency_ms_p95"])

    def test_legal_shards_pool_raw_percentiles_and_preserve_all_inputs(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            a = shard_row(root, 0, latencies=[1] * 100)
            b = shard_row(root, 1, latencies=[100] * 100)
            result = _rollup_group([a, b])
            self.assertEqual("complete", result["aggregation_status"])
            self.assertEqual(1.0, result["sample_coverage"])
            self.assertEqual(100, result["reactive_latency_ms_p95"])
            self.assertFalse(result["evaluation_valid"])
            self.assertEqual(
                200,
                json.loads(result["request_latency_json"])["reactive"]["valid_count"],
            )
            self.assertIsNone(result["avg_underreaction_rate"])
            if os.environ.get("RESPONSIVEGPT_TEST_EVIDENCE"):
                (root / "rollup.json").write_text(json.dumps(result, indent=2))
                (root / "rows.json").write_text(json.dumps([a, b], indent=2))
                shutil.copytree(
                    root,
                    Path(os.environ["RESPONSIVEGPT_TEST_EVIDENCE"]) / "shard_pooling",
                )

    def test_incompatible_mode_seed_learner_protocol_cannot_merge(self):
        for changes in (
            {"baseline_variant": "risk_rule"},
            {"mode": "batch"},
            {"repeat_seed": 1},
            {"episode_order_seed": 2},
            {"use_profile_learner": 1},
            {"planning_protocol": "other"},
            {"model_role": "different"},
        ):
            with self.subTest(changes=changes), tempfile.TemporaryDirectory() as tmp:
                a = shard_row(tmp, 0)
                b = shard_row(tmp, 1, changes=changes)
                self.assertNotEqual(_group_key(a), _group_key(b))
                with self.assertRaises(ValueError):
                    _rollup_group([a, b])

    def test_duplicate_missing_overlapping_and_ineligible_shards_are_explicit(self):
        with tempfile.TemporaryDirectory() as tmp:
            a = shard_row(tmp, 0)
            b = shard_row(tmp, 1)
            partial = _rollup_group([a])
            self.assertEqual("incomplete", partial["aggregation_status"])
            self.assertEqual(0.5, partial["shard_coverage"])
            with self.assertRaisesRegex(ValueError, "Duplicate"):
                _rollup_group([a, a])
            for flag in ("dry_run", "inspect_only", "pilot"):
                with self.subTest(flag=flag), self.assertRaises(ValueError):
                    _rollup_group([a, {**b, flag: True}])
            with self.assertRaises(ValueError):
                _rollup_group([a, {**b, "execution_valid": False}])
            path = Path(b["run_dir"]) / "selection_manifest.json"
            manifest = json.loads(path.read_text())
            manifest["selected_ids"] = [0, 2]
            from responsivegpt.experiments.selection_manifest import manifest_hash

            manifest["sha256"] = manifest_hash(manifest)
            path.write_text(json.dumps(manifest))
            with self.assertRaises(ValueError):
                _rollup_group([a, b])

    def test_declared_range_slots_and_empty_modulo_slot_merge_correctly(self):
        with tempfile.TemporaryDirectory() as tmp:
            partition = {
                "kind": "ranges",
                "target_start_index": 0,
                "target_end_index": 4,
                "slots": [
                    {"start_index": 0, "end_index": 2},
                    {"start_index": 2, "end_index": 4},
                ],
            }
            a = shard_row(tmp, 0, partition=partition, source_range=(0, 2))
            b = shard_row(tmp, 1, partition=partition, source_range=(2, 4))
            self.assertEqual("complete", _rollup_group([a, b])["aggregation_status"])
        with tempfile.TemporaryDirectory() as tmp:
            a = shard_row(tmp, 0, count=1)
            b = shard_row(tmp, 1, count=1)
            self.assertEqual(0, b["total_events"])
            self.assertEqual("complete", _rollup_group([a, b])["aggregation_status"])

    def test_only_shard_percentiles_are_not_substituted_for_raw_samples(self):
        with tempfile.TemporaryDirectory() as tmp:
            a = shard_row(tmp, 0)
            b = shard_row(tmp, 1)
            a["reactive_latency_ms_p95"] = 1
            b["reactive_latency_ms_p95"] = 100
            result = _rollup_group([a, b])
            self.assertIsNone(result["reactive_latency_ms_p95"])
            self.assertEqual(
                "not_computable",
                json.loads(result["request_latency_json"])["reactive"]["status"],
            )

    def test_failures_unknown_censoring_and_duplicate_attempts_keep_coverage(self):
        from responsivegpt.evaluation.request_latency import pooled_request_latency

        base = {
            "run_id": "A",
            "attempt_id": "a",
            "latency_ms": 1,
            "latency_status": "observed",
            "state": "parsed",
        }
        slow = {**base, "attempt_id": "b", "latency_ms": 100, "state": "unknown"}
        result = pooled_request_latency([base, base, slow])
        self.assertEqual(100, result["p95_ms"])
        self.assertEqual(2, result["total_count"])
        with self.assertRaises(ValueError):
            pooled_request_latency([base, {**base, "latency_ms": 10}])
        result = pooled_request_latency(
            [
                base,
                {**slow, "latency_status": "unknown"},
                {**slow, "attempt_id": "c", "latency_status": "censored"},
            ]
        )
        self.assertEqual(1, result["p95_ms"])
        self.assertEqual(1 / 3, result["coverage"])
        self.assertEqual(1, result["unknown_count"])
        self.assertEqual(1, result["censored_count"])

    def test_public_aggregation_writes_new_output_and_records_legacy_rejection(self):
        from responsivegpt.experiments.aggregate_shards import aggregate_shards
        from responsivegpt.experiments.io_utils import write_csv

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            a = shard_row(root, 0)
            b = shard_row(root, 1)
            source = root / "aggregate_summary.csv"
            write_csv(source, [a, b], fieldnames=list(a))
            before = source.read_bytes()
            output = root / "new_analysis"
            result = aggregate_shards(root, output_dir=output)
            self.assertEqual(1, len(result))
            self.assertEqual(before, source.read_bytes())
            self.assertFalse((root / "shard_rollup_summary.csv").exists())
            self.assertTrue((output / "analysis_provenance.json").exists())
            with self.assertRaises(FileExistsError):
                aggregate_shards(root, output_dir=output)
            write_csv(source, [legacy_row()], fieldnames=list(legacy_row()))
            self.assertEqual(
                [], aggregate_shards(root, output_dir=root / "legacy_review")
            )
            self.assertIn(
                "legacy_unverified",
                (root / "legacy_review/shard_rollup_rejections.json").read_text(),
            )

    def test_different_methods_never_share_group(self):
        self.assertNotEqual(
            _group_key(legacy_row()), _group_key(legacy_row("risk_rule", 1))
        )

    def test_legacy_without_identity_is_explicitly_unverifiable(self):
        with self.assertRaises(ValueError):
            _rollup_group([legacy_row(), legacy_row(shard=1, p95=100)])

    def test_pooled_percentile_is_nearest_rank_not_mean_of_shard_percentiles(self):
        from responsivegpt.evaluation.request_latency import pooled_request_latency

        rows = [
            {
                "run_id": "A",
                "attempt_id": str(i),
                "latency_ms": 1,
                "latency_status": "observed",
                "state": "parsed",
            }
            for i in range(100)
        ]
        rows += [
            {
                "run_id": "B",
                "attempt_id": str(i),
                "latency_ms": 100,
                "latency_status": "observed",
                "state": "parsed",
            }
            for i in range(100)
        ]
        result = pooled_request_latency(rows)
        self.assertEqual(100, result["p95_ms"])
        self.assertEqual(200, result["valid_count"])
