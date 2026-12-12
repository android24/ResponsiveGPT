"""DEV-05 chat spend interlock. Opens an existing batch book; never provisions or authorizes it."""
from contextlib import closing, contextmanager
import fcntl
import hashlib
import json
from pathlib import Path
import sqlite3
from uuid import UUID

from ..infrastructure.request_ledger import normalize_usage
from scripts.g6_presend_transport import PreSendCandidateModel
from . import g6_spend_receipt as receipts
from .g6_spend_receipt import MoneyHold, require


class SpendBoundPreSendModel(PreSendCandidateModel):
    def _send_request(self, kwargs):
        meter = self.request_ledger
        if meter.sdk_lease is not None:
            with meter.transaction() as db:
                meter.sdk_lease.before_sdk(meter, db)
                require(self.last_attempt_id in meter.locks and db.execute(
                    "SELECT 1 FROM charges WHERE attempt=? AND slot=? AND actual IS NULL",
                    (self.last_attempt_id, meter.slot)).fetchone(), "missing native SDK reservation")
        return super()._send_request(kwargs)

    def _complete(self, *args, **kwargs):
        try:
            return super()._complete(*args, **kwargs)
        except BaseException as exc:
            # An SDK reply can fail local serialization before record_response is reached.
            ledger = self.request_ledger
            try:
                if self.last_attempt_id in ledger.locks:
                    ledger.record_unknown(self.last_attempt_id, exc)
            finally:
                if ledger.sdk_lease is not None:
                    with ledger.transaction() as db:
                        db.execute("UPDATE owner SET stop=COALESCE(stop,'SDK request failed')")
            raise


BOOK = "dev05-money.sqlite"
POLICY = "dev05-money-policy.json"
SCHEMA = """
CREATE TABLE owner(policy TEXT PRIMARY KEY, book_id TEXT NOT NULL, stop TEXT);
CREATE TABLE enrollments(slot TEXT PRIMARY KEY, run_id TEXT UNIQUE NOT NULL, identity TEXT NOT NULL,
                         receipt TEXT NOT NULL);
CREATE TABLE charges(attempt TEXT PRIMARY KEY, slot TEXT NOT NULL, unit TEXT NOT NULL,
                     logical_key TEXT NOT NULL, reserved INTEGER NOT NULL, actual INTEGER,
                     UNIQUE(slot, logical_key));
"""
MAX_INT = (1 << 63) - 1


def positive(n):
    return type(n) is int and 0 < n <= MAX_INT


