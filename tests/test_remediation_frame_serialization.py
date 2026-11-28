from pathlib import Path
import tempfile
import unittest
import json
import os
import shutil
import subprocess
import sys


class FrameSerializationTests(unittest.TestCase):
    def test_ten_thousand_frame_serializer_stays_within_declared_local_bounds(self):
        from responsivegpt.evaluation.frame_record_schema import read_frame_records

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            child = subprocess.run(
                [
                    sys.executable,
                    "tests/remediation_fault_worker.py",
                    tmp,
                    "serialization_10000",
                ],
                capture_output=True,
                text=True,
                timeout=60,
            )
            self.assertEqual(0, child.returncode, child.stderr)
            observation = json.loads((root / "resource_observation.json").read_text())
            self.assertEqual(10000, len(read_frame_records(root / "frames.csv")))
            self.assertLessEqual(observation["rss_bytes"], 1024 * 1024 * 1024)
            self.assertLessEqual(observation["output_bytes"], 512 * 1024 * 1024)
            if os.environ.get("RESPONSIVEGPT_TEST_EVIDENCE"):
                shutil.copytree(
                    root,
                    Path(os.environ["RESPONSIVEGPT_TEST_EVIDENCE"])
                    / "serializer_resource_10000",
                )

    def test_actual_cli_modes_roundtrip_unknown_vru_and_never_claim_primary(self):
        from tests.remediation_pipeline_fixture import run_cli
        from responsivegpt.evaluation.frame_record_schema import read_frame_records
        from responsivegpt.experiments.validate_runs import validate_run_dir

        for mode in ("dry_run", "inspect_only", "normal"):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                run_cli(root, mode=mode)
                records = read_frame_records(root / "run/frame_metrics.csv")
                self.assertEqual(2, len(records))
                self.assertTrue(all(r["vrus_present"] is None for r in records))
                self.assertTrue(
                    all(
                        r["num_rag_evidence"] == 0 and r["rag_mode"] == "none"
                        for r in records
                    )
                )
                summary = json.loads((root / "run/summary.json").read_text())
                self.assertTrue(summary["technical_complete"])
                self.assertFalse(summary["evaluation_valid"])
                self.assertFalse(summary["claim_supported"])
                self.assertNotEqual("PRIMARY_READY", summary["result_readiness"])
                if mode != "normal":
                    self.assertFalse((root / "provider_calls.jsonl").exists())
                result = validate_run_dir(root / "run")
                self.assertFalse(
                    any(
                        "frame serialization invalid" in e
                        for e in result["execution_failure_reasons"]
                    ),
                    result,
                )
                with (root / "run/frame_metrics.csv").open("a") as out:
                    out.write("corrupt,row\n")
                self.assertTrue(
                    any(
                        "frame serialization invalid" in e
                        for e in validate_run_dir(root / "run")[
                            "execution_failure_reasons"
                        ]
                    )
                )
                if os.environ.get("RESPONSIVEGPT_TEST_EVIDENCE"):
                    # Preserve both the bad projection and the unmodified raw
                    # successful record in its own evidence file.
                    (root / "valid_frame_records.json").write_text(
                        json.dumps(records, indent=2)
                    )
                    shutil.copytree(
                        root,
                        Path(os.environ["RESPONSIVEGPT_TEST_EVIDENCE"])
                        / ("pipeline_" + mode),
                    )

    def test_named_record_preserves_unknown_and_default_column_alignment(self):
        from responsivegpt.evaluation.frame_record_schema import (
            FrameRecord,
            write_frame_record,
            read_frame_records,
        )

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "frames.csv"
            record = FrameRecord.from_values(
                event_index=0,
                frame_index=0,
                decision_source="dry_run",
                vrus_present=None,
            )
            write_frame_record(path, record)
            rows = read_frame_records(path)
            self.assertIsNone(rows[0]["vrus_present"])
            self.assertEqual(0, rows[0]["num_rag_evidence"])
            self.assertEqual("none", rows[0]["rag_mode"])

    def test_wrong_columns_or_unknown_named_fields_are_rejected(self):
        from responsivegpt.evaluation.frame_record_schema import (
            FrameRecord,
            read_frame_records,
        )

        with self.assertRaises(ValueError):
            FrameRecord.from_values(event_index=0, typo=1)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "frames.csv"
            path.write_text("event_index,frame_index\n0\n")
            with self.assertRaises(ValueError):
                read_frame_records(path)
