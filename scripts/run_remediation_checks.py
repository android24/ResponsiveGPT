"""Offline regression runner: block sockets before imports/discovery and keep raw logs."""

import argparse
import socket

_blocked = []


def _deny(*a, **k):
    _blocked.append("unexpected_real_socket_attempt")
    raise AssertionError("Real network access is disabled in remediation regressions")


socket.socket.connect = _deny
socket.socket.connect_ex = _deny
socket.create_connection = _deny
import contextlib
import hashlib
import io
import json
import os
from pathlib import Path
import sys
import types
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT))
sys.dont_write_bytecode = True
os.environ['PYTHONPATH'] = os.pathsep.join([str(ROOT/'src'),str(ROOT),os.environ.get('PYTHONPATH','')])
os.environ.setdefault("MPLCONFIGDIR", "/private/tmp/responsivegpt-remediation-mpl")
os.environ["MPLBACKEND"] = "Agg"
package = types.ModuleType("tests")
package.__path__ = [str(ROOT / "tests")]
sys.modules["tests"] = package


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--issues", default="F01,F08,F15")
    p.add_argument("--all", action="store_true")
    p.add_argument("--block-network", action="store_true")
    p.add_argument("--output-dir", type=Path, required=True)
    a = p.parse_args()
    a.output_dir.mkdir(parents=True, exist_ok=False)
    os.environ["RESPONSIVEGPT_TEST_EVIDENCE"] = str(
        (a.output_dir / "fixtures").resolve()
    )
    capture = io.StringIO()
    log = io.StringIO()
    with contextlib.redirect_stdout(capture), contextlib.redirect_stderr(capture):
        if a.all:
            suite = unittest.defaultTestLoader.discover(
                str(ROOT / "tests"), pattern="test_*.py"
            )
        else:
            selected = set(a.issues.split(","))
            mapping = {
                "PREF": "tests.test_remediation_preference_state",
                "F02": "tests.test_remediation_preference_state",
                "F03": "tests.test_remediation_preference_state",
                "F05": "tests.test_remediation_feedback_lifecycle",
                "F11": "tests.test_remediation_snapshot_integration",
                "REL-01": "tests.test_g2_runtime_boundaries",
                "REL-02": "tests.test_g2_runtime_boundaries",
                "REL-07": "tests.test_g2_runtime_boundaries",
                "F01": "tests.test_remediation_selection_identity",
                "F15": "tests.test_remediation_selection_identity",
                "F08": "tests.test_remediation_cache_identity",
                "F06": "tests.test_remediation_state_persistence",
                "F07": "tests.test_remediation_request_recovery",
                "F09": "tests.test_remediation_decision_validation",
                "F14": "tests.test_remediation_frame_serialization",
                "F10": "tests.test_remediation_metric_validity",
                "F12": "tests.test_remediation_evaluation_clock",
                "F13": "tests.test_remediation_evaluation_clock",
                "F16": "tests.test_remediation_shard_aggregation",
                "F17": "tests.test_remediation_shard_aggregation",
            }
            if not selected <= mapping.keys():
                raise ValueError("No implemented regression suite for requested issue")
            suite = unittest.defaultTestLoader.loadTestsFromNames(
                sorted({mapping[x] for x in selected})
            )
        result = unittest.TextTestRunner(stream=log, verbosity=2).run(suite)
    (a.output_dir / "tests.log").write_text(
        log.getvalue() + "\nCAPTURED OUTPUT\n" + capture.getvalue()
    )
    state = {
        "run": result.testsRun,
        "failures": len(result.failures),
        "errors": len(result.errors),
        "skipped": len(result.skipped),
        "success": result.wasSuccessful() and not _blocked,
        "blocked_socket_attempts": len(_blocked),
        "real_network_calls": 0,
        "command": sys.argv,
        "source_sha256": {
            str(f.relative_to(ROOT)): hashlib.sha256(f.read_bytes()).hexdigest()
            for pattern in ("src/**/*.py", "tests/*.py", "scripts/*.py")
            for f in sorted(ROOT.glob(pattern))
        },
    }
    (a.output_dir / "result.json").write_text(
        json.dumps(state, ensure_ascii=False, indent=2) + "\n"
    )
    print(json.dumps({k: v for k, v in state.items() if k != "source_sha256"}))
    return 0 if state["success"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
