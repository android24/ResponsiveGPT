"""Offline-only synthetic DEV-05 money book. No send, retry, authorization or recovery API."""
from contextlib import closing, contextmanager
from dataclasses import asdict, dataclass
import hashlib
import json
from pathlib import Path
import sqlite3
from uuid import uuid4

from responsivegpt.application.call_identity import semantic_hash
from responsivegpt.application.g6_native_routing import ARMS, UNITS, VERSION as ROUTE
from responsivegpt.infrastructure.request_ledger import RequestLedger, normalize_usage


VERSION = "g6_dev05_synthetic_spend_v1"
MODEL = "synthetic-chat-v1"
I64_MAX = (1 << 63) - 1


def positive(n):
    return type(n) is int and 0 < n <= I64_MAX


@dataclass(frozen=True)
class Terms:
    """Integer synthetic nano-USD per token and caps; never a real provider tariff."""
    input_rate: int
    output_rate: int
    slot_cap: int
    unit_cap: int
    pilot_cap: int

    def __post_init__(self):
        if (not all(positive(n) for n in asdict(self).values())
                or self.input_rate > self.output_rate
                or not self.slot_cap <= self.unit_cap <= self.pilot_cap):
            raise ValueError("invalid synthetic tariff or caps")

    @property
    def digest(self):
        return semantic_hash(dict(version=VERSION, model=MODEL, route=ROUTE, units=dict(UNITS),
                                  arms=ARMS, currency="synthetic_nano_USD", **asdict(self)))

    def cost(self, total, output):
        return self.input_rate * (total - output) + self.output_rate * output


class SpendHold(RuntimeError):
    pass


