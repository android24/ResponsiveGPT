import hashlib
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts import prepare_g6_write_context as plan


class ManifestTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.protocol=plan.checked_design()
        cls.rules=cls.protocol["design"]
        cls.bounds=plan.read(plan.ROOT/plan.audit.POOL/"pool.json")["initial_prior_bounds"]
        previous=plan.read(plan.prior.FROZEN/"exposure.json")["snapshot"]
        cls.test_snapshot={k:previous[k] for k in ("historical_targets","historical_contexts","reserved_contexts","reserved_targets")}

    def test_named_draws_do_not_depend_on_traversal(self):
        a=plan.candidate(self.rules,self.bounds,1)
        self.assertEqual(a,plan.candidate(self.rules,dict(reversed(self.bounds.items())),1))
        speed=a["profile"][plan.p.SPEED]
        self.assertEqual(set(a["contexts"]),{"constant","brake_recover","limited","room"})
        self.assertEqual(len(set(a["contexts"].values())),4)
        for goal,n in (("low",-2.5),("high",2.5)):
            self.assertAlmostEqual(a["goals"][goal][plan.p.SPEED]-speed,n)
        low,high=(a["frozen"][x] for x in ("limited","room"))
        self.assertEqual([k for k in low if low[k]!=high[k]],["lead_speed_mps"])
        self.assertAlmostEqual(low["lead_speed_mps"],speed-2)
        self.assertAlmostEqual(high["lead_speed_mps"],speed+2)

    def test_overlap_skips_whole_unit_never_only_one_regime(self):
        a,b=(plan.candidate(self.rules,self.bounds,i) for i in (1,2))
        for targets,envs in (({a["targets"]["high"]},set()),(set(),{a["contexts"]["limited"]}),
                             (set(),{a["contexts"]["room"]}),({a["targets"]["low"]},{a["contexts"]["constant"]})):
            i,chosen,rejected=plan.select(self.rules,self.bounds,targets,envs,max_index=2)
            self.assertEqual((i,chosen),(2,b))
            self.assertEqual(rejected,[dict(index=1,conflicting_targets=sorted(targets),conflicting_contexts=sorted(envs))])
            with self.assertRaisesRegex(ValueError,"no unused complete candidate"):
                plan.select(self.rules,self.bounds,targets,envs,max_index=1)

    def test_binding_budget_and_input_isolation(self):
        with patch.object(plan.p.ControlledEvaluator,"score",side_effect=AssertionError("outcome lookup")), \
             patch.object(plan.p.ControlledEvaluator,"feedback",side_effect=AssertionError("feedback lookup")):
            files=plan.make_files(self.protocol,self.test_snapshot)
        m=files["manifest.json"]
        self.assertEqual(m["status"],"DESIGN_FROZEN_NOT_AUTHORIZED")
        self.assertIsNone(m["dispatch_argv"])
        self.assertEqual(m["registered_slots_started_at_freeze"],0)
        self.assertEqual(len({s["workspace"] for s in m["slots"]}),8)
        self.assertEqual([[s[k] for k in ("slot","evaluator_cell","regime","permission")] for s in m["slots"]],self.rules["order"])
        self.assertEqual({s["config_file"] for s in m["slots"]},{"adaptation-input.json"})
        cfg=files["adaptation-input.json"]
        self.assertEqual(cfg["max_frames"],900)
        self.assertEqual(cfg["inference_mode"],"offline_contract")
        self.assertFalse({"permission","regime","goal","targets","evaluation_initial"} & cfg.keys())
        for s in m["slots"]:
            self.assertEqual(s["status_at_freeze"],"NOT_STARTED")
            self.assertEqual(plan.p.target_fingerprint(files[s["evaluator_file"]][plan.p.USER]),s["target_fingerprint"])
            self.assertEqual(plan.p.environment_fingerprint("pulse",files[s["evaluation_initial_file"]]),s["evaluation_context"])
        self.assertEqual(m["budget"],self.protocol["proposed_caps"])
        self.assertEqual(m["comparison"],self.protocol["comparison"])
        self.assertEqual(m["input_file_sha256"],{k:hashlib.sha256(plan.p.encode(v)).hexdigest()
                                                for k,v in files.items() if k!="manifest.json"})

    def test_tampering_or_overwrite_is_not_repair(self):
        files=plan.make_files(self.protocol,self.test_snapshot)
        with tempfile.TemporaryDirectory() as tmp:
            dest=Path(tmp).resolve()/"frozen"
            plan.p.save_or_check(files,dest,"prepare")
            h=plan.audit.sha(dest/"manifest.json")
            plan.p.save_or_check(files,dest,"check",h)
            with self.assertRaises(FileExistsError):
                plan.p.save_or_check(files,dest,"prepare")
            target=dest/"freeze-room.json"
            target.chmod(0o600)
            target.write_bytes((dest/"freeze-limited.json").read_bytes())
            with self.assertRaisesRegex(ValueError,"drift"):
                plan.p.save_or_check(files,dest,"check",h)


if __name__=="__main__":
    unittest.main()
