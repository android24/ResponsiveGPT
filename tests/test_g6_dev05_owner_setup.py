"""Exercise the real preparation tool and native money gate, without external transport."""
from concurrent.futures import ThreadPoolExecutor
import json
import time

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
import pytest

from responsivegpt.application.run_identity import RunDirectory
from responsivegpt.infrastructure.request_ledger import RequestLedger
from scripts import check_g6_dev05_native_routing_v2 as audit, provision_g6_dev05_money as setup
from tests import test_g6_native_spend_path as wire
from tests.test_g6_native_spend_path import peer


APPROVAL = b"not a valid authorization; test digest only"
PIN = setup.digest(APPROVAL)


@pytest.fixture(scope="module")
def template():
    rows = list(audit.inputs())
    return dict(scope=setup.routing.SCOPE, binding=rows[0][1], slots=[r[2] for r in rows])


@pytest.fixture
def batch(tmp_path, template):
    authority, signer = (Ed25519PrivateKey.generate() for _ in range(2))
    path = tmp_path / "development-plan.json"
    path.write_bytes(setup.encode(template))
    now = int(time.time())
    terms = dict(purpose="prepare_money_book_only_v1", plan_path=str(path), plan_sha256=setup.digest(path.read_bytes()),
                 enrollment_public_key=signer.public_key().public_bytes_raw().hex(), not_before=now-5, expires_at=now+60,
                 input_rate=1, output_rate=2, slot_cap=1000, unit_cap=2000, batch_cap=3000, covered_nano_usd=3000)
    return path, terms, authority, signer


def checked(batch, **changes):
    path, terms, auth, _ = batch
    raw = setup.encode(terms)
    args = dict(authority_key=auth.public_key().public_bytes_raw(), grant_sha256=setup.digest(raw))
    sig = auth.sign(setup.GRANT_DOMAIN + raw)
    return setup.OwnerSetup(path, raw, changes.pop("signature", sig), **{**args, **changes})


def owner(batch, sid, *, changed_method=False):
    path, terms, _, _ = batch
    plan = json.loads(path.read_bytes())
    slot = next(s for s in plan["slots"] if s["slot_id"] == sid)
    approval = path.with_name("authorization.json")
    if not approval.exists():
        approval.write_bytes(APPROVAL)
    cfg = setup.normalize_config(slot["public_execution"], binding=plan["binding"], plan_path=path,
                                 plan_sha256=terms["plan_sha256"], authorization_path=approval,
                                 authorization_sha256=setup.digest(approval.read_bytes()), slot_id=sid,
                                 scope=plan["scope"], slot=slot)
    if changed_method:
        cfg["reasoning_mode"] = "changed"
    folder = path.parent / "runs" / sid
    run = RunDirectory(folder, identity={"config":cfg, "study":"synthetic-only"})
    try:
        RequestLedger(folder/"requests.sqlite", run_id=run.run_id, identity_hash=run.identity_hash).close()
    finally:
        run.close()
    return cfg


def test_owner_to_native_both_roles(batch, tmp_path, monkeypatch, peer):
    first = checked(batch)
    trust = first.provision()
    assert not (tmp_path/"runs").exists()
    sid = next(iter(first.roster))
    cfg = owner(batch, sid)
    setup2 = checked(batch)  # Fresh operator process can reconstruct the exact signing bytes.
    msg = first.enrollment(sid, trust.policy_sha256, authorization_sha256=PIN)
    assert setup2.enrollment(sid, trust.policy_sha256, authorization_sha256=PIN, signature=batch[3].sign(msg)) == msg
    monkeypatch.setattr(wire, "cfg_for", lambda *_: cfg)
    for role in ("fast", "slow"):
        assert wire.call(tmp_path, trust, sid, role) == "ok"
    assert peer.call_count == 2 and wire.state(tmp_path) == (None, [(530,8), (530,8)])
    with pytest.raises(setup.MoneyHold):
        setup2.enrollment(sid, trust.policy_sha256, authorization_sha256=PIN)
    # A credible money book is still not execution authority.
    with pytest.raises(PermissionError, match="offline only"):
        setup.routing.reject_dispatch(setup.routing.SCOPE, json.loads(batch[0].read_bytes())["slots"][0])


