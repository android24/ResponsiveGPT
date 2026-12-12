"""Offline terminal audit, or three independent credential-free HEAD observations."""
import argparse
from contextlib import closing
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
from pathlib import Path
import shutil
import sqlite3
from statistics import median
import subprocess
import tempfile
import time


HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
SOURCE = HERE.with_name("20261129_g6_r4_unit2_dispatch_v1")
SLOT = ROOT / "docs/plans/20261129_g6_r4_unit2_dispatch_v1/runs/dev-cloud-r4-0002__fixed_profile"
SOURCE_HASH = "c438667bb0e4da7de7a889bd2e62933ca3674caa9353f8b7699f79f252fcf5d2"
URL = "https://api.highwayapi.ai/openai/chat/completions"
SHANGHAI = timezone(timedelta(hours=8))


def digest(p):
    return sha256(p.read_bytes()).hexdigest()


def check(value, message):
    if not value:
        raise ValueError(message)


def stamp(utc):
    return datetime.fromisoformat(utc).astimezone(SHANGHAI).isoformat()


def audit():
    manifest_path = SOURCE / "manifest.json"
    check(digest(manifest_path) == SOURCE_HASH, "source manifest mismatch")
    manifest = json.loads(manifest_path.read_bytes())
    for group, base in (("files", SOURCE), ("raw", ROOT), ("implementation", ROOT)):
        for name, expected in manifest[group].items():
            check(digest(base / name) == expected, f"hash mismatch: {name}")
    old = json.loads((SOURCE / "review.json").read_bytes())
    aid = old["unresolved_attempt"]
    with tempfile.TemporaryDirectory() as folder:
        for name in ("requests.sqlite", "requests.sqlite-wal"):
            copy = Path(shutil.copyfile(SLOT / name, Path(folder) / name))
            check(digest(copy) == manifest["raw"][str((SLOT / name).relative_to(ROOT))], name)
        with closing(sqlite3.connect(Path(folder) / "requests.sqlite")) as db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA query_only=ON")
            check(db.execute("PRAGMA quick_check").fetchone()[0] == "ok", "ledger corrupt")
            unknown = db.execute("""SELECT attempt_id,context,phase,model,reservation,
                 response IS NOT NULL AS has_response,usage IS NOT NULL AS has_usage
                 FROM attempts WHERE state='unknown'""").fetchall()
            check(len(unknown) == 1 and unknown[0]["attempt_id"] == aid, "unknown identity")
            u = dict(unknown[0])
            check(not u["has_response"] and not u["has_usage"], "response/usage unexpectedly present")
            timeline = [dict(state=r[0], utc=r[1], shanghai=stamp(r[1])) for r in db.execute(
                "SELECT state,occurred_at FROM events WHERE attempt_id=? ORDER BY seq", (aid,))]
            # Bound the account lookup to the failed request and nearby traffic. Do not
            # export response content; the provider, not the local UUID, owns billing.
            start = datetime.fromisoformat(timeline[0]["utc"]) - timedelta(seconds=30)
            end = datetime.fromisoformat(timeline[-1]["utc"]) + timedelta(seconds=30)
            nearby = [dict(utc=r[0], shanghai=stamp(r[0]), context=r[1], state=r[2],
                           known_tokens=r[3], attempt_local=r[4]) for r in db.execute("""
                 SELECT e.occurred_at,a.context,a.state,json_extract(a.usage,'$.total_tokens'),a.attempt_id
                 FROM attempts a JOIN events e USING(attempt_id)
                 WHERE a.model=? AND e.state='prepared' AND e.occurred_at BETWEEN ? AND ?
                 ORDER BY e.seq""", (u["model"], start.isoformat(), end.isoformat()))]
            states = [dict(r) for r in db.execute("""SELECT state,count(*) AS requests,
                  sum(json_extract(usage,'$.total_tokens')) AS known_tokens
                  FROM attempts WHERE model=? GROUP BY state ORDER BY state""", (u["model"],))]
    connections = {}
    last = []
    for role in ("fast", "slow"):
        trace = [json.loads(s) for s in (SLOT / f"g6-connection-{role}.jsonl").read_text().splitlines()]
        tcp_ms = [r["duration_ns"] / 1e6 for r in trace if (r["phase"], r["event"]) == ("tcp", "completed")]
        connections[role] = dict(sdk_sends=sum(r["phase"] == "sdk_send" and r["event"] == "started" for r in trace),
                                 tcp_completed=len(tcp_ms),
                                 tcp_failed=sum(r["phase"] == "tcp" and r["event"] == "failed" for r in trace),
                                 tcp_success_ms_min_median_max=[round(f(tcp_ms), 3) for f in (min, median, max)] if tcp_ms else [])
        last.extend(dict(role=role, phase=r["phase"], event=r["event"], ms=r.get("duration_ns", 0)/1e6
                         if "duration_ns" in r else None) for r in trace if r.get("attempt_id") == aid)
    check([(x["phase"], x["event"]) for x in last] == [
        ("sdk_send","started"), ("dns","started"), ("dns","completed"), ("tcp","started"), ("tcp","failed")],
        "not a pre-TLS TCP stop")
    check(sum(r["requests"] for r in states) == sum(r["sdk_sends"] for r in connections.values())
          == old["first_slot"]["chat"], "ledger/trace send mismatch")
    check(sum(r["known_tokens"] or 0 for r in states) == old["first_slot"]["known_cloud_tokens"]
          and u["reservation"] == old["first_slot"]["unknown_usage_cloud_reservation"], "token mismatch")
    return dict(source_manifest_sha256=SOURCE_HASH, verified={k:len(manifest[k]) for k in ("files","raw","implementation")},
                unknown=u, lifecycle=timeline, account_lookup_window_shanghai=[stamp(start.isoformat()), stamp(end.isoformat())],
                nearby_preparations_same_model=nearby, same_model_ledger=states, traced_connections=connections,
                unknown_trace=last, billing_status="UNRESOLVED_NO_PROVIDER_RECORD", retry_allowed=False)


def probes():
    # No curlrc, proxy, auth, body, redirects, retries, or shared connection pool.
    fields = ["http_code", "time_namelookup", "time_connect", "time_appconnect", "time_total", "num_connects"]
    observations = []
    for i in range(3):
        if i:
            time.sleep(2)
        start = datetime.now(timezone.utc).isoformat()
        proc = subprocess.run(["/usr/bin/curl", "-q", "--noproxy", "*", "--proto", "=https",
            "--http1.1", "--head", "--silent", "--output", "/dev/null", "--connect-timeout", "5",
            "--max-time", "8", "--retry", "0", "--write-out", " ".join("%{" + f + "}" for f in fields),
            URL], capture_output=True, text=True, timeout=12, check=False)
        values = proc.stdout.split()
        check(len(fields) == len(values), "unexpected curl timing output")
        observations.append(dict(start_shanghai=stamp(start), exit_code=proc.returncode,
                                 **dict(zip(fields, values))))
    return dict(url=URL, method="HEAD", credentials=False, measurement="curl cumulative seconds since start",
                observations=observations, model_calls=0)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("mode", choices=("offline", "head"))
    p.add_argument("--save", action="store_true")
    args = p.parse_args()
    dest = HERE / (args.mode + ".json")
    if args.save and dest.exists():
        p.error(f"output already exists: {dest.name}")
    out = audit() if args.mode == "offline" else probes()
    result = json.dumps(out, indent=2, allow_nan=False) + "\n"
    if args.save:
        with dest.open("x") as f:
            f.write(result)
    print(result, end="")