class MeteredChatLedger:
    """Delegate normal journaling. Only cloud dispatch and its durable outcome change."""

    def __init__(self, ledger, *, config, slot, role, trust=None):
        binding = config["g6_binding"]
        self.native = ledger
        self.batch = Path(binding["plan_path"]).resolve().parent
        self.slot = slot["slot_id"]
        self.unit = slot["unit_id"]
        self.role = role
        self.sdk_lease = None
        self.locks = {}
        require(type(trust) is receipts.ReceiptTrust and "money_policy_sha256" not in binding,
                "detached money policy anchor required")
        self.digest = trust.policy_sha256
        raw = receipts.read(self.batch / POLICY)
        require(hashlib.sha256(raw).hexdigest() == self.digest, "money policy drift")
        self.policy = json.loads(raw)
        p = self.policy
        plan = binding["plan_sha256"]
        self.plan_path = Path(binding["plan_path"])
        require(isinstance(plan, str) and len(plan) == 64 and all(c in "0123456789abcdef" for c in plan)
                and p["version"] == "g6_dev05_native_money_v2" and p["plan_sha256"] == plan
                and p["enrollment_key_sha256"] == hashlib.sha256(trust.public_key).hexdigest()
                and hashlib.sha256(receipts.read(self.plan_path)).hexdigest() == plan
                and p["model"] == binding["binding"]["chat_model"] and self.slot == binding["slot_id"]
                and self.slot == self.unit + "__" + slot["arm"] and role in ("fast", "slow"), "foreign money scope")
        # The batch-wide policy is separately pinned; never use a caller-provided ledger path.
        require(p["slots"].get(self.slot) == self.unit
                and self.path_for(self.slot) == Path(ledger.path).resolve(), "foreign money owner")
        require(all(positive(p[k]) for k in ("input_rate", "output_rate", "slot_cap", "unit_cap", "batch_cap"))
                and p["input_rate"] <= p["output_rate"] and p["slot_cap"] <= p["unit_cap"] <= p["batch_cap"],
                "invalid nano-USD tariff or caps")
        self.enrollment = receipts.verify(trust, folder=self.path_for(self.slot).parent, config=config,
                                          slot=slot, ledger=ledger, policy=p)
        self.owner_record = (self.slot, ledger.run_id, ledger.identity_hash, self.enrollment.digest)
        with self.transaction() as db:
            require(self.stop_reason(db) is None, "batch halted")
            self.check_history(db)
            db.execute("INSERT OR IGNORE INTO enrollments VALUES(?,?,?,?)", self.owner_record)
            self.check_owner(db)

    def check_history(self, db):
        # A restored empty book at the same inode is not a new budget. Compare with
        # independent native dispatch journals while admissions/settlements are locked.
        for sid in self.policy["slots"]:
            path = self.path_for(sid)
            held = {a for a, in db.execute("SELECT attempt FROM charges WHERE slot=?", (sid,))}
            if not path.exists():
                require(not held, "missing charged slot journal")
                continue
            with closing(sqlite3.connect(path.as_uri()+"?mode=ro", uri=True)) as native:
                sent = native.execute("""SELECT DISTINCT events.attempt_id FROM events JOIN attempts
                    USING(attempt_id) WHERE events.state='dispatch_started' AND attempts.model=?""",
                    (self.policy["model"],))
                require(all(a in held for a, in sent), "money book is missing native dispatch history")

    def check_owner(self, db):
        require(db.execute("SELECT slot,run_id,identity,receipt FROM enrollments WHERE slot=?",
                           (self.slot,)).fetchone() == self.owner_record, "slot enrollment conflict")

    def __getattr__(self, name):
        return getattr(self.native, name)

    def path_for(self, slot):
        require(Path(slot).name == slot and slot not in (".", ".."), "invalid slot path")
        path = self.batch / "runs" / slot / "requests.sqlite"
        require(path == path.resolve(), "redirected slot ledger")
        return path

    @contextmanager
    def transaction(self):
        path = self.batch / BOOK
        require(path == path.resolve(), "redirected money book")
        with closing(sqlite3.connect(path.as_uri() + "?mode=rw", uri=True, isolation_level=None)) as db:
            stat = path.stat()
            require(self.policy["local_book_file"] == [stat.st_dev, stat.st_ino], "replaced money book")
            db.execute("PRAGMA synchronous=FULL")
            db.execute("BEGIN IMMEDIATE")
            try:
                self.stop_reason(db)
                yield db
            except MoneyHold:
                db.commit()  # First stop and an already incurred overrun must survive refusal.
                raise
            else:
                db.commit()

    def stop_reason(self, db):
        rows = db.execute("SELECT policy,book_id,stop FROM owner").fetchall()
        require(len(rows) == 1 and rows[0][:2] == (self.digest, self.policy["book_id"]), "foreign money book")
        return rows[0][2]

    @staticmethod
    def halt(db, reason):
        db.execute("UPDATE owner SET stop=COALESCE(stop,?)", (reason,))
        raise MoneyHold(reason)

    def lock_path(self, attempt):
        require(UUID(attempt).hex == attempt, "invalid native attempt id")
        return self.batch / ("dev05-inflight-" + attempt)

    def check_pending(self, db):
        # A released OS lock distinguishes an orphan after process death from a live peer.
        for slot, aid in db.execute("SELECT slot,attempt FROM charges WHERE actual IS NULL"):
            try:
                with closing(sqlite3.connect(self.path_for(slot).as_uri()+"?mode=ro", uri=True)) as other:
                    expected = db.execute("SELECT run_id,identity FROM enrollments WHERE slot=?", (slot,)).fetchall()
                    if not expected or other.execute("SELECT run_id,identity_hash FROM owner").fetchall() != expected:
                        self.halt(db, "foreign pending owner")
                    row = other.execute("SELECT state,usage_status FROM attempts WHERE attempt_id=?", (aid,)).fetchone()
                if not row or row[0] == "unknown" or (row[0] not in ("prepared","dispatch_started") and row[1] != "known"):
                    self.halt(db, "unresolved native usage")
                with self.lock_path(aid).open("rb") as lock:
                    try:
                        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    except BlockingIOError:
                        if row[0] not in ("prepared", "dispatch_started"):
                            raise MoneyHold("native receipt awaiting reconciliation")
                        continue
                self.halt(db, "orphaned reservation")
            except (OSError, sqlite3.Error, KeyError, ValueError) as exc:
                if isinstance(exc, MoneyHold):
                    raise
                self.halt(db, "unverifiable pending reservation")

    def row(self, attempt):
        row = self.native.db.execute("SELECT * FROM attempts WHERE attempt_id=?", (attempt,)).fetchone()
        require(row is not None, "unknown native attempt")
        return row

    def cost(self, total, output):
        return (total-output)*self.policy["input_rate"] + output*self.policy["output_rate"]

    def dispatch(self, attempt):
        row = self.row(attempt)
        request = json.loads(row["request"])
        limit = request.get("max_completion_tokens")
        require(row["state"] == "prepared" and row["model"] == request.get("model") == self.policy["model"]
                and row["context"] in (("reactive",) if self.role == "fast" else ("preference", "planning"))
                and positive(limit) and positive(row["reservation"]) and limit <= row["reservation"],
                "invalid native role or envelope")
        amount = self.cost(row["reservation"], limit)
        lock = self.lock_path(attempt).open("xb")
        try:
            fcntl.flock(lock, fcntl.LOCK_EX)
            with self.transaction() as db:
                require(self.stop_reason(db) is None, "batch halted")
                self.check_owner(db)
                if self.sdk_lease is not None:
                    self.sdk_lease.before_sdk(self, db)
                self.enrollment.check_current()
                require(hashlib.sha256(receipts.read(self.batch / POLICY)).hexdigest() == self.digest,
                        "money policy changed before dispatch")
                require(hashlib.sha256(receipts.read(self.plan_path)).hexdigest() == self.policy["plan_sha256"],
                        "plan changed before dispatch")
                self.check_pending(db)
                for key, value, cap in (("slot", self.slot, "slot_cap"), ("unit", self.unit, "unit_cap"),
                                        (None, None, "batch_cap")):
                    sql = "SELECT COALESCE(SUM(COALESCE(actual,reserved)),0) FROM charges"
                    used, = db.execute(sql + (" WHERE " + key + "=?" if key else ""), (value,) if key else ()).fetchone()
                    if used + amount > self.policy[cap]:
                        self.halt(db, cap)
                db.execute("INSERT INTO charges VALUES(?,?,?,?,?,NULL)",
                           (attempt, self.slot, self.unit, row["logical_key"], amount))
            self.native.dispatch(attempt)
            self.locks[attempt] = lock
        except BaseException:
            lock.close()
            raise

    def settle(self, db, attempt):
        row = self.row(attempt)
        charge = db.execute("SELECT reserved FROM charges WHERE attempt=? AND slot=? AND actual IS NULL",
                            (attempt, self.slot)).fetchone()
        if not charge or row["state"] != "response_recorded" or row["usage_status"] != "known":
            self.halt(db, "unresolved native usage")
        usage = normalize_usage(json.loads(row["usage"]))
        if usage is None or hashlib.sha256(row["response"].encode()).hexdigest() != row["response_sha256"]:
            self.halt(db, "invalid durable receipt")
        total = usage["total_tokens"]
        output = total - usage["prompt_tokens"]
        actual = self.cost(total, output)
        if actual > MAX_INT:
            self.halt(db, "unrepresentable actual")
        db.execute("UPDATE charges SET actual=? WHERE attempt=?", (actual, attempt))
        if actual > charge[0] or total > row["reservation"] or output > json.loads(row["request"])["max_completion_tokens"]:
            self.halt(db, "observed overrun")

    def finish(self, method, attempt, *args, **kwargs):
        journal_attempted = False
        try:
            # No competing permit can slip between a native overrun/unknown and its batch stop.
            with self.transaction() as db:
                journal_attempted = True
                method(attempt, *args, **kwargs)
                self.settle(db, attempt)
        except BaseException:
            if not journal_attempted:
                # Losing the book must not discard the original SDK receipt or release its hold.
                method(attempt, *args, **kwargs)
            raise
        finally:
            lock = self.locks.pop(attempt, None)
            if lock:
                lock.close()

    def record_response(self, attempt, *args, **kwargs):
        self.finish(self.native.record_response, attempt, *args, **kwargs)

    def record_unknown(self, attempt, *args, **kwargs):
        self.finish(self.native.record_unknown, attempt, *args, **kwargs)
