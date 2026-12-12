"""Fixed synthetic scenarios: native request rows, local money transactions, no transport."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from threading import Barrier

from scripts.audit_g6_dev04_criteria import require
from scripts.audit_g6_development_exposure import guard
from scripts.g6_dev05_spend_fixture import ARMS, MODEL, UNITS, VERSION, Book, SpendHold, Terms


A, B = UNITS
X, Y = ARMS[:2]


def prepare(book, unit, arm, role, key, *, tokens=14, output=4):
    with closing(book.fixture_ledger(unit, arm)) as ledger:
        return ledger.prepare(logical_key=key, context="synthetic", phase="fixture", model=MODEL,
                              identity=book.identity(ledger,key,role), reservation=tokens,
                              request={"model":MODEL,"max_completion_tokens":output})["attempt_id"]


def reserve(book, unit, arm, role, key):
    with closing(book.fixture_ledger(unit, arm)) as ledger:
        try:
            return book.reserve(ledger, unit, arm, role, key)
        except SpendHold as exc:
            return str(exc)


def settle(ledger, attempt, prompt, completion, total=None):
    ledger.dispatch(attempt)  # advances only the native SQLite state, not an SDK call
    usage = dict(prompt_tokens=prompt, completion_tokens=completion,
                 total_tokens=prompt+completion if total is None else total)
    ledger.record_response(attempt, {"synthetic":True}, usage=usage)


def check():
    scenarios = {}
    with TemporaryDirectory(prefix="dev05-synthetic-") as t:
        def fresh(name, slot, unit, pilot):
            root = Path(t)/name
            root.mkdir()
            return Book(root, Terms(2,5,slot,unit,pilot), create=True)

        book = fresh("race", 60, 90, 150)
        for role in ("fast","slow"):
            prepare(book,A,X,role,role)
        barrier = Barrier(2, timeout=5)
        def compete(role):
            independent = Book(book.root,book.terms)
            with closing(independent.fixture_ledger(A,X)) as ledger:
                barrier.wait()
                try:
                    return independent.reserve(ledger,A,X,role,role)
                except SpendHold as exc:
                    return str(exc)
        with ThreadPoolExecutor(max_workers=2) as workers:
            results = list(workers.map(compete, ("fast","slow")))
        require(results.count(40) == results.count("slot_cap") == 1, "both roles spent the same headroom")
        scenarios["concurrent_roles"] = book.summary()

        for name, (unit,arm), limits in (("unit_cap",(A,Y),(50,75,140)),
                                         ("pilot_cap",(B,X),(45,65,75))):
            book = fresh(name,*limits)
            prepare(book,A,X,"fast","first")
            prepare(book,unit,arm,"slow","next")
            require(reserve(book,A,X,"fast","first") == 40 and reserve(book,unit,arm,"slow","next") == name,
                    "multi-level cap not enforced: "+name)
            scenarios[name] = book.summary()

        book = fresh("exact",40,80,80)
        attempt = prepare(book,A,X,"fast","first")
        require(reserve(book,A,X,"fast","first") == 40, "exact cap should fit")
        with closing(book.fixture_ledger(A,X)) as ledger:
            settle(ledger,attempt,5,1)
            for _ in range(2):
                require(book.reconcile(ledger,A,X,"fast","first") == "settled", "settlement failed")
        prepare(book,A,X,"slow","next",tokens=8,output=3)
        require(reserve(book,A,X,"slow","next") == 25, "incorrect settled headroom")
        scenarios["known_plus_held_at_cap"] = book.summary()

        book = fresh("uncertain",50,100,200)
        attempt = prepare(book,A,X,"fast","ambiguous")
        require(reserve(book,A,X,"fast","ambiguous") == 40, "missing reservation")
        with closing(book.fixture_ledger(A,X)) as ledger:
            ledger.dispatch(attempt)
            ledger.record_unknown(attempt, TimeoutError("synthetic"))
            try:
                book.reconcile(ledger,A,X,"fast","ambiguous")
            except SpendHold as exc:
                require(str(exc) == "unresolved_usage", "unexpected halt")
            else:
                raise ValueError("unknown usage released")
        book = Book(book.root,book.terms)
        prepare(book,B,Y,"slow","later")
        require(reserve(book,B,Y,"slow","later") == "pilot_halted:unresolved_usage", "restart erased halt")
        scenarios["unknown_after_reopen"] = book.summary()

        book = fresh("worker_gap",50,100,200)
        attempt = prepare(book,A,X,"slow","lost")
        require(reserve(book,A,X,"slow","lost") == 40, "missing slow reservation")
        with closing(book.fixture_ledger(A,X)) as ledger:
            ledger.dispatch(attempt)
            ledger.recover()  # native crash recovery marks unknown; no call to Book.reconcile
        book = Book(book.root,book.terms)
        prepare(book,B,X,"fast","other-unit")
        require(reserve(book,B,X,"fast","other-unit") == "unresolved_usage", "stale worker escaped halt")
        scenarios["unreconciled_worker_loss"] = book.summary()

    return dict(schema=VERSION, result="PASS_SYNTHETIC_RESERVATION_ONLY", unit_of_account="synthetic_nano_USD",
                input_rate=2, output_rate=5, limits_by_scenario=dict(concurrent_roles=[60,90,150],
                unit_cap=[50,75,140],pilot_cap=[45,65,75],known_plus_held_at_cap=[40,80,80],
                unknown_after_reopen=[50,100,200],unreconciled_worker_loss=[50,100,200]),
                scenarios=scenarios, dispatchable=False,
                actual_pilot_usd_cap=None, authorized_usd=0, authorized_requests=0, model_calls=0,
                research_slots=0, new_qualified_pairs=0, formal_N=None)


if __name__ == "__main__":
    if len(sys.argv) != 1:
        raise SystemExit("Fixed synthetic fixture only; no arguments accepted.")
    sys.addaudithook(guard)
    print(json.dumps(check(), indent=2, sort_keys=True, allow_nan=False))
