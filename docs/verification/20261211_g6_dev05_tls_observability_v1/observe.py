"""Handshake-only diagnostics to one fixed gateway. No app data, keys, PCAP or project imports."""
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import platform
import socket
import ssl
import subprocess
import sys
import tempfile
import time

import httpx

HOST = "api.highwayapi.ai"
SOFT, HARD = 5, 12
COUNT, GAP = 12, 13


def now():
    return datetime.now(timezone(timedelta(hours=8))).isoformat(timespec="milliseconds")


def layout():
    with tempfile.TemporaryDirectory() as tmp:
        binary = str(Path(tmp) / "tcp-layout")
        subprocess.run(["/usr/bin/xcrun", "clang", "-Wall", "-Wextra", "-Werror",
                        str(Path(__file__).with_name("tcp_layout.c")), "-o", binary], check=True)
        return json.loads(subprocess.check_output([binary]))


def sample(sock, abi):
    try:
        buf = sock.getsockopt(socket.IPPROTO_TCP, abi["option"], abi["size"])
        fields = {k: abi[k] for k in ("retrans_packets", "retrans_bytes", "rtt_ms")}
        if any(i+n > len(buf) for i,n in fields.values()):
            return None
        return {k:int.from_bytes(buf[i:i+n], sys.byteorder) for k,(i,n) in fields.items()}
    except OSError:
        return None


def delta(before, after):
    keys = ("retrans_packets", "retrans_bytes")
    if before is None or after is None or any(after[k] < before[k] for k in keys):
        return None
    return {k:after[k]-before[k] for k in keys}


def handshake(sock, ctx, row, snapshot, clock=time.monotonic):
    begin = clock()
    row["first_peer_ms"] = None
    row["at_connect"] = snapshot()
    incoming, outgoing = ssl.MemoryBIO(), ssl.MemoryBIO()
    engine = ctx.wrap_bio(incoming, outgoing, server_hostname=HOST)
    def elapsed():
        return clock()-begin
    def remaining():
        left = HARD-elapsed()
        if left <= 0:
            raise TimeoutError("TLS observation deadline")
        return left
    try:
        while True:
            remaining()
            try:
                engine.do_handshake()
                complete = True
            except ssl.SSLWantReadError:
                complete = False
            # Output of the TLS handshake engine only. There is no SSLObject.write().
            while outgoing.pending:
                sock.settimeout(remaining())
                sock.sendall(outgoing.read())
            if complete:
                if elapsed() > HARD:
                    raise TimeoutError("TLS observation deadline")
                row.update(version=engine.version(), alpn=engine.selected_alpn_protocol(), status="ok")
                break
            while True:
                age = elapsed()
                if age >= SOFT and "at_soft" not in row:
                    row["at_soft"] = snapshot()
                left = remaining()
                soft_wait = age < SOFT
                sock.settimeout(min(left, SOFT-age) if soft_wait else left)
                try:
                    data = sock.recv(16384)
                except TimeoutError:
                    if soft_wait:
                        continue  # Same socket and SSLObject, no second ClientHello.
                    raise
                if not data:
                    raise EOFError("peer closed before handshake completion")
                if row["first_peer_ms"] is None:
                    row["first_peer_ms"] = round(1000*elapsed(),3)
                    row["at_first_peer"] = snapshot()
                incoming.write(data)
                break
    finally:
        seconds = elapsed()
        row["tls_ms"] = round(1000*seconds,3)
        row["past_5s"] = seconds > SOFT
        row["at_end"] = snapshot()
        row["tls_tx_retrans_delta"] = delta(row["at_connect"],row["at_end"])


def trial(n, ctx, abi, peers):
    row = dict(n=n, at=now())
    phase = "dns"
    t = time.monotonic()
    try:
        family, kind, proto, _, addr = socket.getaddrinfo(
            HOST,443,type=socket.SOCK_STREAM,proto=socket.IPPROTO_TCP)[0]
        row["dns_ms"] = round((time.monotonic()-t)*1000,3)
        row["peer"] = peers.setdefault(addr[0], "peer"+str(len(peers)+1))
        row["ip_version"] = 4 if family==socket.AF_INET else 6
        phase = "tcp"
        with socket.socket(family,kind,proto) as sock:
            sock.settimeout(2.5)
            t = time.monotonic()
            try:
                sock.connect(addr)
            finally:
                row["tcp_ms"] = round((time.monotonic()-t)*1000,3)
            sock.setsockopt(socket.IPPROTO_TCP,socket.TCP_NODELAY,1)
            phase = "tls"
            handshake(sock,ctx,row,lambda:sample(sock,abi))
    except (OSError,EOFError) as error:
        row.update(status="failed", failed_phase=phase, error=type(error).__name__)
    return row


def main():
    os.environ.pop("SSLKEYLOGFILE",None)
    abi = layout()
    start = now()
    peers, trials = {}, []
    with httpx.Client(trust_env=False, verify=True) as client:
        ctx = client._transport._pool._ssl_context
        if ctx.verify_mode != ssl.CERT_REQUIRED or not ctx.check_hostname:
            raise RuntimeError("verified TLS required")
        ctx.set_alpn_protocols(["http/1.1"])
        for n in range(1,COUNT+1):
            trials.append(trial(n,ctx,abi,peers))
            if n < COUNT:
                time.sleep(GAP)
    print(json.dumps(dict(start=start,end=now(),host=HOST,port=443,
          soft_s=SOFT,hard_s=HARD,gap_s=GAP,trials=trials,tcp_abi=abi,
          python=platform.python_version(),openssl=ssl.OPENSSL_VERSION,httpx=httpx.__version__,
          http_requests=0,model_requests=0)))


if __name__ == "__main__":
    main()
