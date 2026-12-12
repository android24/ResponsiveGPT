"""Read-only review of the two named terminal receipts; run from the repo root."""
from collections import Counter
from contextlib import closing
import gzip
import hashlib
import json
import math
from pathlib import Path
import sqlite3
from statistics import mean, stdev

from scripts.audit_g6_dev04_criteria import safety
from scripts.g6_dev05_frame_evaluation import owner
from scripts.g6_dev05_isolated_loop import reconcile
from responsivegpt.application.g6_dev05_live import OPEN_DOMAIN
from responsivegpt.domain.preference_state import content_hash
from responsivegpt.infrastructure.execution_store import unpack_body


def read(p):
    return json.loads(p.read_bytes())


def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def database(path):
    return closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True))


def audit():
    parent = Path.cwd() / "runs/g6_dev05_fb4efeb1_01"
    child = parent.with_name(parent.name + "_untouched_nine_v1")
    inventory = Path("docs/plans/20261212_g6_dev05_unstarted_nine/slots.json")
    batch = read(child / "batch-status.json")
    old = read(parent / "batch-status.json")
    grant = read(child / "authorization.json")
    policy = read(child / "dev05-money-policy.json")
    assert sha(child / "batch-status.json") == "6f36c6720bf041e85dea1b67fe87ae542db2bea01b5bca687256e944e8311678"
    assert sha(parent / "batch-status.json") == batch["followup"]["source_terminal_sha256"]
    assert sha(inventory) == batch["followup"]["inventory_sha256"]
    assert sha(child / "development-plan.json") == batch["plan_sha256"] == grant["plan_sha256"]
    assert sha(child / "authorization.json") == batch["authorization_sha256"]
    assert sha(child / "dev05-money-policy.json") == grant["policy_sha256"]
    slots = [s["slot_id"] for s in read(inventory)["slots"]]
    assert slots == [s["slot_id"] for s in batch["runs"]] == [s["slot_id"] for s in old["runs"][1:]]
    assert old["status"] == "STOPPED" and batch["status"] == "COMPLETED"

    failed = old["runs"][0]
    root = parent / "runs" / failed["slot_id"]
    with database(root / "execution.sqlite") as db:
        partial = []
        for i, raw, digest in db.execute("SELECT frame_id,body,body_hash FROM phases WHERE phase='outcome' ORDER BY frame_id"):
            row = unpack_body(raw)
            assert i == len(partial) and content_hash(row) == digest
            partial.append(dict(source_frame=i, **row))
    old_safety = safety(partial, read(root / "config.json")["users"][0])
    with database(parent / "dev05-money.sqlite") as db:
        assert db.execute("SELECT sum(actual),sum(CASE WHEN actual IS NULL THEN reserved ELSE 0 END),count(*)-count(actual) FROM charges").fetchone() == (
            failed["metered_nano_usd"], failed["reserved_nano_usd"], failed["unsettled"])

    records, scores, accounting = {}, {}, Counter()
    for s in batch["runs"]:
        sid = s["slot_id"]
        unit, arm = sid.split("__")
        root = child / "runs" / sid
        opening = read(root / "live-evaluator.claim")
        owner.check_signature(bytes.fromhex(grant["evaluator_public_key"]), OPEN_DOMAIN + owner.encode(opening),
                              (root / "live-evaluator.sig").read_bytes())
        assert opening["slot"] == sid and opening["run_id"] == s["run_id"]
        private = child / "evaluator-private" / s["run_id"]
        summary = reconcile(root, private, opening, bytes.fromhex(opening["channel_key"]))
        assert summary["export_digest"] == s["export_sha256"] == sha(private / "frozen.json")
        assert s["status"] == "COMPLETED" and s["technical_review"]["technical_pass"]
        assert all(s["technical_review"]["checks"].values()) and s["source_frames"] == 900
        assert s["frozen_checks"] == summary["frozen_checks"] == 300
        capsule = read(root / "freeze-capsule.json")
        assert capsule["writer_token_revoked"] and capsule["source_frame"] == 600
        assert sha(root / "preferences.sqlite") == capsule["preference_store_sha256"]
        with gzip.open(root / "trajectory.jsonl.gz", "rt") as stream:
            trace = list(map(json.loads, stream))
        physical = safety(trace, opening["user"])
        score = read(private / "frozen.json")["body"]["score"]
        loss = score["preference_loss"]
        windows = [w["preference_loss"] for w in score["windows"]]
        assert score["status"] == "observed" and score["identification_interval"] == [loss, loss]
        assert all(w["status"] == "observed" and not w["integrity_errors"] for w in score["windows"])
        assert math.isclose(mean(windows), loss)
        scores.setdefault(unit, {})[arm] = loss
        versions = [r["execution"]["effective_snapshot"]["profile_version"] for r in trace]
        assert all(v == capsule["state"]["version"] for v in versions[600:])
        usd, tokens = {}, 0
        with database(root / "requests.sqlite") as db:
            for aid, state, status, raw in db.execute("SELECT attempt_id,state,usage_status,usage FROM attempts WHERE model=?", (policy["model"],)):
                assert (state, status) == ("parsed", "known")
                usage = json.loads(raw)
                inp, total = usage["prompt_tokens"], usage["total_tokens"]
                usd[aid] = inp * policy["input_rate"] + (total - inp) * policy["output_rate"]
                tokens += total
            local = db.execute("SELECT count(*) FROM attempts WHERE model='nomic-embed-text' AND state='parsed'").fetchone()[0]
        with database(child / "dev05-money.sqlite") as db:
            assert usd == dict(db.execute("SELECT attempt,actual FROM charges WHERE slot=?", (sid,)))
        assert len(usd) == s["chat_attempts"] and tokens == s["cost"]["cloud_known_tokens"]
        assert local + len(usd) == s["cost"]["attempts"] and sum(usd.values()) == s["metered_nano_usd"]
        assert s["reserved_nano_usd"] == s["unsettled"] == 0
        sends = s["technical_review"]["sdk_sends"]
        accounting.update(dict(**sends, local=local, tokens=tokens, nano_usd=sum(usd.values()),
                               local_reserved_tokens=s["cost"]["local_reserved_tokens"]))
        records[sid] = dict(windows=windows, loss=loss, safety=physical, export_sha256=s["export_sha256"],
                            feedback=len(capsule["feedback_ids"]), profile_versions=sorted(set(versions)),
                            frozen_profile=capsule["state"]["values"] if arm == "full" else None)
    contrasts = {}
    for arm in ("fixed_profile", "full_history_direct", "transparent_update", "respond_pattern_plus_transparent"):
        ds = [a["full"] - a[arm] if arm in a else None for a in scores.values()]
        observed = [d for d in ds if d is not None]
        contrasts[arm] = dict(points=ds, observed_mean=mean(observed),
                              sample_sd=stdev(observed) if len(observed) == 2 else None)
    return dict(parent_partial=old_safety, parent_cost=failed["cost"], child=records, contrasts=contrasts,
                child_usage=dict(accounting), child_elapsed_s=batch["elapsed_s"])


if __name__ == "__main__":
    print(json.dumps(audit(), indent=2, allow_nan=False))
