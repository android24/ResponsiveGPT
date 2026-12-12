from datetime import datetime
import json
import unittest
from unittest.mock import Mock

from scripts import g6_power_trace as t


class HistoryTests(unittest.TestCase):
    a=datetime.fromisoformat("2026-11-29T23:59:40+08:00")
    b=datetime.fromisoformat("2026-11-30T00:10:00+08:00")

    def test_pmset_redaction_window_offset_and_empty(self):
        lines=["2026-11-29 15:59:48 +0000 Assertions sensitive app Using Batt(Charge: 100)",
               "2026-11-29 23:58:48 +0800 Using AC(Charge: 98)",
               "2026-11-30 00:00:01 +0800 opaque unrelated"]
        r=t.history(lines,"pmset",self.a,self.b)
        self.assertEqual(r["records"],[dict(at="2026-11-29T15:59:48+00:00",source="BATT",battery_percent=100)])
        self.assertNotIn("sensitive",json.dumps(r))
        self.assertFalse(t.history([],"pmset",self.a,self.b)["continuous_ac_proven"])
        with self.assertRaises(ValueError): t.history(lines,"pmset",self.a,self.a)

    def test_powerd_parse_direction_not_profile_dump(self):
        def event(msg,proc="powerd"):
            return json.dumps(dict(timestamp="2026-11-29 23:59:48.950118+0800",eventMessage=msg,
                                   category="pmSettings",processImagePath="/system/"+proc))
        events=[event("power source change to Battery Power; profiles: AC Power=... Battery Power=..."),
                event("power source to 'AC Power'"),event("Battery Power to AC Power"),
                event("power source settings: AC Power=... Battery Power=..."),
                event("power source to AC Power; Battery Power to Battery Power"),
                event("power source to Battery Power","unrelated")]
        r=t.history(events,"powerd",self.a,self.b)
        self.assertEqual([x["source"] for x in r["records"]],["BATT","AC","AC"])
        self.assertEqual(r["unmatched_messages"],2)
        self.assertNotIn("profiles",json.dumps(r))

    def test_single_read_conditions(self):
        def txt(source,pct):
            return f"Now drawing from '{source}'\n -InternalBattery-0 (id=12345)\t{pct}%; charged;"
        for src,pct,status in (("AC Power",20,"OK"),("AC Power",19,"UNSAFE"),("Battery Power",100,"UNSAFE"),
                              ("unknown device",75,"UNSAFE"),("AC Power",101,"UNVERIFIABLE")):
            with self.subTest(src=src,pct=pct):
                sample=t.parse_sample(txt(src,pct))
                self.assertEqual(sample["status"],status)
                self.assertNotIn("12345",str(sample))
        self.assertEqual(t.parse_sample(txt("AC Power",100)+"\n -InternalBattery-1 100%;")["status"],"UNVERIFIABLE")
        self.assertEqual(t.parse_sample("")["status"],"UNVERIFIABLE")

    def test_sampling_fails_closed_without_authorizing(self):
        for second,offset,result in (("OK",0,"SAMPLED_AC_ONLY"),("UNSAFE",0,"UNSAFE"),
                                     ("UNVERIFIABLE",0,"UNVERIFIABLE"),("OK",30,"OBSERVATION_GAP")):
            with self.subTest(result=result):
                wall=Mock(side_effect=[0,0,0,1,1+offset])
                monotonic=Mock(side_effect=[0,0,0,1,1])
                samples=[]
                self.assertEqual(t.watch(1,samples.append,read=Mock(side_effect=[dict(status="OK"),dict(status=second)]),
                                         clock=wall,monotonic=monotonic,sleep=lambda _:None),result)
                self.assertEqual(len(samples),2)
        with self.assertRaises(ValueError): t.watch(3601,lambda _:None)
