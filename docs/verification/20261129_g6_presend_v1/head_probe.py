"""One-shot metadata only: 12 unauthenticated HEADs, including two labeled injected dials."""
import json
from pathlib import Path
import socket
import sys
import time

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path[:0] = [str(ROOT), str(ROOT/"src")]
from scripts.g6_presend_transport import PreSendBackend, attach_to_fresh_client, wall_seconds
from responsivegpt.application.g6_cloud_runtime import G6_BASE_URL, direct_http_client


class InjectedTimeout:
    def settimeout(self, seconds):
        self.seconds = seconds

    def connect(self, address):
        time.sleep(self.seconds)
        raise TimeoutError("local fixture; no network traffic for this dial")

    def close(self):
        pass


def main():
    end = wall_seconds() + 90
    def guard():
        if wall_seconds() >= end:
            raise TimeoutError("HEAD study window ended")
    with (HERE/"head.jsonl").open("x") as out:
        for cycle in range(1,7):
            inject = cycle in (2,5)
            rows = []
            backend = PreSendBackend(guard=guard, record=rows.append)
            if inject:
                def first(*_):
                    backend.socket_factory = socket.socket
                    return InjectedTimeout()
                backend.socket_factory = first
            with direct_http_client(5) as client:
                attach_to_fresh_client(client, backend)
                for number in (1,2):
                    guard()
                    rows.clear()
                    client.cookies.clear()
                    req = client.build_request("HEAD", G6_BASE_URL+"/chat/completions")
                    if (str(req.url) != "https://api.highwayapi.ai/openai/chat/completions" or req.content or
                            any(k in req.headers for k in ("authorization","cookie","proxy-authorization"))):
                        raise PermissionError("Unsafe HEAD")
                    start = wall_seconds()
                    row = dict(cycle=cycle, request=number, injected_first_dial=inject and number==1,
                               method="HEAD", status=None)
                    try:
                        with backend.sending(f"head-{cycle}-{number}",end):
                            response = client.send(req)
                            row["status"]=response.status_code
                            response.close()
                    except Exception as exc:
                        row["error"]=type(exc).__name__
                    row.update(elapsed_ms=round(1000*(wall_seconds()-start),2),trace=rows)
                    print(json.dumps(row),file=out,flush=True)
                    print(cycle,number,row.get("error") or row["status"],row["elapsed_ms"],flush=True)
            if cycle < 6:
                time.sleep(6)


if __name__ == "__main__":
    main()