@pytest.mark.parametrize("fault", ["key", "signature", "pin", "changed_plan", "wrong_path", "order", "binding",
                                   "context", "funds", "cap", "rate", "float", "expired", "future", "too_long", "scope"])
def test_fail_before_writes(batch, tmp_path, fault):
    path, g, _, signer = batch
    args = {}
    if fault == "key": args["authority_key"] = signer.public_key().public_bytes_raw()
    if fault == "signature": args["signature"] = signer.sign(b"foreign")
    if fault == "pin": args["grant_sha256"] = "0"*64
    if fault == "changed_plan": path.write_bytes(path.read_bytes()+b" ")
    if fault == "wrong_path": g["plan_path"] += ".bak"
    if fault in ("order", "binding", "context", "scope"):
        p = json.loads(path.read_bytes())
        if fault == "order": p["slots"].reverse()
        if fault == "scope": p["scope"] = "legacy"
        if fault == "binding": p["binding"]["chat_model"] = "other"
        if fault == "context": p["slots"][0]["public_execution"]["initial"]["gap_m"] += 1
        path.write_bytes(setup.encode(p))
        g["plan_sha256"] = setup.digest(path.read_bytes())
    if fault == "funds": g["covered_nano_usd"] -= 1
    if fault == "cap": g["unit_cap"] = 1
    if fault == "rate": g["output_rate"] = 0
    if fault == "float": g["input_rate"] = 1.5
    if fault == "expired": g.update(not_before=1, expires_at=2)
    if fault == "future": g["not_before"] = g["expires_at"]-1
    if fault == "too_long": g["expires_at"] = g["not_before"]+18001
    with pytest.raises(PermissionError):
        checked(batch, **args).provision()
    assert list(tmp_path.iterdir()) == [path]


def test_two_creators_and_partial_setup_never_reset(batch, tmp_path):
    op = checked(batch)
    def attempt(_):
        try: return op.provision()
        except (FileExistsError, setup.MoneyHold): return None
    with ThreadPoolExecutor(2) as pool:
        assert sum(bool(x) for x in pool.map(attempt, range(2))) == 1
    book = tmp_path / setup.money.BOOK
    before = book.read_bytes()
    (tmp_path / setup.money.POLICY).unlink()  # Simulate a missing policy after a crash.
    with pytest.raises(setup.MoneyHold, match="fresh"):
        op.provision()
    assert book.read_bytes() == before


@pytest.mark.parametrize("fault", ["wrong_policy", "changed_identity", "wrong_signer", "sibling", "journal",
                                   "grant_changed", "expired", "stopped", "partial", "cloned_book", "approval"])
def test_no_install_on_mismatch(batch, tmp_path, monkeypatch, fault):
    op = checked(batch)
    trust = op.provision()
    sid, other, *_ = op.roster
    owner(batch, sid)
    folder = tmp_path/"runs"/sid
    pin = trust.policy_sha256
    msg = op.enrollment(sid, pin, authorization_sha256=PIN)
    sig = batch[3].sign(msg)
    if fault == "wrong_policy": pin = "1"*64
    if fault == "changed_identity":
        path = folder/"run_identity.json"
        marker = json.loads(path.read_bytes())
        marker["identity"]["study"] += "changed"
        path.write_bytes(setup.encode(marker))
    if fault == "wrong_signer": sig = batch[2].sign(msg)
    if fault == "sibling":
        owner(batch, other)
        sig = batch[3].sign(op.enrollment(other, pin, authorization_sha256=PIN))
    if fault == "journal": (folder/"requests.sqlite").unlink()
    if fault == "approval": (tmp_path/"authorization.json").write_bytes(b"changed")
    if fault == "grant_changed":
        batch[1]["slot_cap"] -= 1
        op = checked(batch)
    if fault == "expired": monkeypatch.setattr(setup.time, "time", lambda: batch[1]["expires_at"])
    if fault == "stopped":
        with setup.closing(setup.sqlite3.connect(tmp_path/setup.money.BOOK)) as db:
            db.execute("UPDATE owner SET stop='hold'")
            db.commit()
    if fault == "partial": (folder/setup.receipt.RECEIPT).touch()
    if fault == "cloned_book":
        path = tmp_path/setup.money.BOOK
        path.rename(tmp_path/"original")
        path.write_bytes((tmp_path/"original").read_bytes())
    with pytest.raises(setup.MoneyHold):
        op.enrollment(sid, pin, authorization_sha256=PIN, signature=sig)
    assert not (folder/setup.receipt.SIGNATURE).exists()


