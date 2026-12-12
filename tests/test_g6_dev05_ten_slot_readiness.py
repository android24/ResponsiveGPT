"""Implementation probes, not G6 slots: fake workers and clock, real supervisor and ledger reader."""
import json
import sqlite3
import subprocess
from contextlib import contextmanager
from types import SimpleNamespace

import pytest

from responsivegpt.interface import g6_cloud_development as supervisor
from scripts import check_g6_dev05_ten_slot_readiness as review


def test_public_bindings_and_seal():
    result = review.audit()
    rows = result["positions"]
    assert [r["position"] for r in rows] == list(range(1, 11))
    assert len({r["public_input_sha256"] for r in rows[:5]}) == 1
    assert len({r["public_input_sha256"] for r in rows[5:]}) == 1
    assert rows[0]["public_input_sha256"] != rows[5]["public_input_sha256"]
    policies = [r["arm_policy_sha256"] for r in rows]
    assert len(set(policies)) == 5 and policies[:5] == policies[5:]
    assert not result["dispatchable"] and "slots" not in result


@pytest.mark.parametrize("tamper", ["swap_owners", "swap_frozen", "public_target", "reverse_arms"])
def test_reject_misbound_inputs(tamper):
    receipt = review.load(review.BASE+"receipt.json", review.RECEIPT)
    pub, owner, exp = [review.load(review.BASE+k, receipt["package_sha256"][k])
                       for k in ("public-inputs.json","owner/hidden-targets.json","exposure-after.json")]
    d, f = (review.load(*review.INPUTS[k]) for k in ("design","fairness"))
    a, b = pub["units"]
    if tamper == "swap_owners":
        owner[a["unit"]], owner[b["unit"]] = owner[b["unit"]], owner[a["unit"]]
    elif tamper == "swap_frozen":
        a["evaluation_initial"], b["evaluation_initial"] = b["evaluation_initial"], a["evaluation_initial"]
    elif tamper == "public_target":
        a["target"] = "forbidden"
    else:
        f["arms"].reverse()
    with pytest.raises(ValueError):
        review.bindings(pub, owner, exp, d, f)


