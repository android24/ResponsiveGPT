"""Exercise supervision over the actual SDK/HTTP stack without a network or real targets."""
from contextlib import ExitStack, closing, contextmanager, nullcontext
from functools import partial
import json
import os
from pathlib import Path
import sqlite3
import sys
from unittest.mock import patch

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
import httpx
import pytest

from responsivegpt.interface import g6_dev05_batch as batch_api
from scripts import g6_presend_transport as transport
from scripts.prepare_g6_holdout import target_fingerprint
from tests.test_g6_dev05_live import (batch, template, fixture_clients, live, local_boundary,
                                     no_network, owner, prepare, rt, sdk, GOAL)
from tests.test_g6_presend_transport import ADDR


GOALS = dict(zip(owner.routing.UNITS, (GOAL,dict(GOAL,following_margin_s=2.2)),strict=True))


@contextmanager
def boundary(a):
    with local_boundary(a):
        catalog = live.public_catalog()
        for row in catalog.values():
            row["commitment"] = target_fingerprint(GOALS[row["unit"]])
        yield


class Socket:
    def __init__(self, reply, *args):
        self.request = bytearray()
        self.reply = reply

    def connect(self, address):
        assert address == ADDR[0][-1]

    def settimeout(self, *args): pass
    def setsockopt(self, *args): pass
    def close(self): pass

    def send(self, chunk):
        self.request.extend(chunk)
        return len(chunk)

    def recv(self, size):
        head, payload = bytes(self.request).split(b"\r\n\r\n",1)
        assert head.startswith(b"POST /openai/chat/completions HTTP/1.1")
        req = httpx.Request("POST",rt.G6_BASE_URL+"/chat/completions",content=payload)
        body = self.reply(None,req).content
        return (b"HTTP/1.1 200 OK\r\nConnection: close\r\nContent-Type: application/json\r\nContent-Length: "
                + str(len(body)).encode() + b"\r\n\r\n" + body)


@contextmanager
def clients(root,cfg,a):
    http = httpx.HTTPTransport.handle_request
    with fixture_clients(root,cfg), boundary(a), ExitStack() as stack:
        wire = partial(Socket,httpx.HTTPTransport.handle_request)
        stack.enter_context(patch.object(httpx.HTTPTransport,"handle_request",http))
        stack.enter_context(patch.object(transport,"BoundedResolver",lambda:lambda *_:ADDR))
        stack.enter_context(patch.object(transport,"PreSendBackend",partial(transport.PreSendBackend,socket_factory=wire)))
        stack.enter_context(patch.object(transport.SyncStream,"start_tls",lambda stream,**kwargs:stream))
        yield


def slow(pipe, root, run, identity, cfg, fault_spec=None, *, sdk_release):
    sys.addaudithook(no_network)
    with clients(Path(root),cfg,sdk_release.anchors):
        rt.slow_worker(pipe,root,run,identity,cfg,fault_spec,sdk_release=sdk_release)


class Slow(rt.G6SlowProcess):
    entry = staticmethod(slow)


def pupil(a, key, sid, *args):
    sys.addaudithook(no_network)
    with boundary(a):
        setup, _, _ = sdk.checked_manifest(a,live_key=key)
        cfg = sdk.config_for(setup,setup.slots[sid],a)
        with clients(setup.batch/"runs"/sid,cfg,a), patch.object(rt,"G6SlowProcess",Slow):
            batch_api._learner(a,key,sid,*args)


def peer(access, root, *args):
    sys.addaudithook(no_network)
    folder = access.anchors.plan.parent/"test-only"
    receipt = owner.digest((folder/"receipt.json").read_bytes())
    with boundary(access.anchors), patch.object(live.draw,"BASE",folder), patch.object(live.draw,"RECEIPT",receipt):
        batch_api._evaluator(access,root,*args)


def supervisor(a,key,pipe):
    sys.addaudithook(no_network)
    guard = dict(caffeinate_pid=os.getpid(),assertions=["PreventSystemSleep","PreventUserIdleSystemSleep"],
                 initial_sleep_offset_s=0,initial_power=dict(source="AC Power",battery_percent=80,minimum_battery_percent=20))
    with boundary(a), patch.object(batch_api,"_learner",pupil), patch.object(batch_api,"_evaluator",peer), \
            patch.object(batch_api.native,"hold_awake",lambda:nullcontext(guard)), \
            patch.object(batch_api.native,"verify_awake",sdk.verify_awake), \
            patch.object(batch_api.native,"check_readiness",lambda _:None), pipe:
        batch_api.supervise(a,key,pipe)


def test_serial_ten_slots(batch, tmp_path, record_property):
    signer = Ed25519PrivateKey.generate()
    setup,a = prepare(batch,signer.public_key().public_bytes_raw())
    folder = tmp_path/"test-only"
    (folder/"owner").mkdir(parents=True)
    raw = owner.encode(GOALS)
    (folder/"owner/hidden-targets.json").write_bytes(raw)
    (folder/"receipt.json").write_bytes(owner.encode(dict(package_sha256={"owner/hidden-targets.json":owner.digest(raw)})))
    with boundary(a), patch.object(batch_api,"_supervisor_entry",supervisor):
        report = batch_api.run_with_owner(a,batch[3],signer)
        with pytest.raises(PermissionError,match="used batch"):
            batch_api.run_with_owner(a,batch[3],signer)
    rows = report["runs"]
    assert len(rows) == 10 and [r["slot"] for r in rows] == list(setup.roster)
    assert len({r["run_id"] for r in rows}) == 10
    assert all(r["source_frames"] == 900 and r["frozen_checks"] == 300 and
               r["technical_review"]["technical_pass"] and not r["formal_result"] for r in rows)
    for r in rows:
        cost = r["cost"]
        assert cost["cloud_known_tokens"] == 10*r["chat_attempts"]
        assert cost["local_known_tokens"] + cost["cloud_known_tokens"] == cost["known_tokens"]
        assert cost["cloud_reserved_tokens"] == r["unsettled"] == r["reserved_nano_usd"] == 0
    assert all(x["started_wall_s"]+x["elapsed_s"] <= y["started_wall_s"] for x,y in zip(rows,rows[1:]))
    with closing(sqlite3.connect(tmp_path/owner.money.BOOK)) as db:
        assert db.execute("SELECT count(*) FROM enrollments").fetchone() == (10,)
        assert db.execute("SELECT count(*) FROM sdk_roles").fetchone() == (20,)
        assert db.execute("SELECT count(*) FROM charges WHERE actual IS NULL").fetchone() == (0,)
    for r in rows:
        record_property(r["slot"],json.dumps(r,sort_keys=True))
