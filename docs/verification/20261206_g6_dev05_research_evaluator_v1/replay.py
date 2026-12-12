"""Verify the retained synthetic evidence without replaying frames, opening targets, or sending."""
import json
from pathlib import Path
import sys

from scripts import g6_dev05_research_evaluator as ev
from scripts.audit_g6_dev05_evaluator_handoff import guard
from tests.test_g6_dev05_research_evaluator import SUBSTITUTE_COMMITMENTS, assert_private_absent

base = Path(__file__).resolve().parent
sys.addaudithook(guard)
read = lambda p: json.loads(p.read_bytes())
slots = ev.public_catalog()
assert list(slots.items()) == list(read(base / "public-catalog.json").items())
raw = read(base / "raw/receipts.json")
rows = raw["rows"]
assert [r["slot"] for r in rows] == list(slots) and len({r["record"]["body"]["run_id"] for r in rows}) == 10
assert raw["evaluator_pid"] != raw["verifier_pid"]
h = bytes.fromhex
msg = h(raw["delegate_message"])
assert msg.startswith(ev.DOMAIN + b"delegate\x00")
delegated = json.loads(msg.removeprefix(ev.DOMAIN + b"delegate\x00"))
fake = {sid: dict(row, commitment=SUBSTITUTE_COMMITMENTS[row["unit"]]) for sid, row in slots.items()}
assert delegated["roster"] == ev.owner.digest(ev.owner.encode(fake))
assert delegated["verifier"] == ev.owner.digest(Path(ev.__file__).read_bytes())
assert delegated["evaluator"] == ev.owner.digest(Path(ev.feedback_evaluator.__file__).read_bytes())
for row in rows:
    sid = row["slot"]
    record = row["record"]
    body = record["body"]
    assert all(body[k] == v for k, v in fake[sid].items())
    assert body["purpose"] == "verify_research_evaluator_no_dispatch" and body["program"] == "P1"
    assert body["commitment"] != slots[sid]["commitment"] and record["evaluator_key"] == delegated["evaluator_key"]
    assert body["delegation"] == ev.owner.digest(msg) and body["plan"] == delegated["plan"]
    assert body["draw"] == delegated["draw"] == ev.native.review.prepared.RECEIPT
    ev.owner.check_signature(h(raw["authority_key"]), msg, h(record["delegation_signature"]))
    ev.owner.check_signature(h(record["evaluator_key"]), ev._message(body), h(record["signature"]))
    payloads = read(base / "raw" / (sid + ".json"))
    assert set(payloads) == {"fast", "slow", "planning"}
    assert row["prompt_sha256"] == {k:ev.owner.digest(ev.owner.encode(v)) for k,v in payloads.items()}
    assert_private_absent(ev.owner.encode(payloads))
    assert row["feedback_direction"] == (1 if body["unit"] == list(ev.owner.routing.UNITS)[0] else -1)
print("Verified: 10 substitute-only receipts; 30 prepared payloads; no study execution.")
