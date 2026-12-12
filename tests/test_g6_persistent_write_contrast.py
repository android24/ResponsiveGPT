from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from responsivegpt.application.g6_persistent_write_contrast import PersistentWriteStudy, bind_permission
from responsivegpt.domain.preference_state import PARAMETERS
from tests.preference_fixture import apply, create, event, target


class CommitPermissionTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store, self.writer = create(tmp.name)
        self.active = True
        bind_permission(self.writer, "block", active=lambda: self.active)
        target(self.writer)

    def proposal(self):
        self.writer.ingest("A", event(), now_s=3.2)
        return self.writer.prepare("A", ["f0"], now_s=3.2, proposal_id="p0")

    def test_block_only_validated_write_and_consume_once(self):
        p = self.proposal()
        before = self.store.load("A").to_dict()
        def commit(p):
            return self.writer.commit("A", p, now_s=3.2)
        self.assertEqual(commit(dict(p, delta=9))["status"], "rejected")
        self.assertEqual(self.store.feedback("A", "f0")["status"], "pending")
        self.assertEqual(commit(p)["status"], "would_write")
        self.assertTrue(commit(p)["replayed"])
        self.assertEqual(commit(dict(p, summary="different"))["reason"], "proposal_identity_conflict")
        self.assertEqual(commit(dict(p, proposal_id="new"))["reason"], "evidence_not_pending")
        self.assertEqual(self.writer.ingest("A", event(), now_s=3.2)["status"], "would_write")
        self.assertEqual(self.store.feedback("A", "f0")["consumed_version"], 0)
        self.assertEqual(self.store.load("A").to_dict(), before)
        self.assertEqual(len(self.store.records("versions", "A")), 1)
        self.assertEqual(len(self.store.records("proposals", "A")), 1)
        self.assertEqual([r["action"] for r in self.store.records("audits", "A")].count("persistent_would_write"), 1)
        self.active = False
        with self.assertRaises(PermissionError):
            commit(p)

    def test_atomic_rollback_before_receipt(self):
        p = self.proposal()
        def fail(at):
            if at == "before_commit":
                raise RuntimeError("test rollback")
        self.writer.fault = fail
        with self.assertRaisesRegex(RuntimeError, "test rollback"):
            self.writer.commit("A", p, now_s=3.2)
        self.assertEqual(self.store.feedback("A", "f0")["status"], "pending")
        self.assertFalse(self.store.records("proposals", "A"))
        self.assertNotIn("persistent_would_write", [r["action"] for r in self.store.records("audits", "A")])

    def test_temporary_intent_and_zero_feedback_unchanged(self):
        self.assertEqual(apply(self.writer, event("zero", direction=0))["status"], "no_change")
        temp = apply(self.writer, event("temp", scope="temporary", expiry=6))
        self.assertEqual(temp["status"], "committed")
        self.assertFalse(temp["persistent_changed"])
        self.assertNotEqual(self.writer.snapshot("A", now_s=4, context_group_id="context-1").values,
                            self.store.load("A").values)
        self.assertEqual(self.writer.expire("A", now_s=6), ["temp"])

    def test_at_parameter_limit_does_not_manufacture_would_write(self):
        dim = "following_margin_s"
        values = self.store.load("A").values
        values[dim] = PARAMETERS[dim][1]
        self.writer.initialize("C", values=values)
        target(self.writer, user="C")
        res = apply(self.writer, event(user="C"), owner="C")
        self.assertEqual((res["status"], res["profile_version"]), ("no_change", 0))
        self.assertEqual(self.store.feedback("C", "f0")["reason"], "bounded_no_change")

    def test_cloud_resume_and_bad_arm_refused_before_allocating_run(self):
        with TemporaryDirectory() as d:
            root = Path(d) / "no-run"
            for mode, arm, resume in (("cloud_pilot", "allow", False), ("offline_contract", "allow", True),
                                      ("offline_contract", "other", False)):
                with self.assertRaises(PermissionError):
                    PersistentWriteStudy(root, dict(inference_mode=mode), {}, permission=arm,
                                         evaluation_initial={}, resume=resume)
                self.assertFalse(root.exists())
