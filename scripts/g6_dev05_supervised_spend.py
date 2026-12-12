"""Read-only reconciliation after the native offline supervisor stops its first test slot.

This narrow check neither settles money nor retries a request. Other failure shapes
remain unverified, not zero-cost or eligible for continuation.
"""
import json
import os
import sqlite3

from responsivegpt.interface import g6_cloud_development as native
from scripts import g6_dev05_disconnected_ports as ports
from scripts.g6_dev05_sdk_supervisor import SDKProbe, connection, owner, sdk

require = owner.require
REPORT = "unresolved-spend-review.json"


def only(cursor):
    rows = cursor.fetchall()
    require(len(rows) == 1, "expected exactly one row")
    return rows[0]


def reconcile_first_loss(probe):
    """Compare both durable books, the SDK role and the full supervisor roster after exit."""
    a = probe.anchors
    batch = a.plan.parent
    read = lambda path: json.loads(owner.receipt.read(path))
    status = read(batch/"batch-status.json")
    grant = json.loads(a.grant)
    plan = json.loads(sdk.pinned(a.plan, grant["plan_sha256"]))
    release = sdk.pinned(batch/"authorization.json", a.release_sha256)
    owner.check_signature(a.authority_key, sdk.DOMAIN+release, a.release_signature)
    owner.check_signature(a.authority_key, owner.GRANT_DOMAIN+a.grant, a.grant_signature)
    policy = json.loads(sdk.pinned(batch/owner.money.POLICY, a.policy_sha256))
    require(json.loads(release) == dict(purpose=sdk.PURPOSE, plan_sha256=grant["plan_sha256"],
            policy_sha256=a.policy_sha256, grant_sha256=owner.digest(a.grant),
            not_before=grant["not_before"], expires_at=grant["expires_at"]) and
            policy["plan_sha256"] == status["plan_sha256"] == grant["plan_sha256"] and
            policy["preparation_grant_sha256"] == a.grant_sha256 == owner.digest(a.grant) and
            status["authorization_sha256"] == a.release_sha256, "foreign release or policy")
    ids = [s["slot_id"] for s in plan["slots"]]
    first, *rest = status["runs"]
    sid = first["slot_id"]
    require(status["execution_kind"] == "OFFLINE_SDK_PROBE" and status["external_requests"] == status["research_slots"] == 0
            and status["stop_policy"] == sdk.STOP_POLICY and plan["scope"] == owner.routing.SCOPE and
            status["planned"] == len(ids) and status["pending"] == 0 and
            sid == ports.SID and len(ids) == 10 and [r["slot_id"] for r in status["runs"]] == ids and
            first["status"] == "FAILED" and first["exit_code"] not in (None,0) and
            all(r["status"]=="NOT_STARTED_BATCH_STOP" and r["exit_code"] is None for r in rest),
            "not a first-slot stop with intact denominator")
    root = batch/"runs"/sid
    require({p.name for p in root.parent.iterdir()} == {sid} and
            not any(os.path.lexists(batch/(s+".started.json")) for s in ids[1:]), "later slot was started")
    marker = read(root/"run_identity.json")
    run, identity = marker["run_id"], marker["identity_hash"]
    require(owner.semantic_hash(marker["identity"]) == identity, "foreign native marker")
    enrollment = owner.receipt.read(root/owner.receipt.RECEIPT)
    key = bytes.fromhex(grant["enrollment_public_key"])
    require(policy["enrollment_key_sha256"] == owner.digest(key) and
            policy["slots"] == {s["slot_id"]: s["unit_id"] for s in plan["slots"]} and
            policy["model"] == plan["binding"]["chat_model"], "foreign money policy")
    owner.check_signature(key, owner.receipt.DOMAIN+enrollment, owner.receipt.read(root/owner.receipt.SIGNATURE))
    require(json.loads(enrollment) == dict(version="g6_slot_enrollment_v2",plan_sha256=grant["plan_sha256"],
        policy_sha256=a.policy_sha256,unit_id=ports.UNIT,slot_id=sid,arm=plan["slots"][0]["arm"],run_id=run,
        identity_hash=identity,book_id=policy["book_id"],not_before=grant["not_before"],expires_at=grant["expires_at"]),
        "foreign enrollment")
    book, journal = batch/owner.money.BOOK, root/"requests.sqlite"
    require(book == book.resolve() and journal == journal.resolve() and
            policy["local_book_file"] == [book.stat().st_dev, book.stat().st_ino], "replaced ledger")
    with connection(book) as db, connection(journal) as log:
        require(only(db.execute("SELECT policy,book_id,stop FROM owner")) ==
                (a.policy_sha256,policy["book_id"],"unresolved native usage"), "missing durable batch hold")
        require(only(log.execute("SELECT run_id,identity_hash FROM owner")) == (run,identity) and
                only(db.execute("SELECT slot,run_id,identity,receipt FROM enrollments")) ==
                (sid,run,identity,owner.digest(enrollment)), "ledger owners disagree")
        require(only(db.execute("SELECT slot,role,run,receipt,release,pid FROM sdk_roles")) ==
                (sid,"fast",run,owner.digest(enrollment),a.release_sha256,first["process_pid"]), "wrong SDK lease")
        aid, logical, tokens, raw = only(log.execute("""SELECT attempt_id,logical_key,reservation,request FROM attempts
            WHERE state='unknown' AND usage_status='unknown' AND response IS NULL AND usage IS NULL
            AND context='reactive' AND model=?""", (plan["binding"]["chat_model"],)))
        require(only(log.execute("SELECT count(*) FROM attempts")) == (1,), "more than one request")
        events = log.execute("SELECT state FROM events WHERE attempt_id=? ORDER BY seq", (aid,)).fetchall()
        require(events == [("prepared",),("dispatch_started",),("unknown",)], "not one unresolved dispatch")
        wire = json.loads(raw)
        require(wire == ports._samples()["fast"], "not the checked first-slot reactive request")
        cap = wire["max_completion_tokens"]
        expected_tokens = cap + sum(256 + len(m["content"].encode()) for m in wire["messages"])
        require(tokens == expected_tokens and all(policy[k] == grant[k] for k in ("input_rate","output_rate")),
                "reservation inputs differ")
        reserved = (tokens-cap)*grant["input_rate"] + cap*grant["output_rate"]
        require(only(db.execute("SELECT attempt,slot,unit,logical_key,reserved,actual FROM charges")) ==
                (aid,sid,ports.UNIT,logical,reserved,None), "missing, refunded or mismatched hold")
    cost = native.ledger_cost(journal, embedding_model=plan["binding"]["embedding_model"])
    require(first["cost"] == cost and cost["attempts"] == cost["unresolved_requests"] == 1 and
            cost["reserved_tokens"] == tokens and cost["known_tokens"] == 0, "supervisor accounting mismatch")
    return dict(status="UNRESOLVED_RESERVATION_RETAINED", can_retry=False, slot=sid, run_id=run,
                identity_hash=identity, attempt_id=aid, dispatch_events=1, reserved_tokens=tokens,
                reserved_test_nano_usd=reserved, actual_test_nano_usd=None, later_slots_not_started=len(rest),
                wire_sha256=owner.digest(owner.encode(wire)), batch_status_sha256=owner.digest(owner.receipt.read(batch/"batch-status.json")))


def supervise(probe, protection):
    """Offline native entry only; a failed reconciliation can never convert the batch into a pass."""
    require(type(probe) is SDKProbe and probe.workload == "transport", "offline transport probe required")
    path = probe.anchors.plan
    require(not os.path.lexists(path.with_name(REPORT)), "existing reconciliation; no replay")
    code = native.execute_ready_batch(path,path.with_name("authorization.json"),None,{},protection,sdk_probe=probe)
    if code:
        try:
            report = reconcile_first_loss(probe)
        except (OSError, ValueError, KeyError, TypeError, sqlite3.Error) as exc:
            report = dict(status="STOP_ACCOUNTING_NOT_VERIFIED",can_retry=False,error_type=type(exc).__name__)
        owner.new_file(path.with_name(REPORT), owner.encode(report))
        owner.sync_dir(path.parent)
    return code
