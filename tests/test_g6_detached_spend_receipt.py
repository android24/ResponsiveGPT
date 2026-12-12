"""Admission order and refusal cases with ephemeral signers and the local SDK peer."""
from contextlib import closing
import json
import shutil
import sqlite3
from types import SimpleNamespace

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
import pytest

from tests import test_g6_native_spend_path as fixture
from tests.test_g6_native_spend_path import peer
from responsivegpt.application import g6_native_spend as money, g6_spend_receipt as receipts


def test_later_owner_is_not_an_input_to_policy_or_first_run(tmp_path, peer):
    a, b, _ = fixture.SLOTS
    trust = fixture.provision(tmp_path, initial_slots=[])
    policy = (tmp_path/money.POLICY).read_bytes()
    assert not (tmp_path/"runs").exists()
    fixture.enroll(tmp_path, trust, a)
    first_identity = (tmp_path/"runs"/a/"run_identity.json").read_bytes()
    assert trust.policy_sha256.encode() not in first_identity
    assert not (tmp_path/"runs"/b).exists()
    assert fixture.call(tmp_path, trust, a, "fast") == "ok"
    fixture.enroll(tmp_path, trust, b)
    assert fixture.call(tmp_path, trust, b, "slow") == "ok"
    assert (tmp_path/money.POLICY).read_bytes() == policy
    assert (tmp_path/"runs"/a/"run_identity.json").read_bytes() == first_identity
    with closing(sqlite3.connect(tmp_path/money.BOOK)) as db:
        owners = db.execute("SELECT slot,run_id FROM enrollments").fetchall()
    assert {s for s,_ in owners} == {a,b} and len({r for _,r in owners}) == peer.call_count == 2


@pytest.mark.parametrize("fault", ["unsigned", "foreign_key", "tampered_bytes", "foreign_run", "foreign_identity",
                                   "foreign_plan", "foreign_policy", "foreign_book", "foreign_slot", "foreign_arm",
                                   "foreign_unit", "replayed_pair", "expired", "future", "stale_anchor", "rekey"])
def test_untrusted_enrollment_never_reaches_sdk(tmp_path, peer, fault):
    trust = fixture.provision(tmp_path)
    sid, other, _ = fixture.SLOTS
    folder = tmp_path/"runs"/sid
    path = folder/receipts.RECEIPT
    body = json.loads(path.read_bytes())
    fields = dict(foreign_run="run_id", foreign_identity="identity_hash", foreign_plan="plan_sha256",
                  foreign_policy="policy_sha256", foreign_book="book_id", foreign_slot="slot_id",
                  foreign_arm="arm", foreign_unit="unit_id")
    if fault in fields:
        fixture.sign(folder, dict(body, **{fields[fault]:"wrong value"}))
    elif fault == "unsigned":
        (folder/receipts.SIGNATURE).unlink()
    elif fault == "foreign_key":
        fixture.sign(folder, body, Ed25519PrivateKey.generate())
    elif fault == "tampered_bytes":
        path.write_bytes(path.read_bytes()+b" ")
    elif fault == "replayed_pair":
        for name in (receipts.RECEIPT, receipts.SIGNATURE):
            shutil.copyfile(tmp_path/"runs"/other/name, folder/name)
    elif fault == "expired":
        fixture.sign(folder, dict(body, not_before=1, expires_at=2))
    elif fault == "future":
        fixture.sign(folder, dict(body, not_before=body["expires_at"], expires_at=body["expires_at"]+10))
    elif fault == "stale_anchor":
        trust = receipts.ReceiptTrust("f"*64, trust.public_key)
    elif fault == "rekey":
        other_key = Ed25519PrivateKey.generate()
        fixture.sign(folder, body, other_key)
        trust = receipts.ReceiptTrust(trust.policy_sha256, other_key.public_key().public_bytes_raw())
    with pytest.raises(money.MoneyHold):
        fixture.call(tmp_path, trust, sid, "fast")
    assert peer.call_count == 0 and fixture.state(tmp_path) == (None, [])


@pytest.mark.parametrize("fault", ["clock", "dropped_signature", "changed_plan", "changed_policy",
                                   "changed_marker", "deleted_enrollment", "cloned_book", "wrong_book_id"])
