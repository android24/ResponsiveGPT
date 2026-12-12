"""Ports not naturally exercised inside the three-second engineering window."""
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock
import json

from responsivegpt.application.effective_snapshot import EffectiveSnapshot
from responsivegpt.application.g6_sc1 import ARRIVAL, HEADWAY, SPEED
from responsivegpt.application.g6_sc1_runner import SC1Study, _FrameExecutor, _binding
from responsivegpt.domain.preference_state import content_hash
from tests.test_g6_sc1 import Fixture


class RunnerBoundaryTests(TestCase):
    def test_live_modes_and_resume_refused_before_directory_creation(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp)/"must-not-exist"
            for mode, resume, bias in (("cloud_pilot", False, 0), ("offline_contract", True, 0),
                                       ("offline_contract", False, .5)):
                with self.assertRaises(PermissionError):
                    SC1Study(path, dict(inference_mode=mode, fixture_bias=bias, feedback_program="P1"), {},
                             compensation_arm="B",coordinate=SPEED,evaluation_initial={},resume=resume)
                self.assertFalse(path.exists())

    def test_arbiter_reads_only_live_same_coordinate_and_rechecks_frozen(self):
        f = Fixture()
        snap = EffectiveSnapshot.from_dict(f.checked()["effective_snapshot"])
        f.binding = _binding("unittest", f.env, snap)
        f.adapter.binding = f.binding
        f.offer()
        recorder = SimpleNamespace(check=f.executor.check, store=Mock())
        recorder.store.records.return_value = [
            {"body":json.dumps(dict(dimension=d, start_time_s=start, expires_at_time_s=end, feedback_id=fid))}
            for d,start,end,fid in ((SPEED,2.,4.,"current"), (SPEED,2.,3.2,"expired"),
                                    (SPEED,4.,5.,"future"), (HEADWAY,2.,4.,"other"))]
        frozen = False
        bridge = _FrameExecutor(recorder, f.adapter, source_window=lambda: self.fail("B read C window"),
                                frozen=lambda:frozen)
        checked = bridge.check(f.env.observation(),snap,decision_id="fixture",episode_id=f.env.episode_id)
        self.assertEqual(checked["sc1_arbiter"]["active_intent_ids"], ["current"])
        frozen = True
        with self.assertRaisesRegex(ValueError, "phase changed"):
            bridge.execute(f.env, checked)
        frozen = False
        self.assertEqual(bridge.execute(f.env,checked)["sc1"]["offset"],0.)
        self.assertEqual(f.adapter.reason, "frozen_or_veto")

    def test_c_behavior_delivery_never_reads_r4_or_private_direction(self):
        p = SimpleNamespace(arm="C")
        session = SimpleNamespace(submit_queued_feedback=Mock(return_value={"status":"native"}))
        bridge = SimpleNamespace(session=session,executor=SimpleNamespace(policy=p))
        SC1Study._bind_delivery(bridge)
        self.assertEqual(session.submit_queued_feedback("public",{"kind":"behavior_comparison"},
                         now_s=ARRIVAL/5,context_group_id="ctx"),{"status":"native"})

    def test_c_explicit_keep_is_only_an_execution_veto(self):
        f = Fixture("C")
        writer = Mock()
        snap = EffectiveSnapshot.from_dict(f.checked()["effective_snapshot"])
        f.adapter.binding = _binding("unittest",f.env,snap)
        writer.snapshot.return_value = snap
        event = dict(f.signal()[0],kind="explicit_preference",direction=0,feedback_id="P2:fixture")
        digest = content_hash(event)
        writer.store.feedback.return_value = dict(body_hash=digest,status="no_change")
        bridge = SimpleNamespace(owned=SimpleNamespace(run_id="unittest"),env=f.env,frame=ARRIVAL,
            executor=SimpleNamespace(policy=f.adapter,explicit_veto_frame=None),
            evidence=SimpleNamespace(delivered={event["feedback_id"]:digest}),
            session=SimpleNamespace(submit_queued_feedback=Mock(return_value={"status":"no_change"}),committer=writer))
        f.adapter.direction = 1
        SC1Study._bind_delivery(bridge)
        bridge.session.submit_queued_feedback("fixture",event,now_s=ARRIVAL/5,context_group_id=snap.context_group_id)
        self.assertEqual(bridge.executor.explicit_veto_frame,ARRIVAL)
        self.assertEqual(f.adapter.direction,1)
