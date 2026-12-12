import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from scripts import audit_g6_held_feedback as study


class HeldEvidenceTests(unittest.TestCase):
    def test_prefix_separates_time_owner_dimension_and_context(self):
        def vote(fid, time, direction=1, dim=study.SPEED, user="a", ctx="c1"):
            return dict(id=fid, arrival_s=time, direction=direction, dimension=dim, user=user,
                        context=ctx, status="pending" if direction else "no_change")
        events = [vote("earlier",1,0), vote("foreign",1,user="b"), vote("headway",2,dim="following_margin_s"),
                  vote("pos",3), vote("repeat",4), vote("future",5,ctx="c2")]
        result = study.as_of(events,"a",4)
        self.assertEqual(result["visible_ids"],["earlier","headway","pos","repeat"])
        self.assertEqual(result["directions"],[0,1,1])
        self.assertEqual(result["pending_ids"],["pos","repeat"])
        self.assertEqual(result["positive_contexts"],["c1"])
        self.assertEqual(result["zero_count"],1)
        self.assertEqual(study.as_of(events,"a",5)["positive_contexts"],["c1","c2"])

    def test_failure_in_outcome_join_preserves_blind_stage(self):
        record = dict(units={}, model_calls=0)
        with TemporaryDirectory() as tmp:
            root=Path(tmp)
            args=["--archive",str(root),"--output",str(root/"run")]
            with self.assertRaises(SystemExit):
                study.main(args)
            args[1]=str(study.probe.ROOT/"src")
            with patch.object(study,"blind",return_value=record), patch.object(
                    study,"retrospective",side_effect=ValueError("outcome mismatch")):
                with self.assertRaisesRegex(ValueError,"outcome mismatch"):
                    study.main(args)
            self.assertEqual(json.loads((root/"run/as-of.json").read_bytes()),record)
            self.assertFalse((root/"run/retrospective.json").exists())
            with self.assertRaises(FileExistsError):
                study.main(args)

    @unittest.skipUnless(os.environ.get("G6_PROBE_ARCHIVE"),"requires sealed local archive")
    def test_sealed_requests_reproduce_without_frozen_outcomes(self):
        with TemporaryDirectory() as tmp:
            a,b=Path(tmp)/"a",Path(tmp)/"b"
            for out in (a,b):
                study.main(["--archive",os.environ["G6_PROBE_ARCHIVE"],"--output",str(out)])
            for name in ("as-of.json","retrospective.json"):
                self.assertEqual((a/name).read_bytes(),(b/name).read_bytes())
            rec=json.loads((a/"as-of.json").read_bytes())
            outcomes=json.loads((a/"retrospective.json").read_bytes())
            self.assertEqual(outcomes["prefix_sha256"],study.probe.content_hash(rec))
            self.assertEqual(set(rec["units"]),{"0002","0003","0007"})
            self.assertEqual({Path(p).name for p in rec["archive_inputs"]},
                             {"manifest.json","preferences.sqlite","requests.sqlite","slow.sqlite"})
            for unit,r in rec["units"].items():
                self.assertEqual((len(r["timeline"]),len(r["holds"])),(8,1 if unit=="0007" else 2))
                speed,=[h for h in r["holds"] if h["dimension"]==study.SPEED]
                self.assertEqual(speed["time_s"],87.2)
                self.assertEqual((speed["model_directions"],len(speed["model_contexts"])),([1],1))
                self.assertEqual(speed["speed_history"]["zero_count"],2 if unit=="0007" else 0)
                self.assertNotIn(r["timeline"][-1]["id"],speed["visible_ids"])
                self.assertTrue(all(h["proposed"]=="hold" and "commit_audit_seq" in h for h in r["holds"]))
                self.assertEqual(outcomes["units"][unit]["uniform_speed_step_minus_initial"]>0,unit=="0007")
