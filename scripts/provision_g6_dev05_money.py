"""Owner-side DEV-05 money setup. No private key, target reader, SDK call or dispatch."""
import argparse
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import sys
import time
from uuid import uuid4

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from responsivegpt.application import g6_native_routing as routing, g6_native_spend as money
from responsivegpt.application import g6_dev05_followup as followup
from responsivegpt.application import g6_spend_receipt as receipt
from responsivegpt.application.call_identity import semantic_hash
from responsivegpt.application.g6_cloud_contract import normalize_config
from responsivegpt.application.g6_spend_receipt import MoneyHold, require
from responsivegpt.domain.preference_state import content_hash


GRANT_DOMAIN = b"ResponsiveGPT/DEV05/prepare-money-book/v1\x00"
FIELDS = {"purpose", "plan_path", "plan_sha256", "enrollment_public_key", "not_before", "expires_at",
          "input_rate", "output_rate", "slot_cap", "unit_cap", "batch_cap", "covered_nano_usd"}


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def encode(body):
    return json.dumps(body, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def check_signature(key, message, signature):
    try:
        Ed25519PublicKey.from_public_bytes(key).verify(signature, message)
    except (ValueError, InvalidSignature) as exc:
        raise MoneyHold("detached signature refused") from exc


def new_file(path, raw):
    with path.open("xb") as out:
        out.write(raw)
        out.flush()
        os.fsync(out.fileno())


def sync_dir(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


class OwnerSetup:
    """Use an independently supplied owner key and grant pin, not values from the research plan."""

    def __init__(self, plan_path, raw, signature, *, authority_key, grant_sha256):
        require(digest(raw) == grant_sha256, "grant pin mismatch")
        check_signature(authority_key, GRANT_DOMAIN + raw, signature)
        g = json.loads(raw)
        require(isinstance(g, dict) and set(g) == FIELDS and g["purpose"] == "prepare_money_book_only_v1",
                "not a book preparation grant")
        self.path = Path(plan_path)
        require(str(self.path) == g["plan_path"] and self.path.name == "development-plan.json", "foreign plan path")
        plan_bytes = receipt.read(self.path)
        require(digest(plan_bytes) == g["plan_sha256"], "foreign plan bytes")
        plan = json.loads(plan_bytes)
        require(plan["scope"] == routing.SCOPE and content_hash(plan["binding"]) == routing.MODEL_BINDING_SHA,
                "foreign scope or model binding")
        roster = [(u, a) for u in routing.UNITS for a in routing.ARMS]
        scope = followup.scope_for(plan)
        if scope:
            require(self.path.parent.name == scope.dest and
                    plan["execution"].get("followup") == scope.provenance() and
                    plan["execution"].get("limits") == scope.limits and
                    g["batch_cap"] <= scope.cap and
                    g["expires_at"]-g["not_before"] == scope.limits["seconds"],
                    "invalid follow-up scope or funding")
            roster = roster[scope.positions]
        require([(s["unit_id"], s["arm"]) for s in plan["slots"]] == roster, "wrong registered slot order")
        for slot in plan["slots"]:
            routing.select(plan["scope"], slot)
        require(all(money.positive(g[k]) for k in ("input_rate", "output_rate", "slot_cap", "unit_cap",
                                                    "batch_cap", "covered_nano_usd"))
                and g["input_rate"] <= g["output_rate"]
                and g["slot_cap"] <= g["unit_cap"] <= g["batch_cap"] <= g["covered_nano_usd"],
                "invalid rates, caps or attested funding")
        require(type(g["not_before"]) is int and type(g["expires_at"]) is int
                and 0 < g["expires_at"] - g["not_before"] <= 18000, "invalid grant window")
        self.g = g
        self.key = bytes.fromhex(g["enrollment_public_key"])
        require(len(self.key) == 32, "invalid enrollment key")
        self.batch = self.path.parent
        self.roster = {s["slot_id"]: s["unit_id"] for s in plan["slots"]}
        self.slots = {s["slot_id"]: s for s in plan["slots"]}
        self.binding = plan["binding"]
        self.base = dict(version="g6_dev05_native_money_v2", model=plan["binding"]["chat_model"],
                         plan_sha256=g["plan_sha256"], preparation_grant_sha256=grant_sha256,
                         enrollment_key_sha256=digest(self.key), slots=self.roster,
                         **{k:g[k] for k in ("input_rate", "output_rate", "slot_cap", "unit_cap", "batch_cap")})
        self.check_current()

    def check_current(self):
        require(self.g["not_before"] <= time.time() < self.g["expires_at"], "grant outside window")
        require(digest(receipt.read(self.path)) == self.g["plan_sha256"], "plan changed")

    def provision(self):
        self.check_current()
        book = self.batch / money.BOOK
        require(not any(os.path.lexists(self.batch / name) for name in
                        ("runs", money.POLICY, money.BOOK, *(money.BOOK+s for s in ("-wal", "-shm", "-journal")))),
                "not a fresh batch; do not reset or resume")
        # The exclusive book file is the claim. On any interruption leave it in place.
        new_file(book, b"")
        sync_dir(self.batch)
        st = book.stat()
        book_id = uuid4().hex
        data = encode(dict(self.base, book_id=book_id, local_book_file=[st.st_dev, st.st_ino]))
        with closing(sqlite3.connect(book.as_uri()+"?mode=rw", uri=True)) as db:
            db.execute("PRAGMA synchronous=FULL")
            db.executescript(money.SCHEMA)
            db.execute("INSERT INTO owner VALUES(?,?,NULL)", (digest(data), book_id))
            db.commit()
        new_file(self.batch / money.POLICY, data)
        sync_dir(self.batch)
        return receipt.ReceiptTrust(digest(data), self.key)

    def enrollment(self, sid, policy_sha256, *, authorization_sha256, signature=None):
        self.check_current()
        require(sid in self.roster, "unregistered slot")
        raw = receipt.read(self.batch / money.POLICY)
        require(digest(raw) == policy_sha256, "independent policy pin mismatch")
        policy = json.loads(raw)
        book = self.batch / money.BOOK
        require(book == book.resolve() and book.is_file(), "missing or redirected book")
        st = book.stat()
        require(policy == dict(self.base, local_book_file=[st.st_dev, st.st_ino], book_id=policy["book_id"]),
                "book or grant changed")
        with closing(sqlite3.connect(book.as_uri()+"?mode=ro", uri=True)) as db:
            require(db.execute("SELECT policy,book_id,stop FROM owner").fetchall() ==
                    [(policy_sha256, policy["book_id"], None)], "foreign or stopped book")
        folder = self.batch / "runs" / sid
        marker = json.loads(receipt.read(folder / "run_identity.json"))
        identity = marker["identity"]
        # Bind the recorded config, not just its slot label. Hashing this file does
        # not authorize execution: the launcher must separately validate approval.
        authorization = self.batch / "authorization.json"
        require(digest(receipt.read(authorization)) == authorization_sha256, "independent authorization pin mismatch")
        slot = self.slots[sid]
        expected = normalize_config(slot["public_execution"], binding=self.binding, plan_path=self.path,
                                    plan_sha256=self.g["plan_sha256"], authorization_path=authorization,
                                    authorization_sha256=authorization_sha256,
                                    slot_id=sid, scope=routing.SCOPE, slot=slot)
        require(marker["version"] == "run_identity_v1" and semantic_hash(identity) == marker["identity_hash"]
                and identity["config"] == expected, "foreign run or configuration")
        journal = folder / "requests.sqlite"
        require(journal == journal.resolve() and journal.is_file(), "missing or redirected native journal")
        with closing(sqlite3.connect(journal.as_uri()+"?mode=ro", uri=True)) as db:
            require(db.execute("SELECT run_id,identity_hash FROM owner").fetchall() ==
                    [(marker["run_id"], marker["identity_hash"])] and
                    db.execute("SELECT 1 FROM attempts LIMIT 1").fetchone() is None, "foreign or used journal")
        require(not any(os.path.lexists(folder/name) for name in (receipt.RECEIPT, receipt.SIGNATURE)),
                "enrollment already present or interrupted")
        body = encode(dict(version="g6_slot_enrollment_v2", plan_sha256=self.g["plan_sha256"],
                           policy_sha256=policy_sha256, slot_id=sid, unit_id=self.roster[sid],
                           arm=sid.split("__")[1], run_id=marker["run_id"], identity_hash=marker["identity_hash"],
                           book_id=policy["book_id"], not_before=self.g["not_before"], expires_at=self.g["expires_at"]))
        message = receipt.DOMAIN + body
        if signature is not None:
            check_signature(self.key, message, signature)
            self.check_current()
            new_file(folder / receipt.RECEIPT, body)
            new_file(folder / receipt.SIGNATURE, signature)
            sync_dir(folder)
        return message


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("check", "provision", "request", "install"))
    parser.add_argument("--plan", required=True, type=Path)
    parser.add_argument("--grant", required=True, type=Path)
    parser.add_argument("--grant-signature", required=True, type=Path)
    parser.add_argument("--authority-public-key", required=True, help="independently trusted Ed25519 key, hex")
    parser.add_argument("--grant-sha256", required=True)
    parser.add_argument("--policy-sha256")
    parser.add_argument("--authorization-sha256", help="independently pinned after book preparation")
    parser.add_argument("--slot")
    parser.add_argument("--slot-signature", type=Path)
    a = parser.parse_args()
    if (bool(a.slot) != (a.action in ("request", "install")) or bool(a.policy_sha256) != bool(a.slot)
            or bool(a.authorization_sha256) != bool(a.slot)
            or bool(a.slot_signature) != (a.action == "install")):
        parser.error("request/install require slot, policy and authorization pins; only install takes --slot-signature")
    setup = OwnerSetup(a.plan, a.grant.read_bytes(), a.grant_signature.read_bytes(),
                       authority_key=bytes.fromhex(a.authority_public_key), grant_sha256=a.grant_sha256)
    if a.action == "check":
        print("Funding grant and plan binding checked only; no dispatch.")
    elif a.action == "provision":
        print(setup.provision().policy_sha256)
    else:
        message = setup.enrollment(a.slot, a.policy_sha256, authorization_sha256=a.authorization_sha256,
                                   signature=a.slot_signature.read_bytes() if a.slot_signature else None)
        if a.action == "request":
            sys.stdout.buffer.write(message)


if __name__ == "__main__":
    main()
