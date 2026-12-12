"""Two engineering runs on the already exposed SC1 wiring fixture; no dispatch CLI."""
import json
from pathlib import Path
import socket
import traceback

from responsivegpt.application.g6_persistent_write_contrast import PersistentWriteStudy
from responsivegpt.application.g6_window_candidate import ROOT, save_receipts
from responsivegpt.infrastructure.atomic_io import atomic_json

RAW = ROOT / "runs/g6_engineering_commit_permission_v1"
BASE = ROOT / "runs/g6_fixture_20261204_sc1_runner_v1_take2/B"
ARMS = ("allow", "block")


def read(path):
    return json.loads(path.read_bytes())


def run():
    def deny(*args, **kwargs):
        raise PermissionError("no network in commit-permission fixture")
    socket.socket.connect = socket.socket.connect_ex = socket.create_connection = deny
    # Reuse only public config, evaluation initial and evaluator-private goals,
    # not old trajectories, model responses, or any learned profile.
    config = read(BASE / "config.json")
    initial = read(BASE / "study.json")["evaluation_initial"]
    targets = read(BASE / "evaluation/targets.json")["targets"]
    RAW.mkdir(exist_ok=False)
    status = dict(scope="nonregistered engineering only", arms=dict.fromkeys(ARMS, "NOT_STARTED"))
    for permission in ARMS:
        status["arms"][permission] = "STARTED"
        atomic_json(RAW / "batch.json", status)
        try:
            study = PersistentWriteStudy(RAW / permission, config, targets, permission=permission,
                                         evaluation_initial=initial)
            try:
                old_writer = study.session.committer
                result = study.run()
                if not (result["technical_complete"] and result["source_frames"] == 900
                        and result["frozen_store_unchanged"] and result["frozen_state_checks"] == 300
                        and not result["cost"]["unresolved_requests"]):
                    raise RuntimeError("incomplete engineering fixture")
                for writer in (study.session.committer, old_writer):
                    try:
                        writer.commit(config["users"][0], {}, now_s=180)
                    except PermissionError:
                        pass
                    else:
                        raise RuntimeError("retained commit capability after freeze")
                save_receipts(study)
                atomic_json(study.root / "cw1.json", dict(request=study.confirmation.request,
                            answer=study.confirmation.answer, frozen_denials=2))
            finally:
                study.close()
        except BaseException:
            status.update(error=traceback.format_exc())
            status["arms"][permission] = "FAILED"
            atomic_json(RAW / "batch.json", status)
            raise
        status["arms"][permission] = "COMPLETED"
        atomic_json(RAW / "batch.json", status)
        print(permission, "completed", flush=True)


if __name__ == "__main__":
    run()
