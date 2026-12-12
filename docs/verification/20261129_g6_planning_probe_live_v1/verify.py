"""Read-only reconciliation of the authorized G6 panel; no SDK sends."""
from collections import Counter, defaultdict
from contextlib import closing
from decimal import Decimal
import json
from pathlib import Path
import socket
import sqlite3
import statistics
import sys
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2] / "scripts"))
import run_g6_planning_probe_batch as batch


def verify(archive):
    run = batch.LIVE / "batch"
    plan, states = batch.contract(archive, batch.LIVE, "live")
    batch.approval(batch.LIVE, plan)
    report = batch.inspect(plan, states, batch.LIVE)
    check = batch.probe.check
    check(report == json.loads((run / "summary.json").read_bytes()), "terminal report differs from ledger")
    check(report["plan_sha256"] == "1b8125ab04eae4734c9cb36ffb84282bdbcc36646eb103aac8d41bb519cbe0c2",
          "wrong authorized plan")
    with closing(sqlite3.connect((run/"requests.sqlite").as_uri()+"?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        db.execute("BEGIN")
        attempts = list(db.execute("select * from attempts order by rowid"))
        events = defaultdict(list)
        times = []
        for r in db.execute("select * from events where attempt_id is not null order by seq"):
            events[r["attempt_id"]].append(r["state"])
            times.append(r["occurred_at"])
        check(len(attempts) == report["ledger_attempts"] <= plan["limits"]["max_attempts"], "request budget mismatch")
        usage = Counter()
        outcome = Counter()
        by_key = defaultdict(dict)
        response_ids = set()
        latencies = []
        for d, a, recorded in zip(plan["draws"], attempts, report["draws"]):
            seq = events[a["attempt_id"]]
            outcome[a["state"]] += 1
            check(seq.count("dispatch_started") <= 1 and seq[0] == "prepared", "repeated dispatch")
            used = json.loads(a["usage"]) if a["usage"] else None
            if used is not None:
                usage.update(used)
            if a["state"] != "parsed":
                continue
            check(seq == ["prepared", "dispatch_started", "response_recorded", "parsed"], "bad parsed lifecycle")
            pid, bias = batch.response(a, states[d["key"]][1])
            _, _, obs, pref = states[d["key"]]
            accel = batch.probe.controller(obs, pref, bias=bias)["final_accel_mps2"]
            check((pid,bias,accel) == (recorded["provider_id"],recorded["bias"],recorded["accel"])
                  and pid not in response_ids, "identity, controller or response reuse")
            response_ids.add(pid)
            by_key[d["key"]][d["arm"]] = (Decimal(str(bias)), Decimal(str(accel)))
            if a["latency_status"] == "observed":
                latencies.append(a["latency_ms"])
    check(usage["total_tokens"] == report["known_tokens"] and report["known_tokens"]+report["reserved_tokens"] <= batch.CAP,
          "token reconciliation")
    summary = {}
    cases = []
    for d in plan["draws"]:
        if d["arm"] != "repeat":
            continue
        vals = by_key[d["key"]]
        row = dict(unit=d["unit"],phase=d["phase"],repeat_of=d["condition"],key=d["key"])
        for metric, idx in (("bias",0),("accel",1)):
            for name, left, right in (("plan", "on", "off"), ("repeat", "repeat", d["condition"])):
                row[f"{metric}_{name}"] = (vals[left][idx] - vals[right][idx] if left in vals and right in vals else None)
        cases.append(row)
    for metric in ("bias","accel"):
        keys = [f"{metric}_{c}" for c in ("plan","repeat")]
        info = {}
        for key in keys:
            vals = [abs(r[key]) for r in cases if r[key] is not None]
            info[key] = dict(observed=len(vals),nonzero=sum(v != 0 for v in vals),
                             median_abs=float(statistics.median(vals)) if vals else None)
        diffs = [abs(r[keys[0]])-abs(r[keys[1]]) for r in cases if all(r[k] is not None for k in keys)]
        info["abs_plan_vs_repeat"] = dict(greater=sum(v>0 for v in diffs), equal=sum(v==0 for v in diffs),
                                          less=sum(v<0 for v in diffs))
        for attr in ("plan","repeat"):
            vals = [u["on_minus_off" if attr == "plan" else "repeat_minus_original"]["mean_abs"][metric]
                    for u in report["units"]]
            observed = [v for v in vals if v is not None]
            info[attr+"_unit_mean_abs"] = statistics.mean(observed) if observed else None
        summary[metric] = info
    return dict(scope="authorized_g6_development_only", status=report["status"], units=len(report["units"]),
                case_slots=len(cases), unavailable=report["unavailable"], attempts=dict(outcome),
                exposure=report["external_dispatches"], not_started=report["not_started"],
                provider_response_ids=len(response_ids), usage=dict(usage), reserved=report["reserved_tokens"],
                first_event_utc=times[0] if times else None, last_event_utc=times[-1] if times else None,
                median_valid_latency_ms=statistics.median(latencies) if latencies else None,
                summary=summary, by_unit=report["units"], cases=[
                    {k:float(v) if isinstance(v,Decimal) else v for k,v in row.items()} for row in cases])


if __name__ == "__main__":
    with patch.object(socket,"socket",side_effect=AssertionError("no network")) as guard:
        results = verify(Path(sys.argv[1]).resolve())
        guard.assert_not_called()
    if len(sys.argv) == 3:
        batch.probe.save_new(Path(sys.argv[2]),results)
    else:
        print(json.dumps(results,indent=2))
