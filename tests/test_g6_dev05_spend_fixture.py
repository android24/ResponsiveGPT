from contextlib import closing
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
import sqlite3
from threading import Barrier

import pytest

from scripts import check_g6_dev05_spend_fixture as probe
from scripts.g6_dev05_spend_fixture import Book, MODEL, SpendHold, Terms


A, B, X, Y = probe.A, probe.B, probe.X, probe.Y
TERMS = Terms(2,5,60,90,150)


@pytest.fixture
def book(tmp_path):
    return Book(tmp_path,TERMS,create=True)


def test_shared_gate_scenarios():
    result = probe.check()
    assert not result["dispatchable"] and result["actual_pilot_usd_cap"] is None
    for name, stop in (("concurrent_roles","slot_cap"),("unit_cap","unit_cap"),("pilot_cap","pilot_cap"),
                       ("unknown_after_reopen","unresolved_usage"),("unreconciled_worker_loss","unresolved_usage")):
        assert result["scenarios"][name] == dict(attempts=1, known=0, reserved=40, stop=stop)
    assert result["scenarios"]["known_plus_held_at_cap"] == dict(attempts=2, known=15, reserved=25, stop=None)


@pytest.mark.parametrize("terms", [None, {}, "old approval"])
def test_no_book_without_bound_terms(tmp_path, terms):
    with pytest.raises(ValueError, match="explicit"):
        Book(tmp_path,terms,create=True)
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("change", [
    dict(slot_cap=True),dict(unit_cap=0),dict(pilot_cap=-1),dict(input_rate=1.1),dict(output_rate=1),
    dict(slot_cap=91),dict(unit_cap=151),dict(input_rate=None),
])
def test_invalid_policy(change):
    with pytest.raises(ValueError):
        replace(TERMS, **change)


@pytest.mark.parametrize("change",[dict(input_rate=1),dict(output_rate=6),dict(slot_cap=59),
                                   dict(unit_cap=89),dict(pilot_cap=149)])
def test_cannot_change_tariff_or_reallocate_caps(book, change):
    with pytest.raises(ValueError, match="terms changed"):
        Book(book.root,replace(TERMS,**change))
    with pytest.raises(FileExistsError):
        Book(book.root,TERMS,create=True)
    assert not book.summary()["attempts"]


def test_missing_book_does_not_silently_start_another_batch(tmp_path):
    with pytest.raises(sqlite3.OperationalError):
        Book(tmp_path,TERMS)
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("fault", ["other_role","other_arm","other_unit","foreign_model","model_disagreement",
                                  "short_reservation","bad_output","not_prepared"])
def test_native_owner_role_model_and_envelope_are_bound(book, fault):
    with closing(book.fixture_ledger(A,X)) as ledger:
        model = "unpriced-local" if fault=="foreign_model" else MODEL
        attempt = ledger.prepare(logical_key="r",phase="fixture",context="t",model=model,
                identity=book.identity(ledger,"r","fast"),reservation=2 if fault=="short_reservation" else 14,
                request=dict(model="foreign" if fault=="model_disagreement" else model,
                             max_completion_tokens=False if fault=="bad_output" else 4))["attempt_id"]
        if fault == "not_prepared":
            ledger.dispatch(attempt)
        with pytest.raises((ValueError,SpendHold)):
            book.reserve(ledger,B if fault=="other_unit" else A,Y if fault=="other_arm" else X,
                         "slow" if fault=="other_role" else "fast","r")
    assert book.summary()["reserved"] == 0 and book.summary()["stop"] is not None


def test_replay_is_not_an_additional_permit(book):
    probe.prepare(book,A,X,"fast","r")
    assert probe.reserve(book,A,X,"fast","r") == 40
    assert probe.reserve(book,A,X,"fast","r") == "duplicate_attempt"
    assert Book(book.root,TERMS).summary() == dict(attempts=1,known=0,reserved=40,stop="duplicate_attempt")


