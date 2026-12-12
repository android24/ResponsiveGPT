"""Exact, separately funded post-stop development rosters."""
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
from typing import Callable

from scripts import inspect_g6_dev05_unstarted as inventory
from .g6_spend_receipt import read, require


VERSION = "dev05_untouched_nine_v1"
DOMAIN = b"ResponsiveGPT/DEV05/untouched-nine/v1\0"
SOURCE = "g6_dev05_fb4efeb1_01"
DEST = SOURCE + "_untouched_nine_v1"
INVENTORY = Path(__file__).resolve().parents[3] / "docs/plans/20261212_g6_dev05_unstarted_nine/slots.json"
PIN = "587757b91339bb5a2dc02446edfa8f3e78df9d22decbef5e3298a024a9bc2836"
LIMITS = dict(slots=9, parallel_slots=1, attempts=5400, tokens=18_000_000, seconds=16_200)
BATCH_CAP = 166_970_000_000  # The original USD 185.53 less the entire first-slot cap.


def registered(plan):
    return plan.get("execution", {}).get("version") == VERSION


def provenance():
    return dict(source_batch=SOURCE, source_plan_sha256=inventory.PINS["development-plan.json"],
                source_terminal_sha256=inventory.PINS["batch-status.json"], inventory_sha256=PIN,
                classification="post_stop_supplement_not_independent_units")


def verify_parent(source, slots):
    require(source == source.resolve() and source.name == SOURCE, "redirected follow-up source")
    raw = INVENTORY.read_bytes()
    require(hashlib.sha256(raw).hexdigest() == PIN, "changed follow-up inventory")
    verified = inventory.inspect(source)
    require(verified == json.loads(raw), "source no longer matches registered inventory")
    original = inventory.checked(source, "development-plan.json")
    require(slots == original["slots"][1:] and len(slots) == LIMITS["slots"],
            "follow-up must contain only the nine untouched source slots in order")


def has_source(runs):
    return os.path.lexists(runs/SOURCE)


NINE_TERMINAL = "6f36c6720bf041e85dea1b67fe87ae542db2bea01b5bca687256e944e8311678"


def first_provenance():
    return dict(source_batch=SOURCE, source_plan_sha256=inventory.PINS["development-plan.json"],
                source_terminal_sha256=inventory.PINS["batch-status.json"],
                completed_supplement=DEST, completed_terminal_sha256=NINE_TERMINAL,
                classification="post_hoc_fixed_profile_diagnostic_not_original_pair",
                starts_at_frame=0, replaces_original=False)


def verify_first(runs, slots):
    source = runs/SOURCE
    original = inventory.checked(source, "development-plan.json")["slots"]
    verify_parent(source, original[1:])
    require(slots == original[:1] and slots[0]["slot_id"] == "dev05-offline-20261206-01__fixed_profile",
            "not the failed first fixed-profile slot")
    raw = read(runs/DEST/"batch-status.json")
    require(hashlib.sha256(raw).hexdigest() == NINE_TERMINAL, "nine-slot terminal receipt changed")
    report = json.loads(raw)
    plan = read(runs/DEST/"development-plan.json")
    require(hashlib.sha256(plan).hexdigest() == report["plan_sha256"] and
            json.loads(plan)["slots"] == original[1:], "changed nine-slot plan")
    require(report["followup"] == provenance() and report["status"] == "COMPLETED" and
            [r["slot_id"] for r in report["runs"]] == [s["slot_id"] for s in original[1:]] and
            all(r["status"] == "COMPLETED" and r["technical_review"]["technical_pass"] for r in report["runs"]),
            "expected the completed nine-slot supplement")


@dataclass(frozen=True)
class Supplement:
    version: str
    domain: bytes
    dest: str
    limits: dict
    cap: int
    positions: slice
    sources: tuple
    provenance: Callable
    verify: Callable


NINE = Supplement(VERSION, DOMAIN, DEST, LIMITS, BATCH_CAP, slice(1, None), (SOURCE,), provenance,
                  lambda runs, slots: verify_parent(runs/SOURCE, slots))
FIRST = Supplement("dev05_posthoc_first_fixed_v1", b"ResponsiveGPT/DEV05/posthoc-first-fixed/v1\0",
                   SOURCE + "_posthoc_first_fixed_v1",
                   dict(slots=1, parallel_slots=1, attempts=600, tokens=2_000_000, seconds=1800),
                   18_560_000_000, slice(0, 1), (SOURCE, DEST), first_provenance, verify_first)


def scope_for(plan):
    version = plan.get("execution", {}).get("version")
    return next((scope for scope in (NINE, FIRST) if scope.version == version), None)
