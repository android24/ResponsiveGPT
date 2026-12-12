"""Exercise the adapter with source-bound records from the sealed negative fixture."""
from copy import deepcopy
import json
import unittest

from scripts import review_g6_commit_permission as audit
from scripts.g6_write_context_evidence import project, verify_link
from responsivegpt.application.preference_reasoning import validate_output
from responsivegpt.domain.preference_state import content_hash


def material(regime):
    root=audit.plan.ROOT/"runs/g6_fixture_write_context_v1"/regime
    identity=audit.read(root/"run_identity.json")
    raw=audit.read(root/"candidate-windows.json")
    tasks=[audit.body(row)["payload"] for row in audit.rows(root/"slow.sqlite",
           "SELECT * FROM tasks WHERE kind='preference' ORDER BY rowid")]
    return tasks,raw,(identity["run_id"],identity["identity_hash"])


class SemanticEvidenceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.a=material("limited")
        cls.b=material("room")

    def view(self, side, index=0):
        tasks,raw,owner=side
        return project(tasks[index],raw["inputs"],raw["qualifications"],owner)

    def test_same_model_task_but_distinct_audit_links(self):
        a,la=self.view(self.a)
        b,lb=self.view(self.b)
        self.assertEqual(a,b)
        self.assertNotEqual(la["windows"],lb["windows"])
        self.assertNotIn(la["run_id"],json.dumps(a))
        self.assertTrue(all(w["input_hash"] not in json.dumps(a) for w in la["windows"].values()))

    def test_genuinely_different_source_feedback_is_not_collapsed(self):
        observed={}
        for i,_ in enumerate(self.a[0]):
            task,_=self.view(self.a,i)
            for e in task["evidence"]:
                if "verified_window" in e:
                    w=e["verified_window"]
                    self.assertEqual(w["direction"],e["feedback"]["direction"])
                    observed[w["coordinate"],w["direction"]]=content_hash(w)
        self.assertNotEqual(observed["following_margin_s",1],observed["progress_speed_mps",-1])

    def test_foreign_private_link_even_with_identical_public_input(self):
        a,_=self.view(self.a)
        _,lb=self.view(self.b)
        _,raw,owner=self.a
        with self.assertRaisesRegex(RuntimeError,"foreign or modified private task link"):
            verify_link(a,lb,raw["inputs"],raw["qualifications"],owner)

    def test_swapped_raw_source_and_receipt_rejected_together(self):
        tasks,raw,_=self.b
        with self.assertRaisesRegex(RuntimeError,"foreign window owner"):
            project(tasks[0],raw["inputs"],raw["qualifications"],self.a[2])

    def test_modified_native_receipt_cannot_enter_prompt(self):
        tasks,raw,owner=self.a
        bad=deepcopy(tasks[0])
        bad["evidence"][0]["window_qualification"]["input_hash"]="0"*64
        with self.assertRaisesRegex(RuntimeError,"unbound native qualification"):
            project(bad,raw["inputs"],raw["qualifications"],owner)

    def test_modified_task_or_result_rejected(self):
        task,record=self.view(self.a)
        _,raw,owner=self.a
        task["evidence"][0]["verified_window"]["direction"] *= -1
        with self.assertRaisesRegex(RuntimeError,"public evidence drift"):
            verify_link(task,record,raw["inputs"],raw["qualifications"],owner)
        _,raw2,_=self.a
        changed=deepcopy(raw2["qualifications"])
        changed[task["evidence"][0]["feedback"]["feedback_id"]]["result"]["directional_response"]+=1
        with self.assertRaisesRegex(RuntimeError,"invalid private window receipt"):
            project(self.a[0][0],raw2["inputs"],changed,owner)

    def test_receipt_not_visible_until_feedback_arrives(self):
        tasks,raw,owner=self.a
        premature=deepcopy(tasks[0])
        premature["snapshot"]["source_time_s"]=0
        with self.assertRaisesRegex(RuntimeError,"unavailable at decision time"):
            project(premature,raw["inputs"],raw["qualifications"],owner)

    def test_echo_is_for_transmitted_task_not_private_task(self):
        task,_=self.view(self.a)
        echo=dict(schema_version=task["schema_version"],task_id=task["task_id"],input_sha256=content_hash(task),
                  conclusions=task["required_conclusions"],proposal=task["permitted_proposal"])
        validate_output(task,echo)
        echo["input_sha256"]=content_hash(self.a[0][0])
        with self.assertRaises(ValueError):
            validate_output(task,echo)
