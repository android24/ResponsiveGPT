import contextlib
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import os
import shutil
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from responsivegpt.evaluation.run_logger import RunLogger
from responsivegpt.experiments.experiment_fingerprint import _selected_sequence_rows
from responsivegpt.experiments.validate_runs import _expected_event_count
from responsivegpt.domain.models import SceneState
from responsivegpt.infrastructure.profile_repo import (
    JsonProfileRepository,
    default_profile,
)
from responsivegpt.infrastructure.noop_llm import NoOpLLM
from responsivegpt.infrastructure.null_modules import (
    NullRetriever,
    NullTriggerManager,
    NullProfileLearner,
)
from responsivegpt.application.service import ResponsiveGPTService
from responsivegpt.interface.runner_core import run_interaction_experiment


class SelectionTests(unittest.TestCase):
    def test_closure_checker_refuses_unimplemented_work_and_changed_code(self):
        from scripts.check_remediation_completion import inspect
        from hashlib import sha256

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            code = root / "code.py"
            code.write_text("old")
            artifact = root / "behavior.json"
            artifact.write_text('{"observed":true}')
            states = {f"F{i:02d}": "OPEN" for i in range(1, 18)}
            states["F01"] = "VERIFIED"
            record = {
                "issue_id": "F01",
                "result": "VERIFIED",
                "reviewed_by": "test",
                "assessed_at": "fixture",
                "notes": "synthetic checker fixture",
                "commands": ["fixture"],
                "artifacts": [
                    {
                        "path": str(artifact),
                        "sha256": sha256(artifact.read_bytes()).hexdigest(),
                    }
                ],
                "code_sha256": {str(code): sha256(code.read_bytes()).hexdigest()},
            }
            registry = root / "registry.json"
            registry.write_text(
                json.dumps(
                    {
                        "remediation_programs": [
                            {
                                "finding_statuses": states,
                                "architecture_statuses": {
                                    f"A{i:02d}": "OPEN" for i in range(1, 7)
                                },
                                "evidence_records": [record],
                            }
                        ]
                    }
                )
            )
            self.assertEqual(
                "PASS", inspect(registry, issues=["F01"])["registry_integrity"]
            )
            self.assertTrue(inspect(registry, require_all=True)["gate_errors"])
            code.write_text("new")
            self.assertTrue(inspect(registry)["errors"])

    def test_zero_shard_and_empty_range_reach_fingerprint_and_validator(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "summary.csv"
            path.write_text("id\n0\n1\n2\n3\n")
            job = {
                "summary_csv": str(path),
                "extra_args": {"shard_id": 0, "num_shards": 2},
            }
            self.assertEqual([0, 2], _selected_sequence_rows(list(range(4)), job))
            self.assertEqual(2, _expected_event_count(job))
            job["extra_args"] = {"end_index": 0}
            self.assertEqual([], _selected_sequence_rows(list(range(4)), job))
            self.assertEqual(0, _expected_event_count(job))

    def test_selection_manifest_has_independent_set_validation(self):
        from responsivegpt.experiments.selection_manifest import (
            SelectionConfig,
            build_selection_manifest,
            validate_selection_manifest,
        )

        cfg = SelectionConfig.from_mapping({"shard_id": "0", "num_shards": "2"})
        manifest = build_selection_manifest(4, cfg, source_sha256="a" * 64)
        self.assertEqual([0, 2], manifest["selected_ids"])
        validate_selection_manifest(manifest, source_sha256="a" * 64)
        for ids in ([0, 1, 2, 3], [0, 0], [0], [], [4]):
            with self.subTest(ids=ids), self.assertRaises(ValueError):
                validate_selection_manifest(
                    {**manifest, "selected_ids": ids}, source_sha256="a" * 64
                )
        with self.assertRaises(ValueError):
            validate_selection_manifest(manifest, source_sha256="b" * 64)

    def test_invalid_selection_values_are_not_truncated_or_coerced(self):
        from responsivegpt.experiments.selection_manifest import SelectionConfig

        for fields in (
            {"shard_id": True, "num_shards": 2},
            {"shard_id": 0, "num_shards": 0},
            {"shard_id": 2, "num_shards": 2},
            {"start_index": -1},
            {"end_index": -2},
            {"num_shards": 2},
            {"shard_id": 0.5, "num_shards": 2},
            {"limit": "1.5"},
        ):
            with self.subTest(fields=fields), self.assertRaises(ValueError):
                SelectionConfig.from_mapping(fields)
        self.assertIsNone(SelectionConfig.from_mapping({"end_index": None}).end_index)

    def test_property_partition_coverage_range_seed_and_limit(self):
        from responsivegpt.experiments.selection_manifest import SelectionConfig

        for n in (0, 1, 4, 11):
            for count in (1, 2, 5):
                groups = [
                    set(
                        SelectionConfig.from_mapping(
                            dict(
                                start_index=0, end_index=n, shard_id=s, num_shards=count
                            )
                        ).indices(n)
                    )
                    for s in range(count)
                ]
                self.assertEqual(set(range(n)), set().union(*groups))
                self.assertEqual(n, sum(map(len, groups)))
        job = {"extra_args": {"episode_order_seed": 11}, "limit": 3}
        self.assertEqual(
            _selected_sequence_rows(list(range(12)), job),
            _selected_sequence_rows(list(range(12)), job),
        )
        self.assertEqual(3, len(_selected_sequence_rows(list(range(12)), job)))

    def test_real_cli_runner_zero_shard_and_limit(self):
        self._exercise_cli_selection()

    def test_real_cli_adaptation_pool_precedes_limit_and_census_drift_rejects_resume(
        self,
    ):
        self._exercise_cli_selection(protocol=True)

    def test_independent_execution_set_check_rejects_missing_and_reordered_samples(
        self,
    ):
        from responsivegpt.experiments.selection_manifest import (
            SelectionConfig,
            build_selection_manifest,
            manifest_hash,
            validate_selection_manifest,
        )

        cfg = SelectionConfig.from_mapping({"shard_id": 0, "num_shards": 2, "limit": 2})
        manifest = build_selection_manifest(8, cfg, source_sha256="a" * 64)
        manifest.update(
            adaptation_context={"enabled": True, "episodes": 1, "pool": 2},
            adaptation_pool_ids=[0, 2],
            adaptation_ids=[0],
            planned_execution_ids=[0, 4],
            executed_ids=[0, 4],
        )
        manifest["sha256"] = manifest_hash(manifest)
        validate_selection_manifest(manifest, source_sha256="a" * 64)
        for changes in (
            {"planned_execution_ids": [0]},
            {"planned_execution_ids": [0, 2]},
            {"planned_execution_ids": [4, 0]},
            {"adaptation_ids": [2]},
            {"adaptation_pool_ids": [0, 0]},
            {"adaptation_context": {"enabled": False}},
        ):
            invalid = {**manifest, **changes}
            invalid["sha256"] = manifest_hash(invalid)
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                validate_selection_manifest(invalid, source_sha256="a" * 64)

    def _exercise_cli_selection(self, *, protocol=False):
        from responsivegpt.interface import run_ablation as cli
        from responsivegpt.experiments.experiment_fingerprint import (
            build_job_fingerprint,
        )

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            summary = root / "summary.csv"
            count = 8 if protocol else 4
            summary.write_text(
                "recordingId,minTTC\n" + "".join(f"{i},1\n" for i in range(count))
            )
            census = root / "highd_cumulative_census.csv"
            if protocol:
                census.write_text(
                    "row_index,recordingId,risk_stratum\n"
                    + "".join(f"{i},{i},low\n" for i in range(count))
                )
            original_census = census.read_text() if protocol else None
            logger = RunLogger(run_dir=str(root / "run"))
            template = root / "template.json"
            template.write_text(json.dumps(default_profile()))
            repo = JsonProfileRepository(
                str(template), str(root / "run/runtime_profile.json")
            )
            service = ResponsiveGPTService(
                NullRetriever(),
                NoOpLLM(),
                repo,
                NullTriggerManager(),
                NullProfileLearner(),
            )
            rows = [{"recordingId": i, "minTTC": "1"} for i in range(count)]
            adapter = SimpleNamespace(
                iter_rows=lambda: iter(rows), row_metadata=lambda r: dict(r)
            )
            scene = SceneState(
                "highD", 20, 50, False, 9999, "none", False, frame_index=0
            )
            seq = SimpleNamespace(
                iter_scenes=lambda: iter([scene]), validate_schema=lambda: None
            )
            ctx = dict(
                logger=logger,
                service=service,
                effective_driver_type="balanced",
                template_profile_path=str(template),
                baseline_variant="responsivegpt_full",
                runtime_profile_path=repo.runtime_path,
                final_profile_path=str(root / "final.json"),
            )
            argv = [
                "runner",
                "--dataset",
                "highd",
                "--mode",
                "episode",
                "--summary_csv",
                str(summary),
                "--inspect_only",
                "1",
                "--use_retriever",
                "0",
                "--shard_id",
                "0",
                "--num_shards",
                "2",
                "--limit",
                "1",
            ]
            if protocol:
                argv += [
                    "--profile_protocol_enabled",
                    "1",
                    "--profile_adaptation_episodes",
                    "1",
                    "--profile_adaptation_pool_episodes",
                    "2",
                    "--episode_order_seed",
                    "11",
                ]
            with patch.object(sys, "argv", argv), patch.object(
                cli, "build_experiment_context", return_value=ctx
            ), patch(
                "responsivegpt.interface.runner_core.build_event_adapter",
                return_value=adapter,
            ), patch(
                "responsivegpt.interface.runner_core.build_sequence_adapter",
                return_value=(seq, "synthetic.csv", None),
            ), patch(
                "responsivegpt.interface.runner_core.TriggerPlotter"
            ), contextlib.redirect_stdout(
                io.StringIO()
            ):
                cli.main()
            events = [
                json.loads(x)["event_index"]
                for x in (Path(logger.run_dir) / "episode_summary.jsonl")
                .read_text()
                .splitlines()
            ]
            manifest = json.loads(
                (Path(logger.run_dir) / "selection_manifest.json").read_text()
            )
            if protocol:
                # Seed 11 produces [0,2,4,6]; pool [0,2], adaptation [0],
                # evaluation [4,6], then limit=1 executes adaptation 0.
                self.assertEqual([0, 2, 4, 6], manifest["selected_ids"])
                self.assertEqual([0, 2], manifest["adaptation_pool_ids"])
                self.assertEqual([0], manifest["adaptation_ids"])
                self.assertEqual([0], manifest["planned_execution_ids"])
            else:
                self.assertEqual([0, 2], manifest["selected_ids"])
            self.assertEqual([0], events)
            self.assertEqual([0], manifest["executed_ids"])
            if protocol:
                # Census is a causal selection input, even when row identities
                # and summary remain unchanged. Reject before log pruning.
                job = {
                    "dataset": "highd",
                    "summary_csv": str(summary),
                    "sequence_root": str(root),
                    "extra_args": {"profile_protocol_enabled": 1},
                }
                with patch(
                    "responsivegpt.experiments.experiment_fingerprint._model_environment",
                    return_value={},
                ):
                    first = build_job_fingerprint(job)
                    before = {
                        str(p): p.read_bytes()
                        for p in Path(logger.run_dir).glob("*")
                        if p.is_file()
                    }
                    census.write_text(census.read_text().replace(",low", ",high"))
                    self.assertNotEqual(first, build_job_fingerprint(job))
                with patch.object(sys, "argv", argv), patch.object(
                    cli, "build_experiment_context", return_value=ctx
                ), patch(
                    "responsivegpt.interface.runner_core.build_event_adapter",
                    return_value=adapter,
                ), self.assertRaisesRegex(
                    ValueError, "Selection changed"
                ):
                    cli.main()
                self.assertEqual(
                    before,
                    {
                        str(p): p.read_bytes()
                        for p in Path(logger.run_dir).glob("*")
                        if p.is_file()
                    },
                )
            if os.environ.get("RESPONSIVEGPT_TEST_EVIDENCE"):
                inputs = Path(os.environ["RESPONSIVEGPT_TEST_EVIDENCE"]) / (
                    "cli_adaptation_inputs" if protocol else "cli_zero_shard_inputs"
                )
                inputs.mkdir(parents=True)
                shutil.copyfile(summary, inputs / "summary.csv")
                if protocol:
                    (inputs / "highd_cumulative_census.csv").write_text(original_census)
                    shutil.copyfile(census, inputs / "census_after_rejected_change.csv")
                shutil.copytree(
                    Path(logger.run_dir),
                    Path(os.environ["RESPONSIVEGPT_TEST_EVIDENCE"])
                    / ("cli_adaptation" if protocol else "cli_zero_shard"),
                )
            logger.close()

    def test_matrix_does_not_silently_truncate_bad_shard_config(self):
        from responsivegpt.experiments.experiment_matrix import _expand_dataset_shards

        for value in (
            True,
            1.5,
            {"num_shards": 2.5},
            [{"shard_id": 0.5, "num_shards": 2}],
        ):
            with self.subTest(value=value):
                if isinstance(value, list):
                    from responsivegpt.experiments.selection_manifest import (
                        SelectionConfig,
                    )

                    with self.assertRaises(ValueError):
                        SelectionConfig.from_mapping(
                            _expand_dataset_shards(value, "highd")[0]
                        )
                else:
                    with self.assertRaises(ValueError):
                        _expand_dataset_shards(value, "highd")

    def test_validator_rejects_selection_corruption_at_run_entry(self):
        from responsivegpt.experiments.validate_runs import validate_run_dir
        from responsivegpt.experiments.selection_manifest import (
            SelectionConfig,
            build_selection_manifest,
            manifest_hash,
        )

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "summary.json").write_text(
                json.dumps(
                    {
                        "total_events": 1,
                        "total_frames": 1,
                        "reactive_frames": 1,
                        "non_llm_frames": 1,
                        "selection_version": "source_row_selection_v1",
                    }
                )
            )
            (root / "episode_summary.jsonl").write_text('{"event_index":1}\n')
            manifest = build_selection_manifest(
                4,
                SelectionConfig.from_mapping({"shard_id": 0, "num_shards": 2}),
                source_sha256="a" * 64,
            )
            manifest.update(planned_execution_ids=[0, 2], executed_ids=[0, 2])
            manifest["sha256"] = manifest_hash(manifest)
            (root / "selection_manifest.json").write_text(json.dumps(manifest))
            errors = validate_run_dir(root)["execution_failure_reasons"]
            self.assertTrue(any("selection manifest" in e for e in errors), errors)