@pytest.fixture
def probe(tmp_path, monkeypatch):
    # No plan, permission file, real worker, provider or research output is created.
    ids = [f"probe-{i}" for i in range(1, 11)]
    slot = review.audit()["design_caps_not_authorization"]["per_slot"]
    plan = {"stop_policy":supervisor.contract.STOP_POLICY, "budgets":{"max_wall_time_s":18000},
            "binding":{"max_wall_time_s":slot["wall_s"],"chat_model":"probe","embedding_model":"embed"},
            "slots":[{"slot_id":sid, "unit_id":i//5, "public_execution":{"run_limits":{
                "max_attempts":slot["attempts"], "max_tokens":slot["budget_tokens"]}}}
                     for i, sid in enumerate(ids)]}
    monkeypatch.setattr(supervisor.contract, "validate_authorization", lambda *_: (plan, None))
    monkeypatch.setattr(supervisor.contract, "sha", lambda _: "synthetic")
    monkeypatch.setattr(supervisor, "terminate_group", lambda _: None)
    monkeypatch.setattr(supervisor, "require_group_exit", lambda _: None)
    now, starts = [0], []
    ledger_cost = supervisor.ledger_cost

    def run(at=0, fault="", duration=1, overhead=lambda _: 0, setup=None,
            terminal_write=None, claim_write=None, cleanup=0, continuation=False):
        if continuation:
            plan["stop_policy"] = supervisor.contract.CONTINUATION_STOP_POLICY
        def awake(_):
            if len(starts)+1 == at and fault == "power":
                raise PermissionError("synthetic power loss")

        def launch(cmd, **_):
            sid = cmd[-1]
            starts.append(now[0])
            folder = tmp_path / "runs" / sid
            folder.mkdir(parents=True)
            if len(starts) != at or fault != "missing":
                with sqlite3.connect(folder/"requests.sqlite") as db:
                    db.execute("CREATE TABLE attempts(attempt_id,context,state,response,model,reservation,usage,usage_status)")
                    db.execute("CREATE TABLE events(attempt_id,state,seq,detail)")
                    if len(starts) != at or fault not in ("unknown","over"):
                        db.execute("INSERT INTO attempts VALUES(0,'chat','parsed','ok','probe',7,?, 'known')",
                                   (json.dumps({"total_tokens":7}),))
                    if len(starts) == at and fault in ("unknown","over"):
                        db.execute("INSERT INTO attempts VALUES(1,'chat','parsed','ok','probe',1,?, 'known')",
                                   (json.dumps({"total_tokens":slot["budget_tokens"]}),))
                        db.execute("INSERT INTO attempts VALUES(2,?,?,?,?,1,NULL,'unknown')",
                                   ("chat","unknown",None,"probe") if fault == "unknown" else
                                   ("retrieval","parsed","ok","embed"))
                        if fault == "unknown":
                            db.execute("DELETE FROM attempts WHERE attempt_id=1")
            return SimpleNamespace(pid=123, returncode=0)

        def wait(_, deadline, *_args):
            if len(starts) == at and fault == "timeout":
                now[0] = deadline
                raise subprocess.TimeoutExpired("simulated", 0)
            if now[0] + duration >= deadline:
                now[0] = deadline
                raise subprocess.TimeoutExpired("clamped worker deadline", 0)
            now[0] += duration
            return 2 if len(starts) == at and fault == "failed" else 0

        def cost(path, **kw):
            now[0] += overhead(len(starts))
            return ledger_cost(path, **kw)

        monkeypatch.setattr(supervisor.subprocess, "Popen", launch)
        monkeypatch.setattr(supervisor, "verify_awake", awake)
        monkeypatch.setattr(supervisor, "wall_seconds", lambda: now[0])
        monkeypatch.setattr(supervisor, "wait_for_slot", wait)
        monkeypatch.setattr(supervisor, "ledger_cost", cost)
        atomic = supervisor.atomic_json
        def write(path, value):
            atomic(path, value)
            if path.name == "batch-status.json":
                if terminal_write and len(starts) == terminal_write[0] and value["runs"][len(starts)-1]["status"] == "COMPLETED":
                    now[0] += terminal_write[1]
                if claim_write and value["runs"][claim_write[0]-1]["status"] == "STARTED_WITHOUT_FINAL_STATUS":
                    now[0] += claim_write[1]
        monkeypatch.setattr(supervisor, "atomic_json", write)
        path, auth = tmp_path/"no-plan", tmp_path/"no-permission"
        if setup is None:
            rc = supervisor.execute_ready_batch(path, auth, plan, {}, {})
        else:
            def readiness(_):
                now[0] += setup
                return {}
            monkeypatch.setattr(supervisor, "gate", lambda: None)
            monkeypatch.setattr(supervisor, "check_readiness", readiness)
            @contextmanager
            def protected():
                try:
                    yield {}
                finally:
                    now[0] += cleanup
            monkeypatch.setattr(supervisor, "hold_awake", protected)
            rc = supervisor.execute_batch(path, auth)
        report = json.loads((tmp_path/"batch-status.json").read_text())
        print(json.dumps(dict(injected=fault or "clock_only", at=at, launch_times_s=starts,
                              wall_stops=[(r["slot_id"],r["wall_stop"]) for r in report["runs"] if "wall_stop" in r],
                              terminal=[r["status"] for r in report["runs"]],
                              elapsed_s=report["wall_elapsed_s"], rc=rc)))
        return rc, starts, report
    return run


@pytest.mark.parametrize("at", range(1,11))
def test_first_failed_slot_stops_every_remaining_slot(probe, at):
    rc, starts, report = probe(at, "failed")
    assert rc == 2 and len(starts) == at
    assert [r["status"] for r in report["runs"]] == (
        ["COMPLETED"]*(at-1) + ["FAILED"] + ["NOT_STARTED_BATCH_STOP"]*(10-at))


@pytest.mark.parametrize(("fault","expected"), [
    ("missing","ACCOUNTING_UNRESOLVED"), ("unknown","COMPLETED_WITH_UNRESOLVED_ACCOUNTING"),
    ("over","ACCOUNTING_BUDGET_EXCEEDED")])
def test_fifth_slot_accounting_stops_second_unit(probe, fault, expected):
    rc, starts, report = probe(5, fault)
    assert rc == 2 and len(starts) == 5 and report["runs"][4]["status"] == expected
    assert all(r["status"] == "NOT_STARTED_BATCH_STOP" for r in report["runs"][5:])


@pytest.mark.parametrize(("at","fault","launched","expected"), [
    (5,"timeout",5,"INTERRUPTED_WALL_LIMIT"), (6,"power",5,"INTERRUPTED_OR_LAUNCH_FAILED")])
def test_interruption_at_unit_boundary(probe, at, fault, launched, expected):
    rc, starts, report = probe(at, fault)
    assert rc == 2 and len(starts) == launched and report["runs"][at-1]["status"] == expected
    assert all(r["status"] == "NOT_STARTED_BATCH_STOP" for r in report["runs"][at:])