def test_internally_consistent_foreign_method_not_signed(batch):
    op = checked(batch)
    trust = op.provision()
    sid = next(iter(op.roster))
    owner(batch, sid, changed_method=True)
    with pytest.raises(setup.MoneyHold, match="configuration"):
        op.enrollment(sid, trust.policy_sha256, authorization_sha256=PIN)


def test_ten_signed_owners_share_one_unchanged_book(batch, tmp_path, monkeypatch, peer):
    op = checked(batch)
    trust = op.provision()
    configs = {}
    monkeypatch.setattr(wire, "cfg_for", lambda _, sid: configs[sid])
    for sid in op.roster:
        configs[sid] = owner(batch, sid)
        msg = op.enrollment(sid, trust.policy_sha256, authorization_sha256=PIN)
        op.enrollment(sid, trust.policy_sha256, authorization_sha256=PIN, signature=batch[3].sign(msg))
        for role in ("fast", "slow"):
            assert wire.call(tmp_path, trust, sid, role) == "ok"
    with setup.closing(setup.sqlite3.connect(tmp_path/setup.money.BOOK)) as db:
        assert db.execute("SELECT COUNT(DISTINCT run_id) FROM enrollments").fetchone() == (10,)
        assert db.execute("SELECT COUNT(*), SUM(actual) FROM charges").fetchone() == (20, 160)
    assert peer.call_count == 20 and setup.digest((tmp_path/setup.money.POLICY).read_bytes()) == trust.policy_sha256


def test_operator_cli_binary_round_trip(batch, tmp_path, monkeypatch, capsysbinary):
    path, grant, authority, signer = batch
    raw = setup.encode(grant)
    grant_path, grant_sig, slot_sig = [tmp_path/f for f in ("grant", "grant.sig", "slot.sig")]
    grant_path.write_bytes(raw)
    grant_sig.write_bytes(authority.sign(setup.GRANT_DOMAIN + raw))
    def run(action, *extra):
        monkeypatch.setattr(setup.sys, "argv", ["tool", action, "--plan", str(path),
            "--grant", str(grant_path), "--grant-signature", str(grant_sig), "--grant-sha256", setup.digest(raw),
            "--authority-public-key", authority.public_key().public_bytes_raw().hex(), *extra])
        setup.main()
        return capsysbinary.readouterr().out
    assert b"no dispatch" in run("check") and not (tmp_path/setup.money.BOOK).exists()
    pin = run("provision").decode().strip()
    sid = next(iter(checked(batch).roster))
    owner(batch, sid)
    args = ("--policy-sha256", pin, "--slot", sid, "--authorization-sha256", PIN)
    payload = run("request", *args)
    assert payload.startswith(setup.receipt.DOMAIN) and not payload.endswith(b"\n")
    slot_sig.write_bytes(signer.sign(payload))
    assert run("install", *args, "--slot-signature", str(slot_sig)) == b""
    folder = tmp_path/"runs"/sid
    assert (folder/setup.receipt.RECEIPT).read_bytes() == payload[len(setup.receipt.DOMAIN):]
