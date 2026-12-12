"""Replay the two public staging decisions; does not use enrollment or signing credentials."""
import json
from pathlib import Path
import sys

from scripts import g6_dev05_identity_supervisor as stage

sys.addaudithook(stage.guard)
identity, owner = stage.identity, stage.owner
catalog = identity.ev.public_catalog()
sid = next(iter(catalog))
for case in ("matched", "wrong_run"):
    folder = Path(__file__).parent/"raw"/case
    marker_bytes = (folder/"run_identity.json").read_bytes()
    marker = json.loads(marker_bytes)
    ready, status, evidence = (json.loads((folder/name).read_bytes()) for name in
                               ("ready.json", "status.json", "public-proof.json"))
    body = evidence["body"]
    key, signature = bytes.fromhex(evidence["evaluator_key"]), bytes.fromhex(evidence["signature"])
    assert body["evaluator_key"] == key.hex() and evidence["pid"] != status["supervisor_pid"]
    assert body["schema"] == "dev05_public_run_identity_v1" and body["purpose"] == "verify_identity_only_no_dispatch"
    assert all(body[k] == v for k, v in catalog[sid].items())
    assert body["verifier_sha256"] == owner.digest(Path(identity.__file__).read_bytes())
    assert body["draw_sha256"] == identity.ev.native.review.prepared.RECEIPT
    assert body["marker_sha256"] == owner.digest(marker_bytes)
    assert identity.semantic_hash(marker["identity"]) == marker["identity_hash"] == body["identity_hash"]
    assert status["schema"] == stage.MODE and status["dispatchable"] is False
    assert status["plan_sha256"] == body["plan_sha256"]
    run = marker["run_id"]
    assert ready == dict(mode=stage.MODE, plan_sha256=status["plan_sha256"], slot=sid,
                         run_id=run, identity_hash=marker["identity_hash"])
    row, *later = status["rows"]
    assert [r["slot"] for r in status["rows"]] == list(catalog) and len(later) == 9
    assert row["run_id"] == run and row["identity_hash"] == marker["identity_hash"]
    signed = identity.DOMAIN + owner.encode(body)
    owner.check_signature(key, signed, signature)
    if case == "matched":
        assert body["run_id"] == run and status["status"] == "PREPARATION_COMPLETE_NO_DISPATCH"
        assert row["status"] == "IDENTITY_MATCHED_NO_DISPATCH"
        assert row["receipt"] == dict(status=row["status"], slot=sid, run_id=run,
                                      dispatchable=False, statement_sha256=owner.digest(signed))
        assert all(r["status"] == "NOT_STAGED_SCOPE" for r in later)
    else:
        assert body["run_id"] != run and status["status"] == "BATCH_STOP_NO_DISPATCH"
        assert (row["status"], row["reason"], row["failure_stage"]) == ("FAILED", "SIGNATURE_REJECTED", "verify_shared_identity")
        assert "receipt" not in row and all(r["status"] == "NOT_STARTED_BATCH_STOP" for r in later)
        try:
            owner.check_signature(key, identity.DOMAIN + owner.encode(dict(body, run_id=run)), signature)
        except PermissionError:
            pass
        else:
            raise AssertionError("wrong-run signature accepted for actual run")
print("Verified matched receipt and signed wrong-run rejection; neither batch dispatched a slot.")
