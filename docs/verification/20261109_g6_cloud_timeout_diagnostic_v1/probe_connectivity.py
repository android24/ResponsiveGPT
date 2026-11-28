"""Measure direct DNS, TCP, TLS and unauthenticated HTTP HEAD. No inference."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone, timedelta
import http.client
import json
import socket
import ssl
import time
import urllib.request

TARGETS = {
    'approved_gateway': ('api.jiekou.ai', '/openai'),
    'published_alternate': ('api.highwayapi.ai', '/openai'),
    'public_control': ('www.apple.com', '/'),
}
TIMEOUT = 4.0
ROUNDS = 2

def resolve(host):
    started = time.perf_counter()
    try:
        addresses = socket.getaddrinfo(host, 443, 0, socket.SOCK_STREAM)
        unique = list(dict.fromkeys((af, addr) for af, _, _, _, addr in addresses))
        return unique, round(1000*(time.perf_counter()-started), 1), None
    except OSError as exc:
        return [], round(1000*(time.perf_counter()-started), 1), type(exc).__name__

def sample(label, host, path, family, address, run):
    row = dict(target=label, host=host, address=address[0], family=socket.AddressFamily(family).name,
               round=run, stage='tcp')
    started = time.perf_counter()
    try:
        with socket.socket(family, socket.SOCK_STREAM) as raw:
            raw.settimeout(TIMEOUT)
            raw.connect(address)
            row['tcp_ms'] = round(1000*(time.perf_counter()-started), 1)
            row['stage'] = 'tls'
            with ssl.create_default_context().wrap_socket(raw, server_hostname=host) as secure:
                row['tls_version'] = secure.version()
                row['tls_ms'] = round(1000*(time.perf_counter()-started), 1)
                row['stage'] = 'http'
                secure.sendall(f'HEAD {path} HTTP/1.1\r\nHost: {host}\r\nConnection: close\r\n\r\n'.encode('ascii'))
                response = http.client.HTTPResponse(secure, method='HEAD')
                response.begin()
                row['http_status'] = response.status
                response.close()
                row['stage'] = 'complete'
    except (OSError, http.client.HTTPException) as exc:
        row['error_type'] = type(exc).__name__
        if isinstance(exc, OSError) and exc.errno is not None:
            row['errno'] = exc.errno
    row['elapsed_ms'] = round(1000*(time.perf_counter()-started), 1)
    return row

def main():
    with ThreadPoolExecutor(max_workers=12) as pool:
        pending = {label: pool.submit(resolve, host) for label, (host, _) in TARGETS.items()}
        dns = {}
        probes = []
        for label, future in pending.items():
            host, path = TARGETS[label]
            addrs, latency, error = future.result()
            dns[label] = dict(host=host, addresses=[a[0] for _,a in addrs], elapsed_ms=latency, error_type=error)
            for family, address in addrs:
                for round_id in range(1, ROUNDS+1):
                    probes.append(pool.submit(sample, label, host, path, family, address, round_id))
        result = [job.result() for job in probes]
    print(json.dumps(dict(sampled_at=datetime.now(timezone(timedelta(hours=8))).isoformat(),
        timeout_seconds=TIMEOUT, rounds=ROUNDS, dns=dns, probes=result,
        current_proxy_schemes=sorted(k for k in urllib.request.getproxies() if k in ('http','https','all')),
        scope='direct TCP/TLS and unauthenticated HEAD, no application credentials or model requests'),
        ensure_ascii=False))
if __name__ == '__main__':
    main()
