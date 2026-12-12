"""Guard the evidence reader, not a policy or a simulator."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from audit import Evidence, HERE, WINDOWS, near, sha, window_table


class AuditChecks(unittest.TestCase):
    def test_missing_or_reordered_window_rejected(self):
        rows = [
            {"window_s": w, "score": {"status": "observed", "valid_count": n, "total_count": n,
             "value": 0.1, "observed": {"comfort_jerk_mps3": 0.2}}}
            for w, n in zip(WINDOWS, [45, 75])
        ]
        self.assertEqual(len(window_table(rows)), 2)
        for invalid in (rows[:1], rows[::-1]):
            with self.assertRaises(ValueError):
                window_table(invalid)
        rows[1]["score"]["valid_count"] -= 1
        with self.assertRaises(ValueError):
            window_table(rows)

    def test_unobserved_not_zero_and_contrast_direction(self):
        data = json.loads((HERE / "audit.json").read_bytes())
        transfer = data["profile_substitution"]
        self.assertEqual((transfer["observed"], transfer["enrolled"]), (6, 7))
        missing, = (r for r in transfer["units"] if "arms" not in r)
        self.assertNotIn("minus_initial", missing)
        wins_ties_losses = [0, 0, 0]
        for row in transfer["units"]:
            if "arms" in row:
                delta = row["minus_uniform_step"]
                near(delta, row["arms"]["adapted"]["loss"] - row["arms"]["uniform_step"]["loss"])
                wins_ties_losses[0 if delta < 0 else 2 if delta > 0 else 1] += 1
        self.assertEqual(wins_ties_losses, [1, 3, 2])
        unpaired, = (a for a in data["r4_presend"]["prior_unpaired"] if a["arm"] == "fixed_profile")
        self.assertIsNone(unpaired["frozen_value"])

    def test_modified_original_rejected(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp).resolve() / "input.json"
            path.write_bytes(b"{}")
            expected = sha(path)
            e = Evidence()
            e.path(path, expected)
            path.write_bytes(b"[]")
            with self.assertRaisesRegex(ValueError, "digest mismatch"):
                e.path(path, expected)


if __name__ == "__main__":
    unittest.main()
