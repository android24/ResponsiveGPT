import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from responsivegpt.application import g6_cloud_contract as c, g6_r4_second_unit as second, g6_r4_unstarted as s
from responsivegpt.interface import g6_cloud_development as cli


class UnstartedTests(TestCase):
    def setUp(self):
        self.path = c.ROOT / s.DEST
        self.plan = json.loads(self.path.read_bytes())

    def test_only_unstarted_carry_original_inputs_and_limits(self):
        parent, slots, origin = s.expected(c.ROOT)
        with self.assertRaisesRegex(PermissionError,"source identity drift"):
            c.validate_plan(self.path)
        self.assertEqual(c.validate_plan(self.path,check_sources=False)["slots"], slots)
        self.assertEqual([x["arm"] for x in slots], [x["arm"] for x in parent["slots"][1:]])
        self.assertEqual(origin["excluded_failed_slot"], parent["slots"][0]["slot_id"])
        cost = origin["prior_ledger"]
        self.assertEqual(cost["unknown_usage_requests"], 1)
        self.assertLessEqual(cost["attempts"] + 2400, parent["budgets"]["max_attempts"])
        self.assertLessEqual(cost["known_tokens"] + cost["reserved_tokens"] + 8000000, parent["budgets"]["max_tokens"])

    def test_reject_path_failed_slot_and_limit_changes(self):
        parent, slots, _ = s.expected(c.ROOT)
        changes = [dict(slots=[parent["slots"][0], *slots[1:]]), dict(slots=slots[::-1]),
                   dict(budgets=dict(self.plan["budgets"],max_tokens=10000000)),
                   dict(admission=dict(self.plan["admission"],usd_cap="100.00")),
                   dict(continuation={}),dict(source_sha256={})]
        for delta in changes:
            with self.subTest(keys=list(delta)), self.assertRaises(PermissionError):
                s.validate(c.ROOT, self.path, dict(self.plan, **delta))
        with self.assertRaises(PermissionError):
            s.validate(c.ROOT, self.path.with_name("copy.json"), self.plan)

    def test_reject_source_slot_with_claim(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            dest = root / second.DISPATCH_DEST
            dest.parent.mkdir(parents=True)
            for n in (dest.name, "batch-status.json", "batch-started.json"):
                dest.with_name(n).write_bytes((c.ROOT/second.DISPATCH_DEST).with_name(n).read_bytes())
            sid = self.plan["continuation"]["source_slot_ids"][0]
            dest.with_name(sid + ".started.json").touch()
            with self.assertRaisesRegex(PermissionError, "already claimed"):
                s.expected(root)

    def test_machine_window_expires_before_claim(self):
        with patch.object(cli.time, "time", return_value=self.plan["continuation"]["latest_end_epoch_s"]+1), \
                patch.object(c, "sha", return_value="fixture"), patch.object(cli, "claim_once") as claim:
            with self.assertRaisesRegex(PermissionError, "window has ended"):
                cli.execute_ready_batch(self.path, self.path.with_name("authorization.json"), self.plan, {}, {})
            claim.assert_not_called()
