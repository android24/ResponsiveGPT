import json
from pathlib import Path
import unittest
from unittest.mock import patch

from scripts import audit_g6_development_exposure as a


class ExposureAuditTests(unittest.TestCase):
    def test_frozen_input_reconciliation(self):
        report = a.audit()
        self.assertEqual(json.loads(a.DEST.read_bytes()), report)
        fixture = report["plans"][str(a.FIXTURE / "development-plan.json")]
        self.assertEqual((fixture["slots"], fixture["declared_units"]), (5, 0))

    def test_renamed_user_cannot_create_an_unseen_target(self):
        before = {"alice":dict(following_margin_s=2, progress_speed_mps=20, comfort_jerk_mps3=1.5)}
        after = {"bob":{k:float(v) for k,v in before["alice"].items()}}
        with self.assertRaisesRegex(ValueError, "overlap"):
            a.disjoint(set(map(a.target_fingerprint, before.values())),
                       set(map(a.target_fingerprint, after.values())), "target")

    def test_reserved_context_overlap_without_target_overlap(self):
        with self.assertRaisesRegex(ValueError, "contexts overlap"):
            a.disjoint({"pulse-A","brake-B"}, {"pulse-A"}, "contexts")

    def test_duplicate_fingerprints_do_not_pad_the_denominator(self):
        with self.assertRaisesRegex(ValueError, "duplicate"):
            a.hashes(["a"*64]*2)

    def test_mutated_actual_frozen_state_is_not_hidden_by_unchanged_adapt_config(self):
        read = Path.read_bytes
        def alter(path):
            data = read(path)
            if path == a.ROOT / "runs/g6_write_context_dev_v1/s01/study.json":
                row = json.loads(data)
                row["evaluation_initial"]["gap_m"] += 1
                return json.dumps(row).encode()
            return data
        with patch.object(Path, "read_bytes", alter), self.assertRaisesRegex(ValueError, "phase identity"):
            a.audit()

    def test_missing_evaluator_input_is_not_silently_ignored(self):
        scanned = a.discover()
        scanned["targets.json"].remove(Path("runs/g6_write_context_dev_v1/s01/evaluation/targets.json"))
        with patch.object(a, "discover", return_value=scanned), self.assertRaisesRegex(ValueError, "no evaluator input"):
            a.audit()

    def test_cannot_open_or_list_reserved_inputs_or_network(self):
        for event, args in [("open", (a.ROOT / "docs/plans" / a.RESERVED / "manifest.json",)),
                            ("os.scandir", (a.ROOT / "docs/plans" / a.RESERVED,)),
                            ("open", (".env",)), ("socket.connect", ())]:
            with self.subTest(event=event), self.assertRaises(PermissionError):
                a.guard(event, args)