class RunIdentityTests(unittest.TestCase):
    def test_same_second_same_tag_default_runs_are_distinct(self):
        with tempfile.TemporaryDirectory() as tmp:
            with patch("responsivegpt.evaluation.run_logger.datetime") as frozen:
                frozen.now.return_value.strftime.return_value = "20000101_000000"
                a = RunLogger(tmp, "same")
                b = RunLogger(tmp, "same")
            self.assertNotEqual(a.run_dir, b.run_dir)
            a.append_decision({"owner": "A"})
            b.append_decision({"owner": "B"})
            self.assertNotEqual(
                Path(a.decisions_path).read_text(), Path(b.decisions_path).read_text()
            )
            a.close()
            b.close()

    def test_explicit_existing_directory_cannot_silently_create_again(self):
        with tempfile.TemporaryDirectory() as tmp:
            run = Path(tmp) / "run"
            a = RunLogger(run_dir=str(run), identity={"method": "A"})
            a.write_config({"method": "A"})
            a.close()
            before = (run / "config.json").read_bytes()
            with self.assertRaises((ValueError, FileExistsError)):
                RunLogger(run_dir=str(run), identity={"method": "A"})
            self.assertEqual(before, (run / "config.json").read_bytes())

    def test_resume_identity_checked_before_mutation_and_double_writer_blocked(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "run"
            a = RunLogger(run_dir=str(path), identity={"model": "A", "data": "x"})
            a.write_config({"fixed": 1})
            before = (path / "config.json").read_bytes()
            with self.assertRaises((ValueError, RuntimeError)):
                RunLogger(
                    run_dir=str(path),
                    mode="resume",
                    identity={"model": "B", "data": "x"},
                )
            with self.assertRaises((ValueError, RuntimeError)):
                RunLogger(
                    run_dir=str(path),
                    mode="resume",
                    identity={"model": "A", "data": "x"},
                )
            a.close()
            b = RunLogger(
                run_dir=str(path), mode="resume", identity={"model": "A", "data": "x"}
            )
            b.write_config({"fixed": 1})
            with self.assertRaises(ValueError):
                b.write_config({"fixed": 2})
            self.assertEqual(before, (path / "config.json").read_bytes())
            b.close()

    def test_four_processes_create_independent_runs(self):
        with tempfile.TemporaryDirectory() as tmp:
            code = "from responsivegpt.evaluation.run_logger import RunLogger; import sys; x=RunLogger(sys.argv[1],'same'); print(x.run_dir); x.close()"
            procs = [
                subprocess.Popen(
                    [sys.executable, "-c", code, tmp],
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    text=True,
                )
                for _ in range(4)
            ]
            paths = []
            for proc in procs:
                out, err = proc.communicate(timeout=20)
                self.assertEqual(0, proc.returncode, err)
                paths.append(out.strip())
            self.assertEqual(4, len(set(paths)))

    def test_resume_without_identity_keeps_original_evidence(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            raw = path / "decisions.jsonl"
            raw.write_text('{"already_returned":true}\n')
            with self.assertRaises((ValueError, FileExistsError)):
                RunLogger(run_dir=tmp, mode="resume", identity={"method": "A"})
            self.assertEqual('{"already_returned":true}\n', raw.read_text())


class BuilderIdentityTests(unittest.TestCase):
    def test_actual_builder_resume_and_reject_changed_data_and_config_before_write(
        self,
    ):
        from responsivegpt.interface import run_ablation as cli
        from responsivegpt.interface.experiment_builder import build_experiment_context

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            profiles = root / "profiles"
            profiles.mkdir()
            (profiles / "balanced.json").write_text(json.dumps(default_profile()))
            summary = root / "events.csv"
            summary.write_text("recordingId,minTTC,clipPath\n0,1,clip.csv\n")
            (root / "clip.csv").write_text("frame\n0\n")
            adapter = SimpleNamespace(
                iter_rows=lambda: iter([{"recordingId": 0, "minTTC": "1"}]),
                row_metadata=lambda r: r,
            )
            scene = SceneState(
                "highD", 20, 50, False, 9999, "none", False, frame_index=0
            )
            seq = SimpleNamespace(
                iter_scenes=lambda: iter([scene]), validate_schema=lambda: None
            )
            run = root / "run"
            contexts = []
            argv = [
                "run",
                "--dataset",
                "highd",
                "--mode",
                "episode",
                "--summary_csv",
                str(summary),
                "--sequence_root",
                str(root),
                "--profiles_dir",
                str(profiles),
                "--profile_name",
                "balanced",
                "--baseline_variant",
                "rule_only",
                "--inspect_only",
                "1",
                "--use_retriever",
                "0",
                "--resume_run_dir",
                str(run),
            ]

            def capture(args):
                ctx = build_experiment_context(args)
                contexts.append(ctx)
                return ctx

            def call(extra=()):
                try:
                    with patch.object(sys, "argv", [*argv, *extra]), patch.object(
                        cli, "build_experiment_context", side_effect=capture
                    ), patch(
                        "responsivegpt.interface.experiment_builder.load_private_env",
                        return_value={},
                    ), patch(
                        "responsivegpt.interface.runner_core.build_event_adapter",
                        return_value=adapter,
                    ), patch(
                        "responsivegpt.interface.runner_core.build_sequence_adapter",
                        return_value=(seq, str(root / "clip.csv"), None),
                    ), patch(
                        "responsivegpt.interface.runner_core.TriggerPlotter"
                    ), contextlib.redirect_stdout(
                        io.StringIO()
                    ):
                        cli.main()
                finally:
                    for ctx in contexts:
                        ctx["logger"].close()

            call()
            before = (run / "config.json").read_bytes()
            call()
            self.assertEqual(before, (run / "config.json").read_bytes())
            with self.assertRaisesRegex(ValueError, "identity mismatch"):
                call(["--limit", "1"])
            summary.write_text(summary.read_text() + "1,1,clip.csv\n")
            with self.assertRaisesRegex(ValueError, "identity mismatch"):
                call()
            self.assertEqual(before, (run / "config.json").read_bytes())
            summary.write_text("recordingId,minTTC,clipPath\n0,1,clip.csv\n")
            (run / "episode_checkpoint.json").unlink()  # synthetic missing-commit fault
            shutil.rmtree(
                run / "checkpoint_commits"
            )  # remove all reconstructable commits
            files = {p.name: p.read_bytes() for p in run.iterdir() if p.is_file()}
            with self.assertRaisesRegex(ValueError, "reconciliation"):
                call()
            self.assertEqual(
                files, {p.name: p.read_bytes() for p in run.iterdir() if p.is_file()}
            )
            if os.environ.get("RESPONSIVEGPT_TEST_EVIDENCE"):
                shutil.copytree(
                    run,
                    Path(os.environ["RESPONSIVEGPT_TEST_EVIDENCE"])
                    / "builder_identity",
                )
