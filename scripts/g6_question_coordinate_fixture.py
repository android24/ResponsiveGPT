"""Offline, nonregistered integration of the sealed single-question policy."""
from dataclasses import asdict
from importlib import import_module
import json
from pathlib import Path
import socket
import sys
import traceback

from responsivegpt.application.g6_persistent_write_contrast import PersistentWriteStudy
from responsivegpt.application.g6_window_candidate import ROOT, digest, save_receipts
from responsivegpt.domain.preference_state import PARAMETERS, content_hash
from responsivegpt.infrastructure.atomic_io import atomic_json

PLAN = ROOT / "docs/plans/20261205_g6_question_coordinate_v1"
BASE = ROOT / "runs/g6_sc1_direction_diagnostic_v2/baad77e5e3008b6d"
RAW = ROOT / "runs/g6_fixture_question_coordinate_v1"
ARMS = ("native", "speed")
PINS = {"config.json": "0bd86c0a765fda4258234c0dbbcf18ee2b794420b26b951a805e992cba4d2b5b",
        "study.json": "d6626d49160e6ea6e48b9bffcba478bb25edbcd21726eb76532b6857c3959b0f",
        "evaluation/targets.json": "4c27697b7db090105084a8b19ef7ed159789997415c9437c7b197362ccbf1436"}


def require(ok, message):
    if not ok:
        raise ValueError(message)


def read(path):
    return json.loads(path.read_bytes())


class QuestionStudy(PersistentWriteStudy):
    def __init__(self, root, config, targets, *, question_arm, evaluation_initial):
        require(question_arm in ARMS, "unknown question policy")
        self.question_arm = question_arm
        self.generated = None
        super().__init__(root, config, targets, permission="allow", evaluation_initial=evaluation_initial)

    def _bind_responder(self, answer):
        require(digest(PLAN / "contrast.py") ==
                "564c56c6b98b6759cdcffdb7eb6d44dcd2742e74280b9b56cca38e8f958ae2bd", "design drift")
        policy = import_module("docs.plans.20261205_g6_question_coordinate_v1.contrast")
        self.probe = policy.SingleQuestion(self.question_arm, self.confirmation)
        ordinary = self.evaluator.feedback

        def respond(**kw):
            start = int(kw["decision_id"].rsplit(":", 1)[1])
            snapshot = kw["source_snapshot"]
            if self.phase != "adaptation":
                return ordinary(**kw)
            q = self.probe.issue(start, snapshot)
            if q is None:
                return ordinary(**kw)
            kw["query_index"] = sorted(PARAMETERS).index(q.asked)
            event = answer(**kw)
            route = self.probe.accept(start, snapshot, event)
            self.generated = dict(question=asdict(q), route=route, frame=self.frame,
                                  event_sha256=content_hash(event))
            return event
        self.evaluator.feedback = respond


def run_fixture():
    def deny(*args, **kwargs):
        raise PermissionError("offline fixture")
    socket.socket.connect = socket.socket.connect_ex = socket.create_connection = deny
    require({k: digest(BASE / k) for k in PINS} == PINS, "fixture input changed")
    cfg = read(BASE / "config.json")
    user, = cfg["users"]
    RAW.mkdir(exist_ok=False)
    status = dict(scope="exposed engineering inputs only", inputs=PINS, source=digest(Path(__file__)),
                  arms=dict.fromkeys(ARMS, "NOT_STARTED"))
    for arm in ARMS:
        status["arms"][arm] = "STARTED"
        atomic_json(RAW / "batch.json", status)
        try:
            study = QuestionStudy(RAW / arm, cfg, read(BASE / "evaluation/targets.json")["targets"],
                                  question_arm=arm, evaluation_initial=read(BASE / "study.json")["evaluation_initial"])
            try:
                writer = study.session.committer
                s = study.run()
                require(s["technical_complete"] and s["source_frames"] == 900 and s["frozen_state_checks"] == 300
                        and s["frozen_store_unchanged"] and not s["cost"]["unresolved_requests"], "incomplete run")
                for w in (writer, study.session.committer):
                    try:
                        w.commit(user, {}, now_s=180)
                    except PermissionError:
                        continue
                    raise ValueError("writer not revoked")
                save_receipts(study)
                atomic_json(study.root / "question.json", dict(run_id=study.owned.run_id, arm=arm,
                            request=study.confirmation.request, attested=study.confirmation.answer,
                            generated=study.generated, frozen_denials=2))
            finally:
                study.close()
        except BaseException:
            status.update(error=traceback.format_exc())
            status["arms"][arm] = "FAILED"
            atomic_json(RAW / "batch.json", status)
            raise
        status["arms"][arm] = "COMPLETED"
        atomic_json(RAW / "batch.json", status)
        print(arm, "completed", flush=True)


if __name__ == "__main__":
    if sys.argv[1:] != ["fixture"]:
        raise SystemExit("use fixture; fresh nonregistered offline pair only")
    run_fixture()
