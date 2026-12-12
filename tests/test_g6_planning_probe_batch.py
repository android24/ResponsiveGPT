import json
import os
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from scripts import run_g6_planning_probe_batch as batch


class PolicyTests(unittest.TestCase):
    def test_no_implicit_or_recycled_authorization(self):
        plan = dict(limits=dict(max_attempts=39, max_tokens=batch.CAP, stop_on_unresolved=True))
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            batch.probe.save_new(root/"plan.json", plan)
            with self.assertRaises(PermissionError):
                batch.approval(root, plan)
            auth = dict(version=batch.VERSION, status="AUTHORIZED_SINGLE_USE_DEVELOPMENT",
                        explicit_user_approval=True, limits=plan["limits"], approval_text="controlled test only",
                        plan_sha256=batch.probe.digest(root/"plan.json"))
            for change in (dict(version="old"), dict(explicit_user_approval=False), dict(approval_text=" "),
                           dict(limits={}), dict(plan_sha256="other")):
                (root/"authorization.json").write_text(json.dumps({**auth, **change}))
                with self.assertRaises(PermissionError):
                    batch.approval(root, plan)
            (root/"authorization.json").write_text(json.dumps(auth))
            batch.approval(root, plan)

    def test_no_dispatch_after_deadline(self):
        with self.assertRaises(TimeoutError), batch.send_deadline(0):
            self.fail("deadline allowed the operation")

    def test_expiry_during_send(self):
        import time
        with self.assertRaises(TimeoutError), batch.send_deadline(time.monotonic()+.03):
            time.sleep(1)

    def test_run_budget_refuses_before_next_dispatch(self):
        from contextlib import closing
        from responsivegpt.infrastructure.request_ledger import ReservationExceeded
        with tempfile.TemporaryDirectory() as tmp, closing(batch.RequestLedger(Path(tmp)/"ledger",
                run_id="test", identity_hash="test", run_limits=dict(max_attempts=1, max_tokens=10,
                                                                     stop_on_unresolved=True))) as ledger:
            params = dict(context="reactive", phase="test", identity={}, request={}, model=batch.MODEL)
            with self.assertRaises(ReservationExceeded):
                ledger.prepare(logical_key="too-big", reservation=11, **params)
            self.assertEqual(ledger.summary()["attempts"], 0)
            first = ledger.prepare(logical_key="within-limit", reservation=10, **params)
            ledger.dispatch(first["attempt_id"])
            ledger.record_response(first["attempt_id"], {}, usage=dict(prompt_tokens=2, completion_tokens=1, total_tokens=3))
            with self.assertRaises(ReservationExceeded):
                ledger.prepare(logical_key="next", reservation=1, **params)
            self.assertEqual(ledger.summary()["attempts"], 1)


@unittest.skipUnless(os.environ.get("G6_PROBE_ARCHIVE"), "original read-only development archive required")
class BatchTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.archive = os.environ["G6_PROBE_ARCHIVE"]

    def run_cli(self, action, root, *options):
        return batch.main([action, "--archive", self.archive, "--directory", str(root), *options])

    def mock(self, scenario):
        root = self.tmp/scenario
        code = self.run_cli("mock", root, "--scenario", scenario)
        self.assertEqual(code, 0 if scenario == "complete" else 2)
        self.assertEqual(self.run_cli("inspect", root), code)
        return root, json.loads((root/"batch/summary.json").read_text())

    def test_complete_and_repeat_are_separate(self):
        root, r = self.mock("complete")
        self.assertEqual((r["ledger_attempts"], r["known_tokens"], r["reserved_tokens"], r["external_dispatches"]),
                         (39, 585, 0, 0))
        self.assertEqual(len({d["attempt_id"] for d in r["draws"]}), 39)
        self.assertEqual(len({d["provider_id"] for d in r["draws"]}), 39)
        self.assertEqual(len(r["units"]), 7)
        for case in r["contrasts"]:
            self.assertAlmostEqual(case["repeat_minus_original"]["bias"], .1)
        (root/"batch/terminal.json").rename(root/"batch/terminal.saved")
        self.assertEqual(self.run_cli("inspect", root), 2)
        with self.assertRaises(FileExistsError):
            self.run_cli("mock", root)

    def test_timeout_no_retry_and_unknown_not_free(self):
        root, r = self.mock("timeout")
        d = json.loads((root/"plan.json").read_text())["draws"][2]
        self.assertEqual([x["state"] for x in r["draws"][:4]], ["parsed","parsed","unknown","not_started"])
        self.assertEqual((r["known_tokens"], r["reserved_tokens"], r["unresolved"], r["not_started"]),
                         (30, d["reservation"], 1, 36))
        self.assertIsNotNone(r["contrasts"][0]["on_minus_off"])
        self.assertIsNone(r["contrasts"][0]["repeat_minus_original"])
        self.assertIsNone(r["units"][-1]["on_minus_off"]["mean_abs"]["bias"])

    def test_invalid_not_unknown_and_evidence_integrity(self):
        root, r = self.mock("invalid")
        self.assertEqual((r["invalid_responses"], r["unresolved"], r["known_tokens"], r["reserved_tokens"]),
                         (1, 0, 45, 0))
        db = sqlite3.connect(root/"batch/requests.sqlite")
        try:
            db.execute("update attempts set response='tampered' where state='invalid_response'")
            db.commit()
        finally:
            db.close()
        with self.assertRaisesRegex(ValueError, "response drift"):
            self.run_cli("inspect", root)

    def test_no_credentials_on_draft_or_rejected_execute(self):
        root = self.tmp/"live"
        with patch.object(batch, "LIVE", root), patch.object(batch, "load_private_env",
                side_effect=AssertionError("must not read credentials")) as secrets:
            self.assertEqual(self.run_cli("prepare", root), 0)
            with self.assertRaises(PermissionError):
                self.run_cli("execute", root)
            with self.assertRaises(SystemExit):
                self.run_cli("mock", root)
            path = root/"plan.json"
            plan = json.loads(path.read_text())
            plan["limits"]["max_tokens"] += 1
            path.write_text(json.dumps(plan))
            with self.assertRaisesRegex(ValueError, "plan drift"):
                self.run_cli("execute", root)
            self.assertFalse((root/"batch").exists())
            secrets.assert_not_called()

    def test_consumed_approval_cannot_resume_even_without_terminal_record(self):
        root = self.tmp/"live"
        with patch.object(batch, "LIVE", root), patch.object(batch, "load_private_env",
                side_effect=AssertionError("no second attempt")):
            self.run_cli("prepare", root)
            path = root/"plan.json"
            batch.probe.save_new(root/"authorization.json", dict(status="AUTHORIZED_SINGLE_USE_DEVELOPMENT",
                explicit_user_approval=True, version=batch.VERSION, approval_text="local unit test (no calls)",
                plan_sha256=batch.probe.digest(path), limits=json.loads(path.read_bytes())["limits"]))
            (root/"batch").mkdir()
            with self.assertRaisesRegex(PermissionError, "inspect only"):
                self.run_cli("execute", root)