class Book:
    def __init__(self, root, terms, *, create=False):
        if type(terms) is not Terms:
            raise ValueError("explicit synthetic tariff and all three caps required")
        self.root, self.terms = Path(root).resolve(), terms
        self.path = self.root / "dev05-fixture-money.sqlite"
        if create:
            self.path.touch(mode=0o600, exist_ok=False)
            with self.transaction() as db:
                db.execute("CREATE TABLE owner(book TEXT NOT NULL, terms TEXT NOT NULL, stop TEXT)")
                db.execute("INSERT INTO owner VALUES(?,?,NULL)", (uuid4().hex, terms.digest))
                db.execute("""CREATE TABLE holds(attempt TEXT PRIMARY KEY, unit TEXT NOT NULL, arm TEXT NOT NULL,
                    role TEXT NOT NULL, logical_key TEXT NOT NULL, envelope TEXT NOT NULL, reserved INTEGER NOT NULL,
                    actual INTEGER, receipt TEXT, UNIQUE(unit,arm,logical_key))""")
        with self.transaction() as db:
            self.book_id = self.owner(db)["book"]

    @contextmanager
    def transaction(self):
        with closing(sqlite3.connect(self.path.as_uri()+"?mode=rw", uri=True, timeout=5,
                                     isolation_level=None)) as db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA synchronous=FULL")
            db.execute("BEGIN IMMEDIATE")
            try:
                yield db
            except SpendHold:
                db.commit()  # Persist the first stop and any known overrun before returning failure.
                raise
            else:
                db.commit()
            # Any other exception closes the connection and rolls the transaction back.

    def owner(self, db):
        rows = db.execute("SELECT * FROM owner").fetchall()
        if (len(rows) != 1 or rows[0]["terms"] != self.terms.digest
                or rows[0]["book"] != getattr(self, "book_id", rows[0]["book"])):
            raise ValueError("book owner or synthetic terms changed")
        return rows[0]

    @staticmethod
    def stop(db, reason):
        db.execute("UPDATE owner SET stop=COALESCE(stop,?)", (reason,))
        raise SpendHold(reason)

    def slot_owner(self, unit, arm):
        if unit not in UNITS or arm not in ARMS:
            raise ValueError("unregistered fixture unit or arm")
        return dict(run_id=f"{VERSION}:{unit}:{arm}",
                    identity_hash=semantic_hash([self.book_id, self.terms.digest, unit, arm]))

    def fixture_ledger(self, unit, arm):
        owner = self.slot_owner(unit, arm)
        return RequestLedger(self.root / f"{unit}__{arm}.sqlite", **owner)

    def identity(self, ledger, key, role):
        if role not in ("fast", "slow") or not isinstance(key, str) or not key:
            raise ValueError("invalid role or request key")
        return dict(owner=ledger.identity_hash, key=key, role=role)

    def _request(self, ledger, unit, arm, role, key):
        owner = self.slot_owner(unit, arm)
        if ((ledger.run_id, ledger.identity_hash) != (owner["run_id"], owner["identity_hash"])
                or ledger.path != self.root / f"{unit}__{arm}.sqlite"):
            raise ValueError("wrong native slot ledger")
        row = ledger.get(key)
        if (not row or row["model"] != MODEL
                or row["identity"] != semantic_hash(self.identity(ledger, key, role))):
            raise ValueError("unknown synthetic request, role or model")
        request = json.loads(row["request"])
        limit = request["max_completion_tokens"]
        if (request.get("model") != MODEL or not positive(row["reservation"]) or not positive(limit)
                or limit > min(2048, row["reservation"])):
            raise ValueError("invalid token envelope")
        envelope = semantic_hash([row["request"], row["reservation"], row["identity"], row["model"]])
        return row, limit, envelope

    def bound_request(self, db, ledger, unit, arm, role, key):
        try:
            return self._request(ledger, unit, arm, role, key)
        except (KeyError, TypeError, ValueError, sqlite3.Error):
            self.stop(db, "invalid_native_request")

    def check_open(self, db):
        # The worker may have died after persisting a native outcome but before money reconciliation.
        pending_known = False
        for hold in db.execute("SELECT attempt,unit,arm FROM holds WHERE actual IS NULL"):
            unit, arm = hold["unit"], hold["arm"]
            path = self.root / f"{unit}__{arm}.sqlite"
            owner = self.slot_owner(unit, arm)
            try:
                with closing(sqlite3.connect(path.as_uri()+"?mode=ro", uri=True, timeout=5)) as native:
                    owners = native.execute("SELECT run_id,identity_hash FROM owner").fetchall()
                    state = native.execute("SELECT state,usage_status FROM attempts WHERE attempt_id=?",
                                           (hold["attempt"],)).fetchone()
            except sqlite3.Error:
                self.stop(db, "unverifiable_open_reservation")
            if owners != [(owner["run_id"],owner["identity_hash"])] or state is None:
                self.stop(db, "unverifiable_open_reservation")
            if state[0] in ("prepared","dispatch_started"):
                continue
            if state[0] not in ("response_recorded","parsed","invalid_response") or state[1] != "known":
                self.stop(db, "unresolved_usage")
            pending_known = True
        if pending_known:
            raise SpendHold("reconciliation_required")  # no release until the receipt is verified

    def reserve(self, ledger, unit, arm, role, key):
        with self.transaction() as db:
            owner = self.owner(db)
            if owner["stop"]:
                raise SpendHold("pilot_halted:" + owner["stop"])
            self.check_open(db)
            row, limit, envelope = self.bound_request(db, ledger, unit, arm, role, key)
            if row["state"] != "prepared":
                self.stop(db, "not_prepared")
            if db.execute("SELECT 1 FROM holds WHERE attempt=? OR (unit=? AND arm=? AND logical_key=?)",
                          (row["attempt_id"],unit,arm,key)).fetchone():
                self.stop(db, "duplicate_attempt")
            amount = self.terms.cost(row["reservation"], limit)
            # All roles and all slots serialize the cap check and insert on this one batch database.
            totals = db.execute("""SELECT COALESCE(SUM(CASE WHEN unit=? AND arm=? THEN price END),0),
                    COALESCE(SUM(CASE WHEN unit=? THEN price END),0), COALESCE(SUM(price),0)
                    FROM (SELECT unit,arm,COALESCE(actual,reserved) AS price FROM holds)""", (unit,arm,unit)).fetchone()
            for level, used, cap in zip(("slot","unit","pilot"), totals,
                                        (self.terms.slot_cap,self.terms.unit_cap,self.terms.pilot_cap), strict=True):
                if used + amount > cap:
                    self.stop(db, level+"_cap")
            db.execute("""INSERT INTO holds(attempt,unit,arm,role,logical_key,envelope,reserved)
                          VALUES(?,?,?,?,?,?,?)""", (row["attempt_id"],unit,arm,role,key,envelope,amount))
            return amount

    def reconcile(self, ledger, unit, arm, role, key):
        with self.transaction() as db:
            self.owner(db)
            row, limit, envelope = self.bound_request(db, ledger, unit, arm, role, key)
            held = db.execute("SELECT * FROM holds WHERE attempt=?", (row["attempt_id"],)).fetchone()
            if not held or held["envelope"] != envelope:
                self.stop(db, "missing_or_changed_reservation")
            if row["state"] in ("prepared", "dispatch_started"):
                return "reserved"  # inspecting or reopening an in-flight attempt never refunds it
            if row["state"] not in ("response_recorded","parsed","invalid_response") or row["usage_status"] != "known":
                self.stop(db, "unresolved_usage")
            try:
                usage = normalize_usage(json.loads(row["usage"]))
            except (ValueError, TypeError, AttributeError):
                usage = None
            if (usage is None or not isinstance(row["response"],str)
                    or hashlib.sha256(row["response"].encode()).hexdigest() != row["response_sha256"]):
                self.stop(db, "invalid_usage")
            total, prompt = usage["total_tokens"], usage["prompt_tokens"]
            receipt = semantic_hash([row["response_sha256"],row["usage"]])
            if held["receipt"] is not None:
                if held["receipt"] != receipt:
                    self.stop(db, "conflicting_receipt")
                return "settled"
            # Charge all non-prompt tokens at output price; do not assume cache discounts.
            actual = self.terms.cost(total, total - prompt)
            if actual > I64_MAX:
                self.stop(db, "unrepresentable_usage")
            db.execute("UPDATE holds SET actual=?,receipt=? WHERE attempt=?", (actual,receipt,row["attempt_id"]))
            if total > row["reservation"] or total-prompt > limit or actual > held["reserved"]:
                self.stop(db, "observed_overrun")
            return "settled"

    def summary(self):
        with self.transaction() as db:
            owner = self.owner(db)
            known = reserved = attempts = 0
            for charge, hold in db.execute("SELECT actual,reserved FROM holds"):
                attempts += 1
                if charge is None:
                    reserved += hold
                else:
                    known += charge
            return dict(attempts=attempts, known=known, reserved=reserved, stop=owner["stop"])
