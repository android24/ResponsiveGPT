"""Opt-in, fresh-only offline SC1 wiring. No cloud or default runner registration."""
from dataclasses import asdict
from importlib.util import module_from_spec, spec_from_file_location
import json
from pathlib import Path

from ..domain.preference_state import PARAMETERS, content_hash
from ..infrastructure.atomic_io import atomic_json
from ..simulation.feedback_evaluator import ControlledEvaluator
from . import g6_window_candidate as r4
from .effective_snapshot import EffectiveSnapshot
from .g6_sc1 import ARRIVAL, FIRST, HEADWAY, SPEED, WINDOW, Binding, OfflineSC1, public_samples
from .g6_staged import ADAPT_FRAMES, StagedDevelopmentRunner

VERSION = "offline_sc1_runner_v1"
CW1_FILE = r4.ROOT / "docs/verification/20261203_g6_confirm_write_v1/write_gate.py"
CW1_HASH = "375d58a29c21662d1ff8e6acfbf05cfc2d2a182c31bdc12c1ba2fad797dc0e18"


def _cw1():
    if r4.digest(CW1_FILE) != CW1_HASH:
        raise ValueError("CW1 source mismatch")
    spec = spec_from_file_location("_g6_sealed_cw1", CW1_FILE)
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _binding(run_id, env, snapshot):
    # This simulator has exactly one lead vehicle per episode, not a track-ID feed.
    return Binding(run_id, env.user_id, env.episode_id, env.episode_id+":sole-lead",
                   env.context_group_id, snapshot.profile_version, snapshot.profile_hash)


class _FrameExecutor:
    def __init__(self, recorder, policy, *, source_window, frozen):
        self.recorder, self.policy = recorder, policy
        self.source_window, self.frozen = source_window, frozen
        self.explicit_veto_frame = None

    def check(self, observation, snapshot, **kwargs):
        checked = self.recorder.check(observation, snapshot, **kwargs)
        frame = observation["source_frame"]
        frozen = self.frozen()
        if frozen != (frame >= ADAPT_FRAMES):
            raise ValueError("SC1 phase/authority mismatch")
        intents = (json.loads(r["body"]) for r in self.recorder.store.records("intents", snapshot.user_id))
        ids = [i["feedback_id"] for i in intents if i["dimension"] == self.policy.coordinate
               and i["start_time_s"] <= snapshot.source_time_s < i["expires_at_time_s"]]
        checked["sc1_arbiter"] = dict(frozen=frozen, active_intent_ids=ids,
                                      explicit_veto=self.explicit_veto_frame == frame)
        return checked

    def execute(self, env, checked):
        snap = EffectiveSnapshot.from_dict(checked["effective_snapshot"])
        frame = env.observation()["source_frame"]
        bound = _binding(self.policy.binding.run_id, env, snap)
        arbiter = checked["sc1_arbiter"]
        if arbiter["frozen"] != self.frozen():
            raise ValueError("phase changed after SC1 check")
        if self.policy.arm == "C" and frame == ARRIVAL:
            samples = public_samples(self.source_window(), bound)
            self.policy.offer_road(frame, bound, samples)
        return self.policy.execute(env, checked, binding=bound, frozen=arbiter["frozen"],
                                   veto=bool(arbiter["active_intent_ids"] or arbiter["explicit_veto"]))


class SC1Study(StagedDevelopmentRunner):
    def __init__(self, root, config, targets, *, compensation_arm, coordinate, evaluation_initial, resume=False):
        if (resume or config.get("inference_mode") != "offline_contract" or config.get("fixture_bias") != 0
                or config.get("feedback_program") != "P1" or coordinate not in (HEADWAY, SPEED)
                or compensation_arm not in ("A", "B", "C")):
            raise PermissionError("SC1 requires a new zero-bias offline P1 study")
        cw1 = _cw1()
        super().__init__(root, config, targets, arm="full", evaluation_initial=evaluation_initial)
        try:
            r4.install(self)
            self.confirmation = cw1.Confirmation(self.owned.run_id)
            cw1.bind(self.session.committer, self.confirmation)
            self._bind_responder(ControlledEvaluator(targets, program="P2").feedback)
            snapshot = self.session.committer.snapshot(self.env.user_id, now_s=0., context_group_id=self.env.context_group_id)
            binding = _binding(self.owned.run_id, self.env, snapshot)
            policy = OfflineSC1(compensation_arm, coordinate, binding, snapshot.values[coordinate])
            self.executor = _FrameExecutor(self.executor, policy, source_window=lambda: self._window_outcomes(0, WINDOW),
                                           frozen=lambda: self.session.committer.token is None)
            identity = dict(version=VERSION, arm=compensation_arm, coordinate=coordinate,
                            binding=asdict(binding), native_identity=self.owned.identity_hash,
                            r4=r4.METHOD, cw1=CW1_HASH, adapter=r4.digest(Path(__file__).with_name("g6_sc1.py")),
                            wiring=r4.digest(Path(__file__)))
            atomic_json(self.root/"sc1-binding.json", dict(identity=identity, sha256=content_hash(identity)))
            self.session.reactive.cache_namespace["sc1_study"] = content_hash(identity)
            self._bind_delivery()
        except BaseException:
            self.close()
            raise

    def _bind_responder(self, answer):
        ordinary = self.evaluator.feedback
        gate = self.confirmation
        def respond(**kwargs):
            start = int(kwargs["decision_id"].rsplit(":", 1)[1])
            snapshot = kwargs["source_snapshot"]
            if not gate.due(start, snapshot):
                return ordinary(**kwargs)
            kwargs["query_index"] = sorted(PARAMETERS).index(gate.request["dimension"])
            event = answer(**kwargs)
            gate.attest(start, snapshot, event)
            return event
        self.evaluator.feedback = respond

    def _bind_delivery(self):
        native = self.session.submit_queued_feedback
        def submit(user, event, *, now_s, context_group_id):
            result = native(user, event, now_s=now_s, context_group_id=context_group_id)
            executor = self.executor
            p = executor.policy
            # C's public-clock branch does not subscribe to behavioral feedback.
            if p.arm == "A" or (p.arm == "C" and event["kind"] != "explicit_preference"):
                return result
            fid = event["feedback_id"]
            if self.evidence.delivered.get(fid) != content_hash(event) or self.frame/5 != now_s:
                raise ValueError("unattested native delivery")
            writer = self.session.committer
            row = writer.store.feedback(user, fid)
            if not row or row["body_hash"] != content_hash(event):
                raise ValueError("SC1 learner receipt mismatch")
            snap = writer.snapshot(user, now_s=now_s, context_group_id=context_group_id)
            bound = _binding(self.owned.run_id, self.env, snap)
            if p.arm == "B" and self.frame == ARRIVAL and fid == "P1:"+FIRST:
                if row["status"] == "pending" and row["reason"] == "window_informative":
                    p.offer_personal(self.frame, bound, event, inputs=self.evidence.inputs[fid],
                                     receipt=self.evidence.results[fid])
            elif row["status"] in ("pending", "no_change") and bound == p.binding:
                if (event["kind"] == "explicit_preference" and event["dimension"] == p.coordinate
                        and event["direction"] != p.direction):
                    executor.explicit_veto_frame = self.frame
                if p.arm == "B":
                    p.observe_feedback(event, binding=bound, frame=self.frame)
            return result
        self.session.submit_queued_feedback = submit
