"""DNS, TCP and verified TLS only. Never imports the project, loads keys or sends HTTP."""
from datetime import datetime, timedelta, timezone
import ipaddress
import json
import os
import platform
import re
import socket
import ssl
import subprocess
import sys
import time

import httpcore
from httpcore._backends.sync import SyncStream
import httpx

HOST = "api.highwayapi.ai"
PORT = 443
TZ = timezone(timedelta(hours=8))


def now():
    return datetime.now(TZ).isoformat(timespec="milliseconds")


def ms(start):
    return round(1000 * (time.monotonic() - start), 3)


def route_class(family, ip):
    try:
        route = subprocess.run(["/sbin/route", "-n", "get", "-inet6" if family == socket.AF_INET6 else "-inet", ip],
                               text=True, capture_output=True, timeout=2, check=True)
        m = re.search(r"^\s*interface:\s*([A-Za-z]+)\d*\s*$", route.stdout, re.M)
        return m[1] if m else "unavailable"
    except (OSError, subprocess.SubprocessError):
        return "unavailable"


def measure(n, ctx, peers):
    # Always select the first OS result, like the production backend. No TCP retries.
    cap = 5 if n % 2 else 12
    row = dict(n=n, at=now(), tls_budget_s=cap)
    phase = "dns"
    start = time.monotonic()
    try:
        addrs = socket.getaddrinfo(HOST, PORT, type=socket.SOCK_STREAM, proto=socket.IPPROTO_TCP)
        row["dns_ms"] = ms(start)
        family, kind, proto, _, addr = addrs[0]
        ip = ipaddress.ip_address(addr[0])
        if ip not in peers:
            peers[ip] = dict(alias="peer"+str(len(peers)+1), ip_version=ip.version, global_ip=ip.is_global,
                             benchmark_range=ip.version == 4 and ip in ipaddress.ip_network("198.18.0.0/15"),
                             route_interface_class=route_class(family, str(ip)))
        row.update(peer=peers[ip]["alias"], dns_address_count=len(set(a[-1][0] for a in addrs)))
        with socket.socket(family, kind, proto) as sock:
            phase = "tcp"
            start = time.monotonic()
            sock.settimeout(2.5)
            sock.connect(addr)
            row["tcp_ms"] = ms(start)
            sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            phase = "tls"
            start = time.monotonic()
            tls = SyncStream(sock).start_tls(ssl_context=ctx, server_hostname=HOST, timeout=cap)
            try:
                row["tls_ms"] = ms(start)
                obj = tls.get_extra_info("ssl_object")
                row.update(version=obj.version(), alpn=obj.selected_alpn_protocol(), status="ok")
            finally:
                tls.close()
    except (OSError, httpcore.NetworkError, httpcore.TimeoutException) as exc:
        row.update(status="failed", failed_phase=phase, error=type(exc).__name__, elapsed_in_phase_ms=ms(start))
    return row


def main():
    os.environ.pop("SSLKEYLOGFILE", None)
    start = now()
    peers = {}
    with httpx.Client(trust_env=False, verify=True, follow_redirects=False) as client:
        ctx = client._transport._pool._ssl_context
        assert ctx.verify_mode == ssl.CERT_REQUIRED and ctx.check_hostname
        ctx.set_alpn_protocols(["http/1.1"])
        trials = []
        for n in range(1, 17):
            trials.append(measure(n, ctx, peers))
            if n != 16:
                time.sleep(3)
    print(json.dumps(dict(start=start, end=now(), host=HOST, port=PORT, http_requests=0,
          model_requests=0, python=platform.python_version(), openssl=ssl.OPENSSL_VERSION,
          httpcore=httpcore.__version__, httpx=httpx.__version__, peers=list(peers.values()), trials=trials),
          indent=2))


if __name__ == "__main__":
    main()