def test_revalidate_after_model_construction_before_first_send(tmp_path, peer, monkeypatch, fault):
    trust = fixture.provision(tmp_path)
    sid = fixture.SLOTS[0]
    folder = tmp_path/"runs"/sid
    book = tmp_path/money.BOOK
    original = money.MeteredChatLedger.dispatch
    def change(ledger, attempt):
        if fault == "clock":
            monkeypatch.setattr(receipts, "time", SimpleNamespace(time=lambda: ledger.enrollment.end))
        elif fault == "dropped_signature":
            (folder/receipts.SIGNATURE).unlink()
        elif fault in ("changed_plan", "changed_policy", "changed_marker"):
            path = {"changed_plan":tmp_path/"no-plan", "changed_policy":tmp_path/money.POLICY,
                    "changed_marker":folder/"run_identity.json"}[fault]
            path.write_bytes(path.read_bytes()+b" ")
        elif fault == "cloned_book":
            book.rename(tmp_path/"original.sqlite")
            shutil.copyfile(tmp_path/"original.sqlite", book)
        else:
            with closing(sqlite3.connect(book)) as db:
                db.execute("DELETE FROM enrollments" if fault == "deleted_enrollment" else "UPDATE owner SET book_id='other'")
                db.commit()
        return original(ledger, attempt)
    monkeypatch.setattr(money.MeteredChatLedger, "dispatch", change)
    with pytest.raises(money.MoneyHold):
        fixture.call(tmp_path, trust, sid, "slow")
    assert peer.call_count == 0 and fixture.state(tmp_path)[1] == []


def test_expiry_does_not_discard_an_already_sent_receipt(tmp_path, peer, monkeypatch):
    trust = fixture.provision(tmp_path)
    def send(**kwargs):
        monkeypatch.setattr(receipts, "time", SimpleNamespace(time=lambda: 10**12))
        return fixture.response(fixture.KNOWN)
    peer.side_effect = send
    assert fixture.call(tmp_path, trust, fixture.SLOTS[0], "slow") == "ok"
    with pytest.raises(money.MoneyHold, match="expired"):
        fixture.call(tmp_path, trust, fixture.SLOTS[0], "fast")
    assert fixture.state(tmp_path) == (None, [(530,8)]) and peer.call_count == 1


def test_no_silent_re_enrollment_of_the_same_slot(tmp_path, peer):
    trust = fixture.provision(tmp_path)
    sid = fixture.SLOTS[0]
    assert fixture.call(tmp_path, trust, sid, "fast") == "ok"
    folder = tmp_path/"runs"/sid
    body = json.loads((folder/receipts.RECEIPT).read_bytes())
    fixture.sign(folder, dict(body, expires_at=body["expires_at"]+60))
    with pytest.raises(money.MoneyHold, match="slot enrollment conflict"):
        fixture.call(tmp_path, trust, sid, "slow")
    assert peer.call_count == 1 and fixture.state(tmp_path)[1] == [(530,8)]


def test_inline_policy_cannot_be_a_fallback(tmp_path, peer, monkeypatch):
    trust = fixture.provision(tmp_path)
    original = fixture.cfg_for
    def legacy_cfg(root, sid):
        cfg = original(root, sid)
        cfg["g6_binding"]["money_policy_sha256"] = trust.policy_sha256
        return cfg
    monkeypatch.setattr(fixture, "cfg_for", legacy_cfg)
    with pytest.raises(money.MoneyHold, match="detached"):
        fixture.call(tmp_path, trust, fixture.SLOTS[0], "fast")
    assert peer.call_count == 0


def test_empty_rebuilt_book_at_same_inode_cannot_reset_spend(tmp_path, peer):
    trust = fixture.provision(tmp_path)
    a, b, _ = fixture.SLOTS
    assert fixture.call(tmp_path, trust, a, "fast") == "ok"
    with closing(sqlite3.connect(tmp_path/money.BOOK)) as db:
        db.execute("DELETE FROM charges")
        db.execute("DELETE FROM enrollments")
        db.commit()
    with pytest.raises(money.MoneyHold, match="missing native dispatch history"):
        fixture.call(tmp_path, trust, b, "slow")
    assert peer.call_count == 1
