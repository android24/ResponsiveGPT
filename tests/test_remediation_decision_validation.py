from copy import deepcopy
import unittest
import json
import os
from pathlib import Path
import shutil
import tempfile
from responsivegpt.domain.logic import validate_decision_json
from responsivegpt.application.planning_schema import validate_planning_output


class StrictDecisionTests(unittest.TestCase):
    def test_actual_cli_invalid_response_never_counts_native_success_or_updates_state(
        self,
    ):
        from tests.remediation_pipeline_fixture import run_cli
        from responsivegpt.evaluation.frame_record_schema import read_frame_records
        from responsivegpt.infrastructure.request_ledger import RequestLedger

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            before = run_cli(root, invalid=True)
            self.assertEqual(before, (root / "run/runtime_profile.json").read_bytes())
            summary = json.loads((root / "run/summary.json").read_text())
            self.assertEqual(0, summary["llm_calls"])
            self.assertEqual(2, summary["fallback_frame_count"])
            self.assertFalse(summary["evaluation_valid"])
            self.assertFalse(summary["claim_supported"])
            rows = read_frame_records(root / "run/frame_metrics.csv")
            self.assertTrue(
                all(
                    not r["native_success"]
                    and r["response_status"] == "invalid_response"
                    for r in rows
                )
            )
            self.assertEqual(
                2, len((root / "run/invalid_responses.jsonl").read_text().splitlines())
            )
            marker = json.loads((root / "run/run_identity.json").read_text())
            ledger = RequestLedger(
                root / "run/requests.sqlite",
                run_id=marker["run_id"],
                identity_hash=marker["identity_hash"],
            )
            self.assertTrue(
                all(r["state"] == "invalid_response" for r in ledger.rows())
            )
            self.assertEqual(20, ledger.summary()["known_tokens"])
            ledger.close()
            if os.environ.get("RESPONSIVEGPT_TEST_EVIDENCE"):
                shutil.copytree(
                    root,
                    Path(os.environ["RESPONSIVEGPT_TEST_EVIDENCE"])
                    / "pipeline_invalid_response",
                )

    def test_invalid_core_fields_do_not_turn_into_low_risk(self):
        valid = {
            "is_potential_violation": False,
            "risk_level": "low",
            "confidence": 0.8,
            "reason": "visible gap",
            "recommended_action": "maintain",
            "warning": "",
            "used_evidence_ids": [],
            "evidence_support_level": "none",
        }
        bad = [
            {},
            None,
            [],
            {**valid, "is_potential_violation": "false"},
            {**valid, "confidence": float("nan")},
            {**valid, "confidence": float("inf")},
            {**valid, "confidence": 1.5},
            {**valid, "risk_level": "safe"},
        ]
        for key in valid:
            if key in ("risk_level", "is_potential_violation", "confidence"):
                x = deepcopy(valid)
                del x[key]
                bad.append(x)
        for value in bad:
            with self.subTest(value=value), self.assertRaises(ValueError):
                validate_decision_json(value)
        self.assertFalse(validate_decision_json(valid)["is_potential_violation"])

    def test_empty_and_nonfinite_planning_is_explicitly_invalid(self):
        for value in (
            {},
            None,
            [],
            {"risk_forecast": {"risk_level": "low"}, "confidence": float("nan")},
        ):
            with self.subTest(value=value), self.assertRaises(ValueError):
                validate_planning_output(value)

    def test_invalid_planning_metadata_types_cannot_become_a_valid_native_plan(self):
        valid = {
            "risk_forecast": {"risk_level": "low"},
            "recommended_strategy": {"strategy": "maintain_speed"},
            "confidence": 0.8,
        }
        for changes in (
            {"diagnostics": {"fallback": "false"}},
            {"risk_forecast": {"risk_level": "low", "time_horizon_s": "three"}},
            {"risk_forecast": {"risk_level": "low", "metric_evidence": {"ttc": False}}},
        ):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                validate_planning_output({**valid, **changes})
        self.assertTrue(
            validate_planning_output(valid)["diagnostics"]["native_success"]
        )
