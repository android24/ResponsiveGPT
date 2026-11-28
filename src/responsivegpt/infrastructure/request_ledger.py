"""Local durable request lifecycle. External uncertainty is never a zero bill."""

from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sqlite3
import uuid
import math

from ..application.call_identity import semantic_hash


class RequestUnresolved(RuntimeError):
    pass


class ReservationExceeded(RuntimeError):
    pass


def raw_json(value):
    def encode(obj):
        if hasattr(obj, "model_dump"):
            return obj.model_dump(mode="json")
        if hasattr(obj, "__dict__"):
            return vars(obj)
        return {"unserializable_type": type(obj).__name__, "representation": repr(obj)}

    # Invalid nonfinite provider values must remain inspectable as raw evidence.
    return json.dumps(value, ensure_ascii=False, sort_keys=True, default=encode)


def normalize_usage(usage):
    get = (
        usage.get if isinstance(usage, dict) else lambda k, d=None: getattr(usage, k, d)
    )
    values = {k: get(k) for k in ("prompt_tokens", "completion_tokens", "total_tokens")}
    if not all(type(v) is int and v >= 0 for v in values.values()):
        return None
    if values["total_tokens"] < values["prompt_tokens"] + values["completion_tokens"]:
        return None
    details = get("prompt_tokens_details", {}) or {}
    cached = (
        details.get("cached_tokens", 0)
        if isinstance(details, dict)
        else getattr(details, "cached_tokens", 0)
    )
    if type(cached) is not int or not 0 <= cached <= values["prompt_tokens"]:
        return None
    return {**values, "cached_tokens": cached}


