"""Measure only the bound G6 HEAD path; never read credentials or send a POST."""
import json
import sys
import time
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2] / "src"))
from responsivegpt.application.g6_cloud_runtime import (
    G6_BASE_URL, G6_CONNECT_TIMEOUT_S, direct_http_client,
)


def now():
    return datetime.now(ZoneInfo("Asia/Shanghai")).isoformat(timespec="milliseconds")


def head(client, cycle, mode):
    starts, phases = {}, []
    record = {"cycle": cycle, "mode": mode, "at": now(), "status": None}
    started = time.monotonic()

    def trace(name, _info):
        phase, event = name.rsplit(".", 1)
        if event == "started":
            starts[phase] = time.monotonic()
        elif phase in starts and event in ("failed", "complete"):
            phases.append({"phase": phase, "event": event,
                           "ms": round(1000 * (time.monotonic() - starts.pop(phase)), 2)})

    client.cookies.clear()
    req = client.build_request("HEAD", G6_BASE_URL + "/chat/completions")
    if req.content or any(k in req.headers for k in ("authorization", "proxy-authorization", "cookie")):
        raise RuntimeError("metadata-only contract violated")
    req.extensions["trace"] = trace
    try:
        response = client.send(req)
        try:
            record["status"] = response.status_code
        finally:
            response.close()
    except httpx.HTTPError as exc:
        record["error"] = type(exc).__name__
    record.update(elapsed_ms=round(1000 * (time.monotonic() - started), 2), phases=phases)
    return record


def main():
    if G6_BASE_URL != "https://api.highwayapi.ai/openai" or G6_CONNECT_TIMEOUT_S != 5:
        raise RuntimeError("gateway contract changed")
    with (HERE / "head.jsonl").open("x") as out:
        for cycle in range(1, 9):
            with direct_http_client(G6_CONNECT_TIMEOUT_S) as client:
                modes = ["new_client", "immediate"] + (["after_7s"] if cycle in (2, 5, 8) else [])
                for mode in modes:
                    if mode == "after_7s":
                        time.sleep(7)
                    row = head(client, cycle, mode)
                    print(json.dumps(row), file=out, flush=True)
                    print(cycle, mode, row.get("error", row["status"]), row["elapsed_ms"], flush=True)
            if cycle < 8:
                time.sleep(8)


if __name__ == "__main__":
    main()
