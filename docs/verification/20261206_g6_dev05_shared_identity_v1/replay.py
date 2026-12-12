"""Verify the archived public evaluator signatures; never open an SDK or reconstruct a grant."""
import json
from pathlib import Path
import sys

from scripts import g6_dev05_shared_identity as match
from scripts.audit_g6_dev05_evaluator_handoff import guard

sys.addaudithook(guard)
packet = json.loads(Path(__file__).with_name("identity-witnesses.json").read_bytes())
rows = packet["witnesses"]
key = bytes.fromhex(packet["evaluator_key"])
catalog = match.ev.public_catalog()
assert packet["evaluator_pid"] != packet["owner_pid"]
assert [r["body"]["slot"] for r in rows] == list(catalog)
assert len({r["body"]["run_id"] for r in rows}) == len(rows) == 10
assert len({r["body"]["plan_sha256"] for r in rows}) == len({r["body"]["sdk_release_sha256"] for r in rows}) == 1
assert len({r["body"]["enrollment_sha256"] for r in rows}) == 10
for row in rows:
    body = row["body"]
    assert all(body[k]==v for k,v in catalog[body["slot"]].items())
    assert body["purpose"]=="verify_identity_only_no_dispatch" and body["evaluator_key"]==key.hex()
    assert body["verifier_sha256"]==match.owner.digest(Path(match.__file__).read_bytes())
    assert body["draw_sha256"]==match.ev.native.review.prepared.RECEIPT
    msg = match.DOMAIN + match.owner.encode(body)
    match.owner.check_signature(key,msg,bytes.fromhex(row["signature"]))
    assert row["verdict"]==dict(status="IDENTITY_MATCHED_NO_DISPATCH",dispatchable=False,slot=body["slot"],
                                run_id=body["run_id"],statement_sha256=match.owner.digest(msg))
print("Verified 10 public evaluator signatures, one shared plan and 10 distinct test runs; no dispatch.")