class RequestLedger:
    def __init__(self, path, *, run_id, identity_hash, fault=None, run_limits=None):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.run_id = run_id
        self.identity_hash = identity_hash
        self.fault = fault or (lambda stage: None)
        self.run_limits=None
        self.db = sqlite3.connect(self.path, timeout=15, isolation_level=None)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA synchronous=FULL")
        self.db.executescript(
            """CREATE TABLE IF NOT EXISTS owner(run_id TEXT PRIMARY KEY, identity_hash TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS attempts(attempt_id TEXT PRIMARY KEY, logical_key TEXT UNIQUE NOT NULL,
        context TEXT NOT NULL, phase TEXT NOT NULL, identity TEXT NOT NULL, state TEXT NOT NULL,
        reservation INTEGER NOT NULL, request TEXT NOT NULL, response TEXT, response_sha256 TEXT,
        usage TEXT, usage_status TEXT NOT NULL, model TEXT NOT NULL, latency_ms REAL NOT NULL DEFAULT 0, latency_status TEXT NOT NULL DEFAULT 'unknown');
        CREATE TABLE IF NOT EXISTS events(seq INTEGER PRIMARY KEY AUTOINCREMENT, attempt_id TEXT,
        state TEXT NOT NULL, detail TEXT NOT NULL, occurred_at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS cache_uses(seq INTEGER PRIMARY KEY AUTOINCREMENT, context TEXT,
        phase TEXT, key TEXT, source TEXT NOT NULL);"""
        )
        try:
            if 'latency_status' not in {r[1] for r in self.db.execute('PRAGMA table_info(attempts)')}:
                raise ValueError('Legacy request ledger needs explicit copy migration; original preserved')
            with self.transaction():
                saved = self.db.execute("SELECT * FROM owner").fetchall()
                if saved and (
                    len(saved) != 1
                    or saved[0]["run_id"] != run_id
                    or saved[0]["identity_hash"] != identity_hash
                ):
                    raise ValueError("Request ledger belongs to another run/identity")
                if not saved:
                    self.db.execute(
                        "INSERT INTO owner VALUES(?,?)", (run_id, identity_hash)
                    )
                limits=self.db.execute("SELECT detail FROM events WHERE attempt_id IS NULL AND state='run_limits_bound' ORDER BY seq").fetchall()
                if len(limits)>1:raise ValueError('Conflicting run budgets')
                bound=json.loads(limits[0]['detail']) if limits else None
                if run_limits is not None:
                    if (not isinstance(run_limits,dict) or set(run_limits)!={'max_attempts','max_tokens','stop_on_unresolved'}
                        or any(type(run_limits[k]) is not int or run_limits[k]<=0 for k in ('max_attempts','max_tokens'))
                        or type(run_limits['stop_on_unresolved']) is not bool):
                        raise ValueError('Explicit finite run budgets required')
                    if bound is not None and bound!=run_limits:raise ValueError('Run budgets cannot change on resume/worker handoff')
                    if bound is None:
                        if self.db.execute('SELECT 1 FROM attempts LIMIT 1').fetchone():
                            raise ValueError('Do not retroactively bind budgets to an existing unbound ledger')
                        self._event(None,'run_limits_bound',run_limits);bound=run_limits
                self.run_limits=bound
        except BaseException:
            self.close()
            raise

    @contextmanager
    def transaction(self):
        self.db.execute("BEGIN IMMEDIATE")
        try:
            yield
            self.db.execute("COMMIT")
        except BaseException:
            self.db.execute("ROLLBACK")
            raise

    def _event(self, attempt, state, detail):
        self.db.execute(
            "INSERT INTO events(attempt_id,state,detail,occurred_at) VALUES(?,?,?,?)",
            (attempt, state, raw_json(detail), datetime.now(timezone.utc).isoformat()),
        )

    def get(self, key):
        row = self.db.execute(
            "SELECT * FROM attempts WHERE logical_key=?", (key,)
        ).fetchone()
        return dict(row) if row else None

    def prepare(
        self,
        *,
        logical_key,
        context,
        phase,
        identity,
        request,
        reservation,
        model,
        max_attempts=0,
        max_tokens=0,
        request_scope=None
    ):
        if type(reservation) is not int or reservation <= 0:
            raise ValueError("A positive request upper bound is required")
        with self.transaction():
            prior = self.get(logical_key)
            if prior:
                if (prior["identity"] != semantic_hash(identity) or prior['request']!=raw_json(request)
                    or (prior['context'],prior['phase'],prior['model'])!=(context,phase,model)):
                    raise ValueError("Logical request identity changed")
                if prior["response"] is not None:
                    return prior
                if prior['state']=='prepared' and self.db.execute("SELECT 1 FROM events WHERE attempt_id=? AND state='unsent_resume_authorized'",(prior['attempt_id'],)).fetchone():
                    return prior
                raise RequestUnresolved(
                    "Existing request has no durable response; reconciliation required: "
                    + prior["attempt_id"]
                )
            if self.run_limits is not None:
                total=self.summary()
                if self.run_limits['stop_on_unresolved'] and total['unresolved_requests']:
                    raise RequestUnresolved('Owned run has an unresolved request; new dispatch is blocked')
                if total['attempts']>=self.run_limits['max_attempts']:raise ReservationExceeded('run_request')
                if total['known_tokens']+total['reserved_tokens']+reservation>self.run_limits['max_tokens']:
                    raise ReservationExceeded('run_token')
            summary = self.summary(context=context)
            if max_attempts and summary["attempts"] >= max_attempts:
                raise ReservationExceeded("request")
            if (
                max_tokens
                and summary["known_tokens"] + summary["reserved_tokens"] + reservation
                > max_tokens
            ):
                raise ReservationExceeded("token")
            attempt = uuid.uuid4().hex
            self.db.execute(
                "INSERT INTO attempts(attempt_id,logical_key,context,phase,identity,state,reservation,request,usage_status,model) VALUES(?,?,?,?,?,?,?,?,?,?)",
                (
                    attempt,
                    logical_key,
                    context,
                    phase,
                    semantic_hash(identity),
                    "prepared",
                    reservation,
                    raw_json(request),
                    "unknown",
                    model,
                ),
            )
            self._event(
                attempt,
                "prepared",
                {"reservation": reservation, "identity_hash": semantic_hash(identity),
                 **({'request_scope':request_scope,'request_scope_sha256':semantic_hash(request_scope)} if request_scope is not None else {})},
            )
        self.fault("prepared")
        return self.get(logical_key)

    def dispatch(self, attempt):
        with self.transaction():
            n = self.db.execute(
                "UPDATE attempts SET state='dispatch_started' WHERE attempt_id=? AND state='prepared'",
                (attempt,),
            ).rowcount
            if n != 1:
                raise RequestUnresolved("Request is not dispatchable")
            self._event(attempt, "dispatch_started", {})
        self.fault("dispatch_started")

    def record_response(self, attempt, response, *, usage, latency_ms=None):
        raw = raw_json(response)
        digest = hashlib.sha256(raw.encode()).hexdigest()
        valid = normalize_usage(usage)
        latency_status='unknown' if latency_ms is None else 'observed' if type(latency_ms) in (int,float) and math.isfinite(latency_ms) and latency_ms>=0 else 'invalid'
        latency_value=float(latency_ms) if latency_status=='observed' else 0.
        with self.transaction():
            n = self.db.execute(
                "UPDATE attempts SET state='response_recorded',response=?,response_sha256=?,usage=?,usage_status=?,latency_ms=?,latency_status=? WHERE attempt_id=? AND state='dispatch_started'",
                (
                    raw,
                    digest,
                    raw_json(valid) if valid else None,
                    "known" if valid else "unknown",
                    latency_value,
                    latency_status,
                    attempt,
                ),
            ).rowcount
            if n != 1:
                raise RequestUnresolved("Response cannot overwrite an existing outcome")
            self._event(
                attempt,
                "response_recorded",
                {"sha256": digest, "usage_status": "known" if valid else "unknown"},
            )
        self.fault("response_recorded")

    def record_unknown(self, attempt, exc, *, latency_ms=None):
        latency_status='unknown' if latency_ms is None else 'observed' if type(latency_ms) in (int,float) and math.isfinite(latency_ms) and latency_ms>=0 else 'invalid'
        latency_value=float(latency_ms) if latency_status=='observed' else 0.
        with self.transaction():
            self.db.execute(
                "UPDATE attempts SET state='unknown',latency_ms=?,latency_status=? WHERE attempt_id=? AND state='dispatch_started'",
                (latency_value,latency_status,attempt),
            )
            response = getattr(exc, "response", None)
            self._event(
                attempt,
                "unknown",
                {
                    "error_class": type(exc).__name__,
                    "status_code": getattr(exc, "status_code", None),
                    "raw_error_response": (
                        getattr(response, "text", None)
                        if response is not None
                        else None
                    ),
                },
            )

    def mark(self, attempt, state, detail=None):
        if state not in {"parsed", "invalid_response"}:
            raise ValueError("Unsupported parse state")
        with self.transaction():
            row = self.db.execute(
                "SELECT state,response FROM attempts WHERE attempt_id=?", (attempt,)
            ).fetchone()
            if not row or row["response"] is None:
                raise RequestUnresolved("No response to parse")
            self.db.execute(
                "UPDATE attempts SET state=? WHERE attempt_id=?", (state, attempt)
            )
            self._event(attempt, state, detail or {})
        self.fault(state)

    def cache_use(self, context, phase, key, source):
        with self.transaction():
            self.db.execute(
                "INSERT INTO cache_uses(context,phase,key,source) VALUES(?,?,?,?)",
                (context, phase, key, raw_json(source)),
            )

    def summary(self, *, context=None, phase=None):
        where = []
        params = []
        if context is not None:
            where.append("context=?")
            params.append(context)
        if phase is not None:
            where.append("phase=?")
            params.append(phase)
        rows = self.db.execute(
            "SELECT state,reservation,usage,usage_status,(response IS NOT NULL) AS has_response FROM attempts"
            + (" WHERE " + " AND ".join(where) if where else ""),
            params,
        ).fetchall()
        out = dict(
            attempts=len(rows),
            successes=0,
            failures=0,
            known_tokens=0,
            total_tokens=0,
            prompt_tokens=0,
            completion_tokens=0,
            cached_tokens=0,
            reserved_tokens=0,
            unknown_requests=0,
            unresolved_requests=0,
            protocol_failures=0,
        )
        for r in rows:
            out["successes"] += bool(r["has_response"])
            out["failures"] += r["state"] == "unknown"
            out["protocol_failures"] += r["state"] == "invalid_response"
            out["unresolved_requests"] += r["state"] in (
                "prepared",
                "dispatch_started",
                "unknown",
            )
            if r["usage_status"] == "known":
                usage = json.loads(r["usage"])
                for key in (
                    "total_tokens",
                    "prompt_tokens",
                    "completion_tokens",
                    "cached_tokens",
                ):
                    out[key] += usage[key]
                out["known_tokens"] += usage["total_tokens"]
            else:
                out["reserved_tokens"] += r["reservation"]
                out["unknown_requests"] += 1
        return out

    def recover(self):
        with self.transaction():
            rows = self.db.execute(
                "SELECT attempt_id,state FROM attempts WHERE state IN ('prepared','dispatch_started')"
            ).fetchall()
            for row in rows:
                self.db.execute(
                    "UPDATE attempts SET state='unknown' WHERE attempt_id=?",
                    (row["attempt_id"],),
                )
                self._event(
                    row["attempt_id"],
                    "unknown",
                    {"recovered_from": row["state"], "automatic_retry": False},
                )
        return self.summary()

    def rows(self):
        return [
            dict(r) for r in self.db.execute("SELECT * FROM attempts ORDER BY rowid")
        ]

    def scoped_attempts(self, scope, *, context=None):
        """Durable pre-dispatch links support local replay after caller death."""
        params=[semantic_hash(scope)];extra=''
        if context is not None:extra=' AND a.context=?';params.append(context)
        rows=self.db.execute("SELECT a.*,e.detail AS scope_detail FROM attempts a JOIN events e ON a.attempt_id=e.attempt_id "
            "WHERE e.state='prepared' AND json_extract(e.detail,'$.request_scope_sha256')=?"+extra+' ORDER BY a.rowid',params)
        result=[]
        for row in rows:
            if json.loads(row['scope_detail']).get('request_scope')!=scope:raise ValueError('Corrupt request scope link')
            result.append(dict(row))
        return result

    def response_object(self, attempt):
        """Read a complete raw response only; never retransmit an unknown call."""
        row=self.db.execute('SELECT * FROM attempts WHERE attempt_id=?',(attempt,)).fetchone()
        if row is None or row['response'] is None:raise RequestUnresolved('No durable response; explicit reconciliation required')
        if hashlib.sha256(row['response'].encode()).hexdigest()!=row['response_sha256']:raise ValueError('Response hash mismatch')
        return json.loads(row['response'])

    def authorize_unsent_resume(self, attempt):
        """Explicit local recovery; dispatch CAS still admits one sender only."""
        with self.transaction():
            row=self.db.execute('SELECT state FROM attempts WHERE attempt_id=?',(attempt,)).fetchone()
            if row is None or row['state']!='prepared':raise RequestUnresolved('Only durable never-dispatched attempts can resume')
            self._event(attempt,'unsent_resume_authorized',{'proof':'durable prepared state; HTTP forbidden before dispatch CAS','refund':False})

    def usage_revision(self):
        return self.db.execute('SELECT COALESCE(MAX(seq),0) FROM events').fetchone()[0]

    def usage_rows(self):
        # Do not materialize all raw provider payloads for telemetry. Stream one
        # response at a time and retain just the reported model scalar.
        rows=[]
        for r in self.db.execute('SELECT attempt_id,context,phase,state,model,response,latency_ms,latency_status FROM attempts ORDER BY rowid'):
            row=dict(r);response=row.pop('response')
            row['reported_model']=json.loads(response).get('reported_model') if response is not None else None
            rows.append(row)
        return rows

    def close(self):
        if getattr(self, "db", None) is not None:
            self.db.close()
            self.db = None
