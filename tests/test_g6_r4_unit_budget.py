from copy import deepcopy
import unittest

from scripts.audit_g6_r4_unit_budget import ARMS, caps_for, meter, prefix_windows


class TestBudget(unittest.TestCase):
    def test_reservations_not_billed_twice(self):
        ledger = dict(attempts=9, chat_attempts=5, local_attempts=4, known_total_tokens=200,
                      known_prompt_tokens=170, known_cached_tokens=30, known_completion_tokens=30,
                      reserved_tokens=47, local_embedding_reserved_tokens=19)
        c = meter(ledger)
        self.assertEqual((c["budget_tokens"], c["known_tokens"], c["other_reserve"]), (247, 200, 28))
        for bad in ({}, dict(ledger, attempts=8), dict(ledger, local_embedding_reserved_tokens=50),
                    dict(ledger, known_total_tokens=230)):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                meter(bad)

    def test_prefix_is_physical_not_terminal_score(self):
        self.assertEqual([prefix_windows(i) for i in (0, 658, 659, 725, 883, 884, 899, 900)],
                         [0, 0, 1, 1, 1, 2, 2, 2])
        for invalid in (901, -1, 3.2):
            with self.assertRaises(ValueError):
                prefix_windows(invalid)

    def test_one_matched_sequential_unit(self):
        plan = dict(slots=[dict(slot_id=f"u__{a}", unit_id="u", arm=a, public_execution=dict(max_frames=900,
                         run_limits=dict(max_attempts=600, max_tokens=2_000_000, stop_on_unresolved=True))) for a in ARMS],
                    binding=dict(max_wall_time_s=1800), budgets=dict(max_parallel_slots=1, max_attempts=3000,
                    max_tokens=10_000_000, max_wall_time_s=9000), stop_policy="no resume/retry/replacement")
        self.assertEqual(caps_for(plan)["full"]["budget_tokens"], 2_000_000)
        for mut in ("swap", "unit", "cap", "resume"):
            p = deepcopy(plan)
            if mut == "swap":
                p["slots"].reverse()
            elif mut == "unit":
                p["slots"][0]["unit_id"] = "other"
            elif mut == "cap":
                p["budgets"]["max_tokens"] += 1
            else:
                p["slots"][0]["public_execution"]["run_limits"]["stop_on_unresolved"] = False
            with self.subTest(mut=mut), self.assertRaises(ValueError):
                caps_for(p)
