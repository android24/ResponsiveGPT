"""One fixed, non-registered engineering fixture. No CLI for arbitrary inputs or resume."""
import socket
import traceback
from pathlib import Path

from responsivegpt.application import g6_window_candidate as r4
from responsivegpt.application.g6_sc1 import HEADWAY, SPEED
from responsivegpt.application.g6_sc1_runner import SC1Study
from responsivegpt.infrastructure.atomic_io import atomic_json

RAW = r4.ROOT / "runs/g6_fixture_20261204_sc1_runner_v1_take2"
USER = "offline-wiring-fixture"
INITIAL = dict(ego_speed_mps=18., lead_speed_mps=18., gap_m=46., previous_accel_mps2=0.)
PROFILE = {HEADWAY:2.5, SPEED:18.5, "comfort_jerk_mps3":1.5}
TARGET = {**PROFILE, SPEED:14.5}
ARMS = ("B", "C", "A")


def run_fixture():
    def deny(*args, **kwargs):
        raise RuntimeError("network forbidden in SC1 technical fixture")
    socket.socket.connect = socket.socket.connect_ex = socket.create_connection = deny
    cfg = dict(inference_mode="offline_contract", max_frames=900, users=[USER], feedback_program="P1",
               fixture_bias=0., programs=["constant", "brake_recover", "pulse"], initial=INITIAL,
               initial_preferences={USER:PROFILE}, reasoning_mode="structured", update_rule="risk_conditioned",
               run_limits=dict(max_attempts=1200, max_tokens=3000000, stop_on_unresolved=True))
    status = dict(scope="technical fixture only", jobs=dict.fromkeys(ARMS, "NOT_STARTED"),
                  fixture_sha256=r4.digest(Path(__file__)), wiring_sha256=r4.digest(r4.ROOT/"src/responsivegpt/application/g6_sc1_runner.py"))
    RAW.mkdir(exist_ok=False)
    atomic_json(RAW/"batch.json", status)
    for arm in ARMS:
        status["jobs"][arm] = "STARTED"
        atomic_json(RAW/"batch.json", status)
        try:
            study = SC1Study(RAW/arm, cfg, {USER:TARGET}, compensation_arm=arm, coordinate=SPEED, evaluation_initial=INITIAL)
            try:
                result = study.run()
                r4.save_receipts(study)
                atomic_json(study.root/"cw1.json", dict(request=study.confirmation.request, answer=study.confirmation.answer))
                if not (result["technical_complete"] and result["source_frames"] == 900 and result["frozen_store_unchanged"]
                        and result["frozen_state_checks"] == 300 and not result["cost"]["unresolved_requests"]):
                    raise RuntimeError("incomplete fixture: "+str(result.get("status")))
            finally:
                study.close()
        except BaseException:
            status["jobs"][arm] = "FAILED"
            status["error"] = traceback.format_exc()
            atomic_json(RAW/"batch.json", status)
            raise
        status["jobs"][arm] = "COMPLETED"
        atomic_json(RAW/"batch.json", status)
        print(arm, "completed", flush=True)


if __name__ == "__main__":
    run_fixture()
