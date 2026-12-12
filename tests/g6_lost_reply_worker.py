"""Fixed fault injection at the local HTTP boundary, inside the native owned slot child."""
import json
import os
from contextlib import closing
from pathlib import Path
import socket
import sys
from unittest.mock import patch

import httpx


def exercise(kit):
    from scripts import g6_dev05_disconnected_ports as ports
    from scripts.g6_dev05_sdk_supervisor import connection
    from tests.test_g6_sdk_release import components, local_http, append_json_record
    root, run, cfg, access = kit
    a = access.anchors
    owner, match = ports.owner, ports.match
    refs = match.SDKReferences(*(owner.receipt.read(p) for p in (a.plan.with_name("authorization.json"),
        a.plan.with_name(owner.money.POLICY),root/owner.receipt.RECEIPT,root/owner.receipt.SIGNATURE)))
    record = json.loads(owner.receipt.read(a.plan.with_name("test-fast-proof.json")))
    key = bytes.fromhex(record["key"])
    msg = match.evaluator_message(a,root,refs,evaluator_key=key)
    verdict = match.verify_shared_identity(a,run,refs,evaluator_key=key,evaluator_signature=bytes.fromhex(record["proof"]))
    peer = ports.Peer(root,msg,a.authority_key,bytes.fromhex(record["permit"]),ports.staging.handoff.wall_seconds()+30)
    prepared = ports.format_only(peer,"fast")["reactive"]
    wire = ports._samples()["fast"]
    def lose_reply(transport, request):
        # Observe committed rows from separate connections at exactly the would-be HTTP send.
        with connection(a.plan.with_name(owner.money.BOOK)) as book, connection(root/"requests.sqlite") as log:
            [(attempt,reserved,actual)] = book.execute("SELECT attempt,reserved,actual FROM charges").fetchall()
            [(state,tokens)] = log.execute("SELECT state,reservation FROM attempts WHERE attempt_id=?",(attempt,)).fetchall()
        assert actual is None and reserved>0 and state=="dispatch_started"
        assert request.method=="POST" and owner.digest(owner.encode(json.loads(request.content))) == prepared
        append_json_record(root/"local-receiver.jsonl", dict(pid=os.getpid(),run_id=run.run_id,
            identity_hash=run.identity_hash,identity_receipt=verdict,wire_sha256=prepared,attempt_id=attempt,
            reserved_test_nano_usd=reserved,actual_test_nano_usd=actual,reserved_tokens=tokens,state=state))
        raise httpx.ReadTimeout("injected local response loss",request=request)
    with local_http(root,cfg), patch.object(httpx.HTTPTransport,"handle_request",lose_reply):
        model,_,_,ledger,_ = components(kit)
        with closing(ledger), closing(model.client), model.usage_context("reactive"):
            model._complete("","",wire["model"],messages=wire["messages"],max_completion_tokens=wire["max_completion_tokens"])
    raise AssertionError("ambiguous request returned success")


if __name__=="__main__":
    from scripts.audit_g6_dev05_evaluator_handoff import guard
    sys.addaudithook(lambda e,a: None if e=="socket.__new__" and a[1]==socket.AF_UNIX else guard(e,a))
    from scripts.g6_dev05_sdk_supervisor import stage_probe
    packet, digest, sid = sys.argv[1:]
    stage_probe(Path(packet),digest,sid,exercise)