def test_clamp_fifth_worker_to_first_target_deadline(probe):
    rc, starts, report = probe(duration=1799, overhead=lambda i: 2 if i < 5 else int(i == 5))
    last = report["runs"][4]
    assert len(starts) == 5 and rc == 2 and report["wall_elapsed_s"] == 9001
    assert last["wall_stop"]["bound"] == "unit" and last["status"] == "INTERRUPTED_WALL_LIMIT"
    assert last["cost"]["known_tokens"] == 7
    assert all(r["status"] == "NOT_STARTED_BATCH_STOP" for r in report["runs"][5:])


@pytest.mark.parametrize(("position","overhead","elapsed","bound"), [
    (5,5,9000,"unit"), (5,9,9004,"unit"), (10,10,18000,"pilot"), (10,12,18002,"pilot")])
def test_late_ledger_never_promoted(probe, tmp_path, position, overhead, elapsed, bound):
    rc, starts, report = probe(duration=1799, overhead=lambda i: overhead if i == position else 0)
    last = report["runs"][position-1]
    assert len(starts) == position and rc == 2 and report["wall_elapsed_s"] == elapsed
    assert last["status"] == "COMPLETED_AFTER_WALL_LIMIT" and last["wall_stop"]["bound"] == bound
    assert last["exit_code"] == 0 and last["cost"]["known_tokens"] == 7
    assert (tmp_path/"runs"/last["slot_id"]/"requests.sqlite").is_file()
    assert all(r["status"] == "NOT_STARTED_BATCH_STOP" for r in report["runs"][position:])


def test_just_inside_each_budget_succeeds(probe):
    rc, starts, report = probe(duration=1799, overhead=lambda i: 4.5 if i in (5,10) else 0)
    assert rc == 0 and len(starts) == 10 and report["wall_elapsed_s"] == 17999
    assert all(r["status"] == "COMPLETED" for r in report["runs"])


@pytest.mark.parametrize(("setup","bound"), [(9000,"unit"),(18001,"pilot")])
def test_setup_consumes_first_target_and_pilot_allowances(probe, setup, bound):
    rc, starts, report = probe(setup=setup)
    assert rc == 2 and not starts and report["wall_elapsed_s"] == setup
    assert report["runs"][0]["wall_stop"]["bound"] == bound
    assert all(r["status"] == "NOT_STARTED_BATCH_STOP" for r in report["runs"][1:])


def test_expired_during_claim_does_not_launch_worker(probe):
    rc, starts, report = probe(claim_write=(1,1800))
    assert rc == 2 and not starts and report["runs"][0]["status"] == "NOT_STARTED_WALL_LIMIT"


@pytest.mark.parametrize(("pos","delay","bound"), [(5,5,"unit"), (10,12,"pilot")])
def test_status_commit_is_not_free_time(probe, pos, delay, bound):
    rc, starts, report = probe(duration=1799, terminal_write=(pos,delay))
    last = report["runs"][pos-1]
    assert rc == 2 and len(starts) == pos and last["wall_stop"]["bound"] == bound
    assert last["cost"]["known_tokens"] == 7 and last["status"] == "COMPLETED_AFTER_WALL_LIMIT"


def test_host_cleanup_is_charged_before_success(probe):
    rc, starts, report = probe(duration=1799, setup=0, cleanup=10)
    assert len(starts) == 10 and rc == 2 and report["wall_elapsed_s"] == 18000
    assert report["runs"][-1]["wall_stop"]["bound"] == "pilot"


def test_elapsed_includes_host_cleanup_after_early_failure(probe):
    rc, starts, report = probe(1, "failed", setup=2, cleanup=7)
    assert len(starts) == 1 and rc == 2 and report["wall_elapsed_s"] == 10
    assert report["runs"][0]["cost"]["known_tokens"] == 7
    assert all(r["status"] == "NOT_STARTED_BATCH_STOP" for r in report["runs"][1:])


def test_continuation_keeps_slot_isolation_but_cannot_extend_pilot(probe):
    rc, starts, report = probe(5, "failed", duration=1799, overhead=lambda i: 10 if i == 10 else 0,
                               continuation=True)
    assert len(starts) == 10 and rc == 2 and report["runs"][4]["status"] == "FAILED"
    assert report["runs"][-1]["status"] == "COMPLETED_AFTER_WALL_LIMIT"
    assert report["runs"][-1]["wall_stop"]["bound"] == "pilot"