@pytest.mark.parametrize("terminal", ["inflight","no_usage","bad_usage","known","overrun"])
def test_reconciliation_keeps_unknowns_charges_all_known_tokens(book, terminal):
    attempt = probe.prepare(book,A,X,"fast","r")
    assert probe.reserve(book,A,X,"fast","r") == 40
    with closing(book.fixture_ledger(A,X)) as ledger:
        if terminal in ("no_usage","bad_usage"):
            ledger.dispatch(attempt)
            ledger.record_response(attempt, {}, usage=None if terminal=="no_usage" else {"total_tokens":4})
            with pytest.raises(SpendHold,match="unresolved_usage"):
                book.reconcile(ledger,A,X,"fast","r")
            assert book.summary()["reserved"] == 40
        elif terminal == "inflight":
            for phase in ("prepared","dispatch_started"):
                if phase=="dispatch_started":
                    ledger.dispatch(attempt)
                assert Book(book.root,TERMS).reconcile(ledger,A,X,"fast","r") == "reserved"
            assert book.summary()["reserved"] == 40
        elif terminal == "known":
            probe.settle(ledger,attempt,3,1,total=6)  # two unclassified tokens billed at output rate
            probe.prepare(book,B,X,"slow","next")
            assert probe.reserve(book,B,X,"slow","next") == "reconciliation_required"
            assert book.summary()["reserved"] == 40
            for _ in range(2):
                assert book.reconcile(ledger,A,X,"fast","r") == "settled"
            assert book.summary() == dict(attempts=1,known=21,reserved=0,stop=None)
            assert probe.reserve(book,B,X,"slow","next") == 40
        else:
            probe.settle(ledger,attempt,30,5)
            with pytest.raises(SpendHold,match="observed_overrun"):
                book.reconcile(ledger,A,X,"fast","r")
            assert book.summary() == dict(attempts=1,known=85,reserved=0,stop="observed_overrun")
            probe.prepare(book,B,Y,"slow","next")
            assert probe.reserve(book,B,Y,"slow","next") == "pilot_halted:observed_overrun"


def test_late_settlement_never_reopens_a_stopped_batch(book):
    attempt = probe.prepare(book,A,X,"fast","first")
    assert probe.reserve(book,A,X,"fast","first") == 40
    probe.prepare(book,A,X,"slow","second")
    assert probe.reserve(book,A,X,"slow","second") == "slot_cap"
    with closing(book.fixture_ledger(A,X)) as ledger:
        probe.settle(ledger,attempt,5,1)
        assert book.reconcile(ledger,A,X,"fast","first") == "settled"
    assert Book(book.root,TERMS).summary() == dict(attempts=1,known=15,reserved=0,stop="slot_cap")


def test_missing_slot_journal_stops_other_unit_without_refund(book):
    probe.prepare(book,A,X,"fast","r")
    assert probe.reserve(book,A,X,"fast","r") == 40
    (book.root/f"{A}__{X}.sqlite").rename(book.root/"preserved-slot.sqlite")
    probe.prepare(book,B,Y,"slow","s")
    assert probe.reserve(book,B,Y,"slow","s") == "unverifiable_open_reservation"
    assert book.summary()["reserved"] == 40 and not (book.root/f"{A}__{X}.sqlite").exists()


def test_exact_unit_and_batch_boundary(tmp_path):
    book = Book(tmp_path,Terms(2,5,40,80,120),create=True)
    for unit,arm in [(A,X),(A,Y),(B,X)]:
        probe.prepare(book,unit,arm,"fast","r")
        assert probe.reserve(book,unit,arm,"fast","r") == 40
    assert book.summary() == dict(attempts=3,known=0,reserved=120,stop=None)


@pytest.mark.parametrize("unit,arm,terms,reason", [
    (A,Y,Terms(2,5,50,75,140),"unit_cap"),
    (B,X,Terms(2,5,45,65,75),"pilot_cap"),
])
def test_atomic_parent_limits_across_slot_databases(tmp_path, unit, arm, terms, reason):
    book = Book(tmp_path,terms,create=True)
    contenders = [(A,X,"fast","a"),(unit,arm,"slow","b")]
    for args in contenders:
        probe.prepare(book,*args)
    ready = Barrier(2,timeout=5)
    def compete(args):
        independent = Book(tmp_path,terms)
        ready.wait()
        return probe.reserve(independent,*args)
    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(compete, contenders))
    assert outcomes.count(40) == outcomes.count(reason) == 1
    assert book.summary() == dict(attempts=1,known=0,reserved=40,stop=reason)


def test_corrupt_known_response_cannot_release_reservation(book):
    attempt = probe.prepare(book,A,X,"fast","r")
    assert probe.reserve(book,A,X,"fast","r") == 40
    with closing(book.fixture_ledger(A,X)) as ledger:
        probe.settle(ledger,attempt,3,1)
        ledger.db.execute("UPDATE attempts SET response_sha256='wrong' WHERE attempt_id=?", (attempt,))
        with pytest.raises(SpendHold, match="invalid_usage"):
            book.reconcile(ledger,A,X,"fast","r")
    assert book.summary() == dict(attempts=1,known=0,reserved=40,stop="invalid_usage")
