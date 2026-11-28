"""Offline process used for the selected-route runner resource acceptance."""

import argparse
import json
import os
from pathlib import Path
import resource
import socket
import sys
import time
import types

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(ROOT)]
package = types.ModuleType("tests")
package.__path__ = [str(ROOT / "tests")]
sys.modules["tests"] = package
blocked = []


def deny(*a, **kw):
    blocked.append(True)
    raise AssertionError("Resource worker forbids real network")


socket.socket.connect = deny
socket.socket.connect_ex = deny
socket.create_connection = deny
from tests.remediation_runtime_fixture import make_inputs, run_runtime, feedback
from responsivegpt.infrastructure.atomic_io import atomic_json

parser = argparse.ArgumentParser()
parser.add_argument("--root", type=Path, required=True)
parser.add_argument("--frames", type=int, required=True)
parser.add_argument("--user-id", required=True)
parser.add_argument("--start-file", type=Path, required=True)
parser.add_argument("--fault-after", type=int, default=0)
parser.add_argument("--observation", default="resource_observation.json")
args = parser.parse_args()
if not (args.root / "events.csv").exists():
    make_inputs(
        args.root,
        frames=args.frames,
        user_id=args.user_id,
        schedule=[feedback(user_id=args.user_id)],
    )
atomic_json(
    args.root / "ready.json",
    {"pid": os.getpid(), "user_id": args.user_id, "frames": args.frames},
)
while not args.start_file.exists():
    time.sleep(0.1)
started = time.perf_counter()
responses = 0


def fault(stage):
    global responses
    if stage == "response_recorded":
        responses += 1
    if (
        args.fault_after
        and responses == args.fault_after
        and stage == "response_recorded"
    ):
        atomic_json(
            args.root / "fault-fired.json",
            {
                "stage": stage,
                "responses": responses,
                "pid": os.getpid(),
                "known_response_preserved": True,
            },
        )
        os._exit(81)


run_runtime(
    args.root,
    user_id=args.user_id,
    stride=5,
    planning_interval=10,
    fault=fault,
    extra=["--feedback_events_jsonl", str(args.root / "feedback.jsonl")],
)
peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
rss = peak if sys.platform == "darwin" else peak * 1024
output = sum(p.stat().st_size for p in args.root.rglob("*") if p.is_file())
atomic_json(
    args.root / args.observation,
    {
        "pid": os.getpid(),
        "rss_bytes": rss,
        "output_bytes": output,
        "elapsed_s": time.perf_counter() - started,
        "frames": args.frames,
        "user_id": args.user_id,
        "blocked_socket_attempts": len(blocked),
        "real_network_calls": 0,
        "command": sys.argv,
        "scope": "actual CLI/CSV adapters/builder/runner/reactive/planning/RAG/logging/plots; deterministic local provider responses; no new preference algorithm or env.step claim",
    },
)
if blocked:
    raise SystemExit(1)
