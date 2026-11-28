"""Version-bound R4 cloud adapter for the previously sealed source-time writer."""
from contextvars import ContextVar
import hashlib
from importlib import import_module
import json
from pathlib import Path
import sys

from ..domain.preference_state import content_hash
from ..infrastructure.atomic_io import atomic_json

ROOT = Path(__file__).resolve().parents[3]
ARCHIVE = ROOT / "docs/verification"
WRITER = ARCHIVE / "20261126_g6_window_writer_shadow_v1"
CLOCK = ARCHIVE / "20261126_g6_intent_clock_v1"
REPLAY = ARCHIVE / "20261126_g6_feedback_window_r3_v1"
SCOPE = "G6_R4_SOURCE_TIME_WINDOW_DEVELOPMENT_V1_NOT_G7"
SEED = "ResponsiveGPT|G6|R4-source-time-window|first-development-unit|20261127"
METHOD = "60eaf1d5bfc80d70c75cdf011ed7880c10d7828e60052e15bb68a3ae6276ae9b"
SEALED = "1c4e68bd7912f236ff4a42bca767178c014642adda694c768c54a4df09499bd7"


opening_slot = ContextVar('g6_r4_opening_slot', default=None)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def method_contract():
    manifest = WRITER / "manifest.json"
    if digest(manifest) != SEALED:
        raise ValueError("R4 writer evidence manifest changed")
    files = json.loads(manifest.read_bytes())["files"]
    member = "runs/ledger-verified/binding.json"
    if digest(WRITER / member) != files[member]:
        raise ValueError("R4 source identity record changed")
    identity = json.loads((WRITER / member).read_bytes())["identity"]
    if content_hash(identity) != METHOD:
        raise ValueError("R4 method identity mismatch")
    for filename, expected in identity["code"].items():
        path = (CLOCK if filename == "clock_replay.py" else WRITER) / filename
        if digest(path) != expected:
            raise ValueError("R4 method source changed: " + filename)
    if digest(REPLAY / "replay.py") != "37d3482f0b370009e5bfb5391b4b3d731bb34cabd09c07286010b19aa271f96a":
        raise ValueError("R4 physical replay source changed")
    return dict(schema="g6_r4_cloud_method_v1", arm="full", method=identity["method"],
                method_hash=METHOD, evidence_manifest_sha256=SEALED)


def install(runner):
    expected = method_contract()
    # Load the identical reviewed writer and its transitive Python modules from the checkout.
    # The source locations are fixed in code and never taken from the supplied plan.
    modules = ((REPLAY,"replay"),(CLOCK,"clock_replay"),(WRITER,"window_writer"),
               (WRITER,"ledger_snapshot"),(WRITER,"run_shadow"))
    original = list(sys.path)
    try:
        for folder, name in modules:
            sys.path.insert(0,str(folder))
            module = import_module(name)
            if Path(module.__file__).resolve() != folder / (name + ".py"):
                raise ValueError("Foreign R4 module: " + name)
        module.ShadowStudy.install(runner)
    finally:
        sys.path[:] = original
    if runner.binding["method_hash"] != expected["method_hash"] or runner.binding["run_id"] != runner.owned.run_id:
        raise ValueError("R4 installation differs from approved method")
    atomic_json(runner.root / "candidate-binding.json",runner.binding)


def save_receipts(runner):
    # The consumer can independently replay every computed window from this projection.
    receipts = dict(schema="g6_r4_window_evidence_v1",run_id=runner.owned.run_id,
                    method_hash=METHOD,validations=runner.evidence.validations,
                    inputs=runner.evidence.inputs,qualifications=runner.evidence.results)
    atomic_json(runner.root / "candidate-windows.json",receipts)
    return dict(method_hash=METHOD,computed_windows=len(receipts["qualifications"]),
                receipt_sha256=content_hash(receipts))
