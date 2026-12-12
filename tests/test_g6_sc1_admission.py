import tempfile
import unittest
from pathlib import Path

from scripts import audit_g6_sc1_admission as admission


class AdmissionTests(unittest.TestCase):
    def test_context_reuse_alone_blocks_and_target_reuse_alone_blocks(self):
        self.assertEqual(admission.overlap_fields("different", ["a","b"], {"past"}, {"a"}, {"new"}, {"b"}),
                         dict(historical_target=False, reserved_target=False, historical_contexts=["a"], reserved_contexts=["b"]))
        for historical, reserved in (({"t"},set()), (set(),{"t"})):
            flags = admission.overlap_fields("t", ["fresh"], historical, set(), reserved, set())
            self.assertTrue(any(flags.values()))

    def test_member_rejects_changed_bytes_and_alias(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp).resolve()
            p = root/"source"
            p.write_bytes(b"original")
            expected = admission.sha(p)
            (root/"alias").symlink_to(p)
            with self.assertRaises(ValueError):
                admission.check_member(root,"alias",expected)
            p.write_bytes(b"changed")
            with self.assertRaises(ValueError):
                admission.check_member(root,"source",expected)

    def test_public_config_has_no_evaluator_or_slot_metadata(self):
        p = admission.read(admission.ROOT/admission.PLAN/"protocol.json")
        pub = p["public"]
        for ctx in pub["contexts"]:
            cfg = admission.public_input(pub, ctx, p["run_caps"])
            other = admission.public_input(pub, {**ctx, "id":"opaque", "expected_p1_sign":-1,
                                                "target":[99], "slots":["poison"]}, p["run_caps"])
            self.assertEqual(cfg, other)
            self.assertEqual(cfg["users"], [admission.USER])
            self.assertEqual(set(cfg["initial_preferences"]), {admission.USER})
            self.assertEqual(cfg["inference_mode"], "offline_contract")
            self.assertNotIn("cloud_binding", cfg)
