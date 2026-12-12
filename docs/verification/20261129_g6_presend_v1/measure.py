"""Export selected, sanitized observations from real HTTP serialization and SQLite events."""
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path[:0] = [str(ROOT), str(ROOT/"src")]
from openai import APIStatusError
from tests.test_g6_presend_transport import fixture, RequestUnresolved


def observe(faults, tls):
    with fixture(faults, tls) as (wire, ledger, model):
        try:
            result = model.complete_json("fixture", "public")
            assert result == {"ok": True}
            outcome = "parsed"
        except (RequestUnresolved, APIStatusError) as exc:
            outcome = type(exc).__name__
        row, = ledger.rows()
        events = [r[0] for r in ledger.db.execute("select state from events order by seq")]
        return dict(faults=faults, tls_timeout=tls, result=outcome,
                    tcp_dial_budgets_s=[v for _,v in wire.connects],
                    simulated_wire_post_headers=len(wire.posts),simulated_wire_body_writes=wire.body_writes,
                    sdk_ledger_events=events,ledger_state=row["state"],
                    known_tokens=ledger.summary()["known_tokens"],reserved_tokens=ledger.summary()["reserved_tokens"],
                    journal=[json.loads(s) for s in (ledger.path.parent/"g6-presend-dials.jsonl").read_text().splitlines()])


with (HERE/"faults.jsonl").open("x") as out:
    for faults,tls,dials,posts,state in [
        (["ok"],False,1,1,"parsed"),(["timeout","ok"],False,2,1,"parsed"),
        (["timeout","timeout"],False,2,0,"unknown"),(["refused"],False,1,0,"unknown"),
        (["ok"],True,1,0,"unknown"),(["partial_write"],False,1,1,"unknown"),
        (["lost_response"],False,1,1,"unknown"),([429],False,1,1,"unknown"),([503],False,1,1,"unknown")]:
        observed=observe(faults,tls)
        print(json.dumps(observed),file=out,flush=True)
        assert (len(observed["tcp_dial_budgets_s"]),observed["simulated_wire_post_headers"],observed["ledger_state"]) == (dials,posts,state)
        assert observed["sdk_ledger_events"].count("dispatch_started") == 1
