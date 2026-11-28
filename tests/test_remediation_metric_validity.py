from dataclasses import replace
import json
from pathlib import Path
import tempfile
import unittest
import csv
import os
from unittest.mock import patch

from responsivegpt.domain.models import SceneState
from responsivegpt.evaluation.safety_metrics import (
    compute_frame_safety_metrics,
    aggregate_episode_safety_metrics,
    compute_llm_physics_alignment,
    thresholds_for_dataset,
)


def missing_frame(index=0):
    return compute_frame_safety_metrics(
        SceneState(
            "custom", None, None, None, None, "unknown", None, frame_index=index
        ),
        thresholds_for_dataset("highd"),
    )


class MetricValidityTests(unittest.TestCase):
    def test_real_cli_missing_observations_round_trip_and_tampering_rejected(self):
        from tests.remediation_pipeline_fixture import run_cli
        from responsivegpt.evaluation.frame_record_schema import read_frame_records
        from responsivegpt.experiments.aggregate_runs import _row_from_status
        from responsivegpt.experiments.validate_runs import validate_run_dir
        from responsivegpt.experiments.report_writer import _fmt

        with tempfile.TemporaryDirectory() as tmp:
            root = (
                Path(os.environ.get("RESPONSIVEGPT_TEST_EVIDENCE", tmp))
                / "missing_metric_cli"
            )
            run_cli(root, missing_metrics=True)
            run = root / "run"
            summary = json.loads((run / "summary.json").read_text())
            frames = read_frame_records(run / "frame_metrics.csv")
            self.assertTrue(all(f["physical_risk_index"] is None for f in frames))
            self.assertTrue(all(f["unsafe_ttc"] is None for f in frames))
            self.assertIsNone(summary["global_safety"]["avg_physical_risk_exposure"])
            self.assertIsNone(summary["global_alignment"]["avg_alignment_accuracy"])
            row = _row_from_status({"run_dir": str(run), "job": {}})
            self.assertIsNotNone(row)
            metadata = json.loads(row["metric_observations_json"])
            self.assertEqual(0, metadata["avg_physical_risk_exposure"]["valid_count"])
            self.assertEqual(2, metadata["avg_physical_risk_exposure"]["total_count"])
            self.assertEqual("unknown", _fmt(None))
            (root / "aggregate_row.json").write_text(json.dumps(row, indent=2))
            # A forged numeric value cannot silently replace an unknown observation.
            summary["global_safety"]["avg_physical_risk_exposure"] = 0
            original = (run / "summary.json").read_bytes()
            (run / "summary.json").write_text(json.dumps(summary))
            bad = validate_run_dir(run)
            self.assertFalse(bad["execution_valid"])
            self.assertTrue(
                any(
                    "contradicts observation" in reason
                    for reason in bad["execution_failure_reasons"]
                )
            )
            (root / "tamper_rejection.json").write_text(json.dumps(bad, indent=2))
            (run / "summary.json").write_bytes(original)

    def test_missingness_survives_weighted_csv_and_versioned_tables(self):
        from responsivegpt.evaluation.metric_observation import METRIC_VERSION, observe
        from responsivegpt.experiments.weighted_estimator import (
            _estimate_job,
            WEIGHTED_FIELDS,
            OBSERVATION_FIELDS,
        )
        from responsivegpt.experiments.io_utils import write_csv
        from responsivegpt.experiments.make_paper_tables import make_rag_ablation_table

        with tempfile.TemporaryDirectory() as tmp:
            root = (
                Path(os.environ.get("RESPONSIVEGPT_TEST_EVIDENCE", tmp))
                / "missing_metric_weighted"
            )
            root.mkdir(parents=True)
            samples = root / "samples"
            samples.mkdir()
            run = root / "run"
            run.mkdir()
            (samples / "highd.csv").write_text("eventId\n1\n")
            (samples / "highd_cumulative_census.csv").write_text(
                "dataset,row_index,risk_stratum,event_type,dataset_risk_label,vru_present\nhighd,0,high,following,1,0\n"
            )
            (run / "episode_summary.jsonl").write_text(
                json.dumps(
                    {
                        "event_index": 0,
                        "metric_version": METRIC_VERSION,
                        "llm_physics_alignment": {
                            "underreaction_rate": None,
                            "metric_observations": {
                                "underreaction_rate": observe([None])
                            },
                        },
                    }
                )
                + "\n"
            )
            sink = []
            weighted, _ = _estimate_job(
                status={
                    "job_id": "job",
                    "run_dir": str(run),
                    "job": {
                        "dataset": "highd",
                        "summary_csv": str(samples / "highd.csv"),
                    },
                },
                census_counts={"highd": {("high", "following", "1", "0"): 1}},
                sample_dir=samples,
                seed=0,
                observation_sink=sink,
            )
            row = next(r for r in weighted if r["metric"] == "underreaction_rate")
            self.assertFalse(row["estimate_valid"])
            self.assertIsNone(row["weighted_mean"])
            write_csv(root / "weighted.csv", weighted, WEIGHTED_FIELDS)
            write_csv(root / "observations.csv", sink, OBSERVATION_FIELDS)
            read = next(
                r
                for r in csv.DictReader((root / "weighted.csv").open())
                if r["metric"] == "underreaction_rate"
            )
            self.assertEqual("", read["weighted_mean"])
            self.assertEqual(METRIC_VERSION, read["metric_version"])
            observations = next(r for r in sink if r["metric"] == "underreaction_rate")
            self.assertEqual(
                ("unknown", 0, 1),
                (
                    observations["status"],
                    observations["valid_count"],
                    observations["total_count"],
                ),
            )
            # Legacy is an explicit separate descriptive cell, with no numeric fill.
            rows = [
                {
                    "dataset": "highd",
                    "avg_underreaction_rate": None,
                    "metric_version": v,
                }
                for v in (METRIC_VERSION, "legacy_metrics_unversioned")
            ]
            table = make_rag_ablation_table(rows, root)
            self.assertEqual(2, len(table))
            self.assertTrue(all(r["avg_underreaction_rate"] is None for r in table))
            self.assertIn(
                "metric_version",
                next(csv.reader((root / "rag_ablation_table.csv").open())),
            )

    def test_pooling_preserves_units_and_rejects_bad_counts(self):
        from responsivegpt.evaluation.metric_observation import (
            observe,
            pool_observations,
            validate_observation,
        )

        a = observe([50], unit="source_frames")
        b = observe([None], unit="source_frames")
        pooled = pool_observations([a, b])
        self.assertEqual(
            ("source_frames", 50, 0.5),
            (pooled["unit"], pooled["value"], pooled["coverage"]),
        )
        with self.assertRaises(ValueError):
            pool_observations([a, observe([2], unit="seconds")])
        with self.assertRaises(ValueError):
            validate_observation({**a, "valid_count": 2})

    def test_aggregate_analysis_never_overwrites_legacy_inputs(self):
        from responsivegpt.experiments.aggregate_runs import aggregate_experiment

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "source"
            source.mkdir()
            destination = root / "new"
            sentinel = b"legacy,score\nold,1\n"
            (source / "aggregate_summary.csv").write_bytes(sentinel)
            with patch(
                "responsivegpt.experiments.aggregate_runs.latest_usable_completed_statuses",
                return_value=[],
            ), patch(
                "responsivegpt.experiments.paper_figure_plotter.build_paper_figures"
            ):
                self.assertEqual(
                    [], aggregate_experiment(source, output_dir=destination)
                )
            self.assertEqual(sentinel, (source / "aggregate_summary.csv").read_bytes())
            self.assertEqual(
                ["aggregate_summary.csv"], [p.name for p in source.iterdir()]
            )
            self.assertTrue((destination / "analysis_provenance.json").is_file())
            with self.assertRaises(FileExistsError):
                aggregate_experiment(source, output_dir=destination)

    def test_all_missing_never_becomes_zero_risk_or_perfect_alignment(self):
        frame = missing_frame()
        self.assertIsNone(frame.unsafe_ttc)
        safety = aggregate_episode_safety_metrics([frame])
        self.assertIsNone(safety.physical_risk_exposure)
        alignment = compute_llm_physics_alignment(
            [frame], [{"risk_level": "low", "is_potential_violation": False}]
        )
        self.assertIsNone(alignment.alignment_accuracy)
        self.assertEqual(
            0, safety.metric_observations["physical_risk_exposure"]["valid_count"]
        )

    def test_missing_frames_lower_coverage_without_improving_observed_mean(self):
        unknown = missing_frame()
        known = replace(
            unknown,
            physical_risk_index=0.8,
            physical_risk_level="high",
            unsafe_ttc=True,
        )
        a = aggregate_episode_safety_metrics([known])
        b = aggregate_episode_safety_metrics([known, *[unknown] * 5])
        self.assertEqual(0.8, a.physical_risk_exposure)
        self.assertEqual(a.physical_risk_exposure, b.physical_risk_exposure)
        self.assertEqual(
            1, b.metric_observations["physical_risk_exposure"]["valid_count"]
        )
        self.assertEqual(
            6, b.metric_observations["physical_risk_exposure"]["total_count"]
        )

    def test_unknown_frame_cannot_earn_safe_action_utility(self):
        from responsivegpt.experiments.weighted_estimator import (
            _decision_episode_metrics,
        )

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "decisions.jsonl").write_text(
                json.dumps(
                    {
                        "event_index": 0,
                        "frame_safety": {"physical_risk_index": None},
                        "decision": {
                            "risk_level": "low",
                            "recommended_action": "maintain",
                            "native_success": True,
                        },
                    }
                )
                + "\n"
            )
            metrics = _decision_episode_metrics(root)[0]
            self.assertIsNone(metrics["offline_profile_utility"])

    def test_empty_episode_and_nonfinite_values_are_not_safe_scores(self):
        self.assertIsNone(aggregate_episode_safety_metrics([]).physical_risk_exposure)
        for value in (float("nan"), float("inf")):
            frame = replace(missing_frame(), physical_risk_index=value)
            self.assertIsNone(
                aggregate_episode_safety_metrics([frame]).physical_risk_exposure
            )
