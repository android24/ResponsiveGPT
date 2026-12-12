from contextlib import ExitStack, redirect_stderr, redirect_stdout
from copy import deepcopy
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from scripts import g6_five_arm_fairness as fairness
from responsivegpt.interface import g6_cloud_development as live_cli


class FairnessDraftTests(unittest.TestCase):
    def setUp(self):
        self.draft = json.loads(fairness.DRAFT.read_bytes())

    def test_checked_in_draft_matches_reviewed_native_fixture_and_is_not_a_run(self):
        self.assertEqual(self.draft, fairness.expected_contract())
        self.assertEqual(fairness.validate(self.draft), fairness.content_hash(self.draft))
        self.assertEqual([a["arm"] for a in self.draft["arms"]], [
            "fixed_profile", "full_history_direct", "transparent_update", "respond_pattern_plus_transparent", "full"])
        self.assertEqual(self.draft["common"]["query_indices_per_episode"], [0, 12, 24, 36])
        self.assertEqual(self.draft["common"]["frozen_windows_s"], [[3, 12], [42, 57]])
        self.assertIs(self.draft["dispatchable"], False)
        self.assertEqual(self.draft["authorized_requests"], 0)
        self.assertFalse({"slots", "authorization", "execution_path", "targets", "split", "run_id"} & self.draft.keys())

    def test_removing_any_arm_fails_before_provenance_or_settings(self):
        with patch.object(fairness, "expected_contract", side_effect=AssertionError("early rejection required")):
            for i in range(5):
                changed = deepcopy(self.draft)
                del changed["arms"][i]
                with self.subTest(i=i), self.assertRaisesRegex(ValueError, "five named arms"):
                    fairness.validate(changed)

    def test_giving_only_full_an_extra_feedback_fails_before_provenance_or_settings(self):
        self.draft["arms"][-1]["adaptation_feedback_limit"] = 9
        with patch.object(fairness, "expected_contract", side_effect=AssertionError("early rejection required")):
            with self.assertRaisesRegex(ValueError, "full: exactly eight"):
                fairness.validate(self.draft)

    def test_equal_counts_do_not_authorize_other_clocks_permissions_or_budgets(self):
        for keys, value in [
                (("common", "query_indices_per_episode"), [0, 11, 24, 36]),
                (("common", "frozen_learning"), True),
                (("common", "public_inputs", "run_limits", "max_tokens"), 2000001),
                (("common", "risk_model"), "other"),
                (("common", "available_information"), "include hidden target"),
                (("arms", 1, "preference_policy"), "truncated_history"),
                (("arms", 4, "side_channel"), {"additional_feedback": 1}),
                (("accounting", "preserve_failed_and_unstarted"), False),
                (("dispatchable",), 0), (("authorized_requests",), False),
                (("provenance", "source_inventory_sha256"), "0" * 64),
                (("authorization",), "not allowed")]:
            changed = deepcopy(self.draft)
            node = changed
            for key in keys[:-1]:
                node = node[key]
            node[keys[-1]] = value
            with self.subTest(keys=keys), self.assertRaises(ValueError):
                fairness.validate(changed)

    def test_duplicate_reordered_and_substituted_arms_are_not_five_comparators(self):
        for first, second in [(0,1), (3,4)]:
            changed = deepcopy(self.draft)
            changed["arms"][first], changed["arms"][second] = changed["arms"][second], changed["arms"][first]
            with self.assertRaisesRegex(ValueError, "fixed order"):
                fairness.validate(changed)
        self.draft["arms"][2] = self.draft["arms"][4]
        with self.assertRaisesRegex(ValueError, "five named arms"):
            fairness.validate(self.draft)

    def test_duplicate_json_keys_are_rejected_by_check_command(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "draft.json"
            path.write_text('{"arms":[],' + json.dumps(self.draft)[1:])
            with redirect_stderr(io.StringIO()) as err, self.assertRaises(SystemExit) as rejected:
                fairness.main(["check", str(path)])
            self.assertEqual(rejected.exception.code, 2)
            self.assertIn("duplicate JSON field: arms", err.getvalue())

    def test_check_command_rejects_both_unfair_drafts_after_reading_only_the_draft(self):
        missing = deepcopy(self.draft)
        del missing["arms"][2]
        extra = deepcopy(self.draft)
        extra["arms"][-1]["adaptation_feedback_limit"] = 9
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "draft.json"
            for draft, message in ((missing, "five named arms"), (extra, "full: exactly eight")):
                path.write_text(json.dumps(draft))
                original_open = Path.open
                with self.subTest(message=message), patch.object(Path, "open", autospec=True,
                        side_effect=original_open) as reads, redirect_stderr(io.StringIO()) as err:
                    with self.assertRaises(SystemExit) as rejected:
                        fairness.main(["check", str(path)])
                    self.assertEqual(rejected.exception.code, 2)
                    self.assertIn(message, err.getvalue())
                    reads.assert_called_once_with(path)
                self.assertEqual(list(path.parent.iterdir()), [path])

    def test_real_cli_refuses_before_reading_any_other_file_or_touching_dispatch(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = (Path(tmp) / "draft.json").resolve()
            auth = path.with_name("authorization.json")
            original_open = Path.open

            def only_draft_read(p, mode="r", *args, **kwargs):
                self.assertEqual((p, mode), (path, "r"))
                return original_open(p, mode, *args, **kwargs)

            cases = [self.draft, deepcopy(self.draft), deepcopy(self.draft)]
            cases[1]["arms"].pop(2)
            cases[2]["arms"][-1]["adaptation_feedback_limit"] += 1
            for idx, draft in enumerate(cases):
                path.write_text(json.dumps(draft))
                with ExitStack() as stack:
                    stack.enter_context(patch.object(Path, "open", only_draft_read))
                    for owner, attr in [(live_cli.contract, "bound_settings"), (live_cli.contract, "load_private_env"),
                                        (live_cli, "collect_exposure"), (live_cli, "claim_once"),
                                        (live_cli, "check_readiness"), (live_cli, "hold_awake")]:
                        stack.enter_context(patch.object(owner, attr, side_effect=AssertionError(attr)))
                    for action, args in (("check", []), ("preflight", []),
                                         ("authorize", ["--approved-plan-sha256", "0"*64, "--approval-text", "fixture"]),
                                         ("execute", ["--authorization", str(auth)]),
                                         ("run-slot", ["--authorization", str(auth), "--slot", "fixture"])):
                        with self.subTest(case=idx, action=action), self.assertRaisesRegex(
                                PermissionError, "versioned development-only draft"):
                            live_cli.main([action, "--plan", str(path), *args])
                self.assertEqual(list(path.parent.iterdir()), [path])

    def test_show_is_deterministic_and_check_is_read_only(self):
        with redirect_stdout(io.StringIO()) as text:
            self.assertEqual(fairness.main(["show"]), 0)
        self.assertEqual(json.loads(text.getvalue()), self.draft)
        with redirect_stdout(io.StringIO()) as text:
            self.assertEqual(fairness.main(["check"]), 0)
        self.assertEqual(json.loads(text.getvalue())["status"], "VALID_NON_DISPATCHABLE_DRAFT")
