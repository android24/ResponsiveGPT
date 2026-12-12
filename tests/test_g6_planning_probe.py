import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from scripts import run_g6_planning_probe as probe


def request(text):
    return dict(model="fixture", max_completion_tokens=32,
                messages=[dict(role="system", content="control"), dict(role="user", content=text)])


def example():
    on = request("obs+RAG" + probe.HINT + "\nadvice and age" + probe.REACTIVE + "\nsafety")
    off = request("obs+RAG" + probe.REACTIVE + "\nsafety")
    case = dict(key="u:5", unit="u", phase="adaptation", order=["on", "off", "repeat"], repeat_of="on",
                on=probe.content_hash(on), off=probe.content_hash(off))
    obs = dict(user_id="u", source_frame=5, source_time_s=1., gap_m=60., ego_speed_mps=20.,
               lead_speed_mps=20., previous_accel_mps2=0.)
    values = dict(following_margin_s=2., comfort_jerk_mps3=1.5, progress_speed_mps=20.)
    ctx = dict(schema_version="fixture", decision_id="f5", user_id="u", snapshot_hash="s")
    return dict(cases=[case], unavailable=[]), {case["key"]: ({"on": on, "off": off}, ctx, obs, values)}


class ProbeTests(unittest.TestCase):
    def test_mask_is_exact_and_does_not_mutate_original(self):
        p, states = example()
        pair, *_ = states["u:5"]
        case = p["cases"][0]
        self.assertEqual(probe.wire_pair(pair["on"], case["on"], case["off"]), pair)
        pair["off"]["max_completion_tokens"] = 64
        with self.assertRaisesRegex(ValueError, "masked"):
            probe.wire_pair(pair["on"], case["on"], probe.content_hash(pair["off"]))

    def test_refuse_ambiguous_block(self):
        on = request(probe.HINT + probe.HINT + probe.REACTIVE)
        with self.assertRaisesRegex(ValueError, "ambiguous"):
            probe.wire_pair(on, probe.content_hash(on), "0"*64)

    def test_eligibility_and_time_only(self):
        def tick(t, status):
            return dict(phase="adaptation", frame=t, status=status)
        picks = probe.selected([tick(15, "admitted"), tick(0, "missing"), tick(5, "admitted")])
        self.assertEqual(picks, [tick(5, "admitted"), None])

    def test_repeat_is_a_new_draw_not_a_cache_hit(self):
        panel, states = example()
        records = []
        biases = iter([1., 0., -.5])
        report = probe.run_fixture(panel, states, lambda r: {"longitudinal_bias_mps2": next(biases)}, records.append)
        self.assertEqual(records[0]["request_sha256"], records[2]["request_sha256"])
        self.assertEqual(report["cases"][0]["repeat_minus_original"]["bias"], -1.5)
        self.assertAlmostEqual(report["cases"][0]["on_minus_off"]["accel"], .3)
        self.assertEqual(report["units"][0]["repeat_minus_original"]["mean_abs"]["bias"], 1.5)

    def test_keep_infeasible_state_when_different_bias_gives_same_action(self):
        panel, states = example()
        states["u:5"][2]["gap_m"] = 0.
        records = []
        draw = lambda r: {"longitudinal_bias_mps2": float(probe.HINT in r["messages"][1]["content"])}
        result = probe.run_fixture(panel, states, draw, records.append)["cases"][0]
        self.assertEqual(result["on_minus_off"], {"bias": 1., "accel": 0.})
        self.assertEqual(records[0]["execution_status"], "best_effort_infeasible")

    def test_failure_keeps_partial_pair_and_pending_draws(self):
        for bad in (True, float("nan"), 2., {"user_id": "override"}, None):
            with self.subTest(bad=bad):
                panel, states = example()
                records = []
                replies = iter([{"longitudinal_bias_mps2": 0.}, {"longitudinal_bias_mps2": bad}])
                report = probe.run_fixture(panel, states, lambda r: next(replies), records.append)
                self.assertEqual([r["status"] for r in records], ["ok", "failed", "not_started"])
                self.assertEqual(report["status"], "failed")
                self.assertIsNone(report["cases"][0]["on_minus_off"])
                self.assertEqual(report["units"][0]["on_minus_off"]["observed"], 0)

    def test_tampered_panel_and_overwrite_refused(self):
        with TemporaryDirectory() as tmp, patch.object(probe, "prepare", return_value=example()):
            path = Path(tmp) / "panel.json"
            probe.save_new(path, {"tampered": True})
            with self.assertRaises(FileExistsError):
                probe.save_new(path, {})
            output = Path(tmp) / "out"
            with self.assertRaisesRegex(ValueError, "sealed panel"):
                probe.main(["fixture", "--panel", str(path), "--archive", "/some/archive", "--output", str(output)])
            self.assertFalse(output.exists())

    def test_stop_batch_not_just_current_pair(self):
        panel, states = example()
        case = dict(panel["cases"][0], unit="other", key="other:5")
        panel["cases"].append(case)
        states[case["key"]] = states["u:5"]
        records = []
        def fail(request):
            raise TimeoutError("fixture")
        report = probe.run_fixture(panel, states, fail, records.append)
        self.assertEqual([r["status"] for r in records], ["failed"] + ["not_started"]*5)
        self.assertTrue(all(r["scope"] == "synthetic_fixture_only" for r in records))
        self.assertTrue(all(r["on_minus_off"] is None for r in report["cases"]))

    @unittest.skipUnless(os.environ.get("G6_PROBE_ARCHIVE"), "read-only historical archive not supplied")
    def test_actual_panel_and_both_controls(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "panel.json"
            args = ["--panel", str(path), "--archive", os.environ["G6_PROBE_ARCHIVE"]]
            self.assertEqual(probe.main(["prepare", *args]), 0)
            panel = json.loads(path.read_bytes())
            self.assertEqual((len(panel["cases"]), panel["planned_draws"], len(panel["unavailable"])), (13, 39, 1))
            self.assertEqual(panel["unavailable"][0]["source_status"], "FAILED")
            for kind in ("null", "hint-sensitive"):
                out = Path(tmp) / kind
                self.assertEqual(probe.main(["fixture", *args, "--fixture", kind, "--output", str(out)]), 0)
                summary = json.loads((out / "summary.json").read_bytes())
                self.assertEqual((len(summary["units"]), summary["scope"]), (7, "synthetic_fixture_only"))
                self.assertEqual(len((out / "draws.jsonl").read_text().splitlines()), 39)
                for row in summary["cases"]:
                    self.assertEqual(row["on_minus_off"]["bias"], float(kind == "hint-sensitive"))
                    self.assertEqual(row["repeat_minus_original"], {"bias": 0., "accel": 0.})
