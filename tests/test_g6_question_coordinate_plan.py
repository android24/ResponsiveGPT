from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from scripts import prepare_g6_question_coordinate as plan


def empty_snapshot(**changes):
    return {**dict(historical_targets=[],historical_contexts=[],reserved_targets=[],reserved_contexts=[]),**changes}


class QuestionPlanTests(TestCase):
    def test_pairing_privacy_and_no_execution(self):
        with patch.object(plan.fixture.QuestionStudy,"__init__",autospec=True,side_effect=AssertionError("ran study")), \
                patch.object(plan.parent.ControlledEvaluator,"feedback",side_effect=AssertionError("asked for answer")):
            files = plan.make_files(empty_snapshot())
        m,public = files["manifest.json"],files["public-input.json"]
        self.assertEqual([(s["evaluator_cell"],s["question_arm"]) for s in m["slots"]],
                         [("c01","native"),("c01","speed"),("c02","speed"),("c02","native")])
        self.assertEqual(len({s["workspace"] for s in m["slots"]}),4)
        self.assertEqual({s["public_input_hash"] for s in m["slots"]},{plan.audit.identity(public)})
        self.assertIsNone(m["dispatch_argv"])
        self.assertEqual((m["registered_slots_started_at_freeze"],m["total_caps"]["cloud_calls"]),(0,0))
        for disallowed in ("c01","c02","question_arm","target_fingerprint","question-coordinate"):
            self.assertNotIn(disallowed,plan.parent.encode(public).decode())
        u, = public["config"]["users"]
        initial = public["config"]["initial_preferences"][u]
        for cell,offset in (("c01",-2.5),("c02",2.5)):
            goal = files["evaluator-inputs.json"]["cells"][cell][u]
            self.assertEqual(goal,{**initial,plan.parent.SPEED:round(initial[plan.parent.SPEED]+offset,6)})

    def test_collision_on_either_target_or_context_rejects_whole_pair(self):
        a = plan.make_files(empty_snapshot())
        tf,cf = plan.known_inputs(a["public-input.json"],a["evaluator-inputs.json"]["cells"])
        self.assertEqual(len(tf),2)
        self.assertEqual(len(cf),3)
        for name,collision in (("historical_targets",sorted(tf)[0]),("reserved_targets",sorted(tf)[1]),
                               ("historical_contexts",sorted(cf)[1]),("reserved_contexts",sorted(cf)[2])):
            b = plan.make_files(empty_snapshot(**{name:[collision]}))
            exposure = b["exposure.json"]
            self.assertEqual((exposure["selected_index"],len(exposure["rejected_candidates"])),(2,1))
            new_t,new_c = plan.known_inputs(b["public-input.json"],b["evaluator-inputs.json"]["cells"])
            self.assertFalse(tf & new_t or cf & new_c)

    def test_replay_and_tamper_refusal(self):
        files = plan.make_files(empty_snapshot())
        self.assertEqual(files,plan.make_files(empty_snapshot()))
        with TemporaryDirectory() as tmp:
            folder = Path(tmp).resolve()/"frozen"
            plan.parent.save_or_check(files,folder,"prepare")
            sha = plan.audit.sha(folder/"manifest.json")
            plan.parent.save_or_check(files,folder,"check",sha)
            with self.assertRaises(FileExistsError):
                plan.parent.save_or_check(files,folder,"prepare")
            for member in ("public-input.json","evaluator-inputs.json","exposure.json"):
                with self.assertRaises(ValueError):
                    plan.parent.save_or_check({**files,member:{}},folder,"check",sha)
            with self.assertRaises(ValueError):
                plan.parent.save_or_check(files,folder,"check","0"*64)
