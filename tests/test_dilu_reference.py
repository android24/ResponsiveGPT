"""Execute pinned upstream behavior and verify the repaired promotion contract."""

import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from responsivegpt.experiments.build_dilu_memory import promote_memory
from responsivegpt.experiments.verify_dilu_reference import verify_contracts
import tests.test_dilu_completion as completion


class ReferenceDifferentialTests(unittest.TestCase):
    def test_executed_reference_messages_and_memory_updates_match(self):
        root = Path("data/baselines/dilu/upstream")
        if not (root / "dilu/driver_agent/driverAgent.py").is_file():
            self.skipTest("Fetch the pinned DiLu reference sources before differential verification")
        report = verify_contracts(root)
        self.assertEqual(28, report["check_count"])
        self.assertTrue(report["passed"], report["checks"])
        self.assertEqual(0, report["model_requests"])

    def test_collision_promotion_retains_executed_action_instead_of_corrected_action(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            completion.MemoryBuildTests()._fixture(root)
            result = promote_memory(root / "base.json", root / "batch.json", root / "approval.json", root / "new.json",
                                    embedder=SimpleNamespace(embed=lambda text: [2., 3.]))
            self.assertEqual(1, result["entries"][-1]["action"])
            self.assertEqual(4, result["entries"][-1]["corrected_action"])
            self.assertTrue(result["entries"][-1]["llm_response"].endswith("4"))

    def test_legacy_batches_cannot_be_silently_promoted_after_semantic_fix(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            completion.MemoryBuildTests()._fixture(root)
            path = root / "batch.json"
            data = json.loads(path.read_text())
            data["schema_version"] = "dilu_candidate_batch_v1"
            path.write_text(json.dumps(data))
            client = Mock()
            with self.assertRaisesRegex(ValueError, "controlled LLM training"):
                promote_memory(root / "base.json", path, root / "approval.json", root / "new.json", embedder=client)
            client.embed.assert_not_called()


if __name__ == "__main__":
    unittest.main()
