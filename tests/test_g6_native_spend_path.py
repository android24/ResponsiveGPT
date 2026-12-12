"""No provider transport, real price, new unit or run manifest."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import hashlib
import json
import sqlite3
import time
from threading import Barrier, Event
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from uuid import uuid4

from responsivegpt.application import g6_cloud_runtime as runtime, g6_native_routing as route
from responsivegpt.application import g6_native_spend as money
from responsivegpt.application import g6_spend_receipt as receipts
from responsivegpt.application.run_identity import RunDirectory
from responsivegpt.infrastructure import llm_jiekou
from responsivegpt.infrastructure.request_ledger import RequestLedger
from scripts import g6_presend_transport as transport


SLOTS = ["fixture1__full", "fixture1__fixed_profile", "fixture2__full"]
MODEL = "gpt-5.2"
PLAN = hashlib.sha256(b"not-a-runnable-fixture-plan").hexdigest()
SIGNER = Ed25519PrivateKey.generate()  # Ephemeral test signer only.


def cfg_for(root, sid):
    return {"g6_binding": dict(slot_id=sid, plan_sha256=PLAN, plan_path=str(root/"no-plan"),
                               binding={"chat_model": MODEL})}


def sign(folder, body, key=SIGNER):
    raw = json.dumps(body, sort_keys=True).encode()
    (folder/receipts.RECEIPT).write_bytes(raw)
    (folder/receipts.SIGNATURE).write_bytes(key.sign(receipts.DOMAIN + raw))


def enroll(root, trust, sid):
    # Exercise the native ID generator after the batch policy is already final.
    folder = root/"runs"/sid
    owner = RunDirectory(folder, identity={"config":cfg_for(root, sid), "study":"synthetic"})
    try:
        unit, arm = sid.split("__")
        sign(folder, dict(version="g6_slot_enrollment_v2", plan_sha256=PLAN, policy_sha256=trust.policy_sha256,
                          unit_id=unit, slot_id=sid, arm=arm, run_id=owner.run_id, identity_hash=owner.identity_hash,
                          book_id=json.loads((root/money.POLICY).read_bytes())["book_id"],
                          not_before=int(time.time())-10, expires_at=int(time.time())+300))
    finally:
        owner.close()


def provision(root, *, initial_slots=None, **changes):
    roster = {s: s.split("__")[0] for s in SLOTS}
    book = root/money.BOOK
    book.touch(exist_ok=False)
    stat = book.stat()
    (root/"no-plan").write_bytes(b"not-a-runnable-fixture-plan")
    policy = dict(version="g6_dev05_native_money_v2", model=MODEL, plan_sha256=PLAN,
                  book_id=uuid4().hex, local_book_file=[stat.st_dev,stat.st_ino],
                  enrollment_key_sha256=hashlib.sha256(SIGNER.public_key().public_bytes_raw()).hexdigest(),
                  slots=roster, input_rate=1, output_rate=2, slot_cap=800, unit_cap=1200, batch_cap=1800)
    policy.update(changes)
    data = json.dumps(policy).encode()
    (root/money.POLICY).write_bytes(data)
    digest = hashlib.sha256(data).hexdigest()
    with closing(sqlite3.connect(root/money.BOOK)) as db:
        db.executescript(money.SCHEMA)
        db.execute("INSERT INTO owner VALUES(?,?,NULL)", (digest,policy["book_id"]))
        db.commit()
    trust = receipts.ReceiptTrust(digest, SIGNER.public_key().public_bytes_raw())
    for sid in SLOTS if initial_slots is None else initial_slots:
        enroll(root, trust, sid)
    return trust


def inputs(root, digest, sid, role):
    u, arm = sid.split("__")
    guard = Mock(deadline={"deadline_wall_s": 10.0})
    folder = root/"runs"/sid
    marker = json.loads((folder/"run_identity.json").read_bytes())
    ledger = RequestLedger(folder/"requests.sqlite", run_id=marker["run_id"],
                           identity_hash=marker["identity_hash"], fault=guard)
    slot = {"unit_id": u, "arm": arm, "slot_id": sid}
    return dict(scope=route.SCOPE, slot=slot, config=cfg_for(root,sid), role=role, ledger=ledger,
                receipt_trust=digest)


def state(root):
    with closing(sqlite3.connect(root/money.BOOK)) as db:
        return (db.execute("SELECT stop FROM owner").fetchone()[0],
                db.execute("SELECT reserved,actual FROM charges ORDER BY rowid").fetchall())


def response(usage):
    return SimpleNamespace(model=MODEL, usage=usage,
        choices=[SimpleNamespace(finish_reason="stop", message=SimpleNamespace(content="ok"))])


KNOWN = dict(prompt_tokens=4, completion_tokens=2, total_tokens=6)


@pytest.fixture
def peer(monkeypatch):
    client = Mock(base_url=transport.G6_BASE_URL, max_retries=0)
    client.with_options.return_value = client
    monkeypatch.setattr(llm_jiekou, "OpenAI", lambda **kw: client)
    monkeypatch.setattr(runtime, "direct_http_client", lambda _: Mock())
    monkeypatch.setattr(transport, "attach_to_fresh_client", lambda *_: None)
    client.chat.completions.create.return_value = response(KNOWN)
    return client.chat.completions.create


def call(root, digest, sid, role, *, context=None, text="x"):
    opts = inputs(root, digest, sid, role)
    with closing(opts["ledger"]):
        cls = route.NativeRoute(True, "pair", True, True, opts["slot"]["unit_id"], opts["slot"]["arm"]).model_type(role)
        model = runtime.build_role_chat(cls, **opts, api_key="synthetic-only", base_url=transport.G6_BASE_URL,
            primary_model=MODEL, fallback_model=None, max_retries=0, max_completion_tokens=8, cache_enabled=False)
        model._usage_context = context or ("reactive" if role == "fast" else "planning")
        return model._complete("x", text, MODEL)


@pytest.mark.parametrize("role,context", [("fast","reactive"), ("slow","planning"), ("slow","preference")])
def test_gate_precedes_sdk_and_settles(tmp_path, peer, role, context):
    pin = provision(tmp_path)
    def send(**kwargs):
        assert state(tmp_path) == (None, [(530,None)])
        return response(KNOWN)
    peer.side_effect = send
    assert call(tmp_path, pin, SLOTS[0], role, context=context) == "ok"
    assert state(tmp_path) == (None, [(530,8)])
    assert peer.call_count == 1


@pytest.mark.parametrize("failure", ["unknown", "missing_usage", "overrun"])
def test_ambiguous_or_overrun_stops_other_unit(tmp_path, peer, failure):
    pin = provision(tmp_path)
    if failure == "unknown":
        peer.side_effect = TimeoutError("fixture timeout")
    else:
        peer.return_value = response(None if failure == "missing_usage" else
                                     dict(prompt_tokens=510, completion_tokens=20, total_tokens=530))
    with pytest.raises(money.MoneyHold):
        call(tmp_path, pin, SLOTS[0], "slow")
    with pytest.raises(money.MoneyHold, match="halted"):
        call(tmp_path, pin, SLOTS[2], "fast")
    stop, charges = state(tmp_path)
    assert peer.call_count == 1 and stop
    assert charges == [(530, 550 if failure == "overrun" else None)]


@pytest.mark.parametrize("which", ["slot_cap","unit_cap","batch_cap"])
def test_racing_native_roles_share_all_caps(tmp_path, peer, which):
    caps = dict(slot_cap=600, unit_cap=1200, batch_cap=1800)
    if which == "unit_cap":
        caps["unit_cap"] = 600
    if which == "batch_cap":
        caps.update(unit_cap=600, batch_cap=600)
    pin = provision(tmp_path, **caps)
    inputs(tmp_path, pin, SLOTS[0], "fast")["ledger"].close()
    start, refused = Barrier(2), Event()
    def send(**kw):
        assert refused.wait(4)
        return response(KNOWN)
    peer.side_effect = send
    def worker(role, sid):
        start.wait(4)
        try:
            return call(tmp_path, pin, sid, role)
        except money.MoneyHold as e:
            refused.set()
            return str(e)
    other = SLOTS[["slot_cap","unit_cap","batch_cap"].index(which)]
    with ThreadPoolExecutor(2) as pool:
        a, b = pool.submit(worker, "fast", SLOTS[0]), pool.submit(worker, "slow", other)
        assert {a.result(), b.result()} == {"ok", which}
    assert state(tmp_path) == (which, [(530,8)]) and peer.call_count == 1


@pytest.mark.parametrize("case", ["missing_pin","modified_policy","wrong_plan","wrong_owner","missing_book",
                                   "missing_slot_cap","missing_unit_cap","missing_batch_cap","wrong_context"])
def test_unbound_request_never_reaches_peer(tmp_path, peer, case):
    changes = {case.removeprefix("missing_"): None} if case.endswith("_cap") else {}
    if case == "wrong_plan":
        changes["plan_sha256"] = "foreign"
    if case == "wrong_owner":
        changes["slots"] = {SLOTS[0]: ["fixture1", "foreign", "identity:"+SLOTS[0]]}
    pin = provision(tmp_path, **changes)
    if case == "modified_policy":
        (tmp_path/money.POLICY).write_bytes(b"{}")
    if case == "missing_book":
        (tmp_path/money.BOOK).rename(tmp_path/"detached")
    with pytest.raises((money.MoneyHold, sqlite3.OperationalError)):
        call(tmp_path, None if case == "missing_pin" else pin, SLOTS[0], "slow",
             context="reactive" if case == "wrong_context" else None)
    assert peer.call_count == 0


def test_orphaned_durable_hold_stops_next_slot(tmp_path, peer, monkeypatch):
    pin = provision(tmp_path)
    # Crash after reserve commit, before the SDK. No refund or restart.
    with monkeypatch.context() as patch:
        patch.setattr(RequestLedger, "dispatch", Mock(side_effect=RuntimeError("after hold commit")))
        with pytest.raises(RuntimeError):
            call(tmp_path, pin, SLOTS[0], "slow")
    with pytest.raises(money.MoneyHold, match="orphaned"):
        call(tmp_path, pin, SLOTS[1], "fast")
    assert state(tmp_path) == ("orphaned reservation", [(530,None)]) and peer.call_count == 0


def test_funded_roles_can_overlap_without_serializing_sdk(tmp_path, peer):
    pin = provision(tmp_path, slot_cap=1100)
    rendezvous = Barrier(2)
    def send(**kwargs):
        rendezvous.wait(4)
        return response(KNOWN)
    peer.side_effect = send
    with ThreadPoolExecutor(2) as pool:
        # Initialize the shared native schema before either connection attempts WAL setup.
        inputs(tmp_path, pin, SLOTS[0], "fast")["ledger"].close()
        calls = [pool.submit(call, tmp_path, pin, SLOTS[0], role) for role in ("fast", "slow")]
        assert [f.result() for f in calls] == ["ok", "ok"]
    assert state(tmp_path) == (None, [(530,8), (530,8)])


def test_missing_book_after_send_retains_native_receipt(tmp_path, peer):
    pin = provision(tmp_path)
    def send(**kwargs):
        (tmp_path/money.BOOK).rename(tmp_path/"detached")
        return response(KNOWN)
    peer.side_effect = send
    with pytest.raises(sqlite3.Error):
        call(tmp_path, pin, SLOTS[0], "fast")
    with closing(inputs(tmp_path, pin, SLOTS[0], "slow")["ledger"]) as ledger:
        assert ledger.db.execute("SELECT state,usage_status FROM attempts").fetchone()[:] == ("response_recorded","known")
    assert not (tmp_path/money.BOOK).exists()
    (tmp_path/"detached").rename(tmp_path/money.BOOK)
    with pytest.raises(money.MoneyHold, match="orphaned"):
        call(tmp_path, pin, SLOTS[2], "slow")
    assert peer.call_count == 1


def test_local_post_send_failure_is_not_an_unmetered_retry(tmp_path, peer, monkeypatch):
    pin = provision(tmp_path)
    monkeypatch.setattr(llm_jiekou, "raw_json", Mock(side_effect=ValueError("local encoder failed")))
    with pytest.raises(money.MoneyHold, match="unresolved"):
        call(tmp_path, pin, SLOTS[0], "fast")
    with pytest.raises(money.MoneyHold, match="halted"):
        call(tmp_path, pin, SLOTS[2], "slow")
    assert state(tmp_path) == ("unresolved native usage", [(530,None)])
    assert peer.call_count == 1
