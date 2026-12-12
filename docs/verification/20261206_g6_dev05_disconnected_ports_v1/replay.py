"""Replay public evidence only; no opening, peer workers, credentials or requests."""
import json
from pathlib import Path
import sys

from scripts import g6_dev05_disconnected_ports as p

sys.addaudithook(p.staging.guard)
root = Path(__file__).parent/"raw"
def read(name):
    return json.loads((root/(name+".json")).read_bytes())

w, report, marker = (read(n) for n in ("witness", "success", "run_identity"))
body = w["body"]
msg = p.match.DOMAIN+p.owner.encode(body)
p.owner.check_signature(bytes.fromhex(w["evaluator_key"]),msg,bytes.fromhex(w["signature"]))
assert body["evaluator_key"] == w["evaluator_key"] and body["slot"] == p.SID
assert all(body[k] == v for k,v in p.match.ev.public_catalog()[p.SID].items())
assert body["commitment"] != p.SUBSTITUTES[p.UNIT]
assert body["marker_sha256"] == p.owner.digest((root/"run_identity.json").read_bytes())
assert marker["run_id"] == report["run_id"] == body["run_id"]
assert p.match.semantic_hash(marker["identity"]) == marker["identity_hash"] == report["identity_hash"] == body["identity_hash"]
assert report["status"] == "VERIFIED_NO_DISPATCH" and report["dispatchable"] is False
assert report["identity_receipt"] == dict(status="IDENTITY_MATCHED_NO_DISPATCH", dispatchable=False,
    slot=p.SID, run_id=body["run_id"], statement_sha256=p.owner.digest(msg))
rows = report["ports"]
assert set(rows) == set(p.OPERATIONS) and {v["run"] for v in rows.values()} == {body["run_id"]}
assert len({v["pid"] for v in rows.values()} | {w["signer_pid"]}) == 4
assert report["supervisor_pid"] == rows["fast"]["pid"] and rows["evaluator"]["observed"] == {"open_disclosed_p1":"P1"}
samples = p._samples()
for role in ("fast","slow"):
    assert rows[role]["observed"] == {op:p.owner.digest(p.owner.encode(samples[p.SAMPLES[op]])) for op in p.OPERATIONS[role]}
for name in ("receipt_only","missing_slow","swapped_model_roles","model_as_evaluator","wrong_authority",
             "another_run","identity_as_permit","unexpected_evaluator_value","fast_error"):
    stop = read(name)
    assert stop["status"] == "STOP_NO_DISPATCH" and stop["dispatchable"] is False
    assert stop["failed_at"] == {"unexpected_evaluator_value":"evaluator","fast_error":"fast"}.get(name,"permissions")
    assert list(stop["ports"]) == (["evaluator"] if name=="fast_error" else [])
    assert "private diagnostic" not in json.dumps(stop)
print("Verified one signed native test identity, three no-send ports, seven pre-opening refusals and two partial-path stops.")
