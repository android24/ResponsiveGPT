"""Compare the original gateway under direct and inherited proxy transport."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone, timedelta
import json
import socket
import time
from urllib.parse import urlsplit
import urllib.request

import httpx

HOST = 'api.jiekou.ai'
URL = f'https://{HOST}/openai'
PROXIES = urllib.request.getproxies()
AUTHENTICATED_PROXY = any(
    urlsplit(PROXIES[k]).username is not None or urlsplit(PROXIES[k]).password is not None
    for k in ('http', 'https', 'all') if PROXIES.get(k)
)

def probe(trust_env, round_id):
    row = dict(trust_env=trust_env, round=round_id)
    started = time.perf_counter()
    if trust_env and AUTHENTICATED_PROXY:
        row['skipped'] = 'proxy URL contains credentials'
        return row
    try:
        with httpx.Client(timeout=4.0, follow_redirects=False, trust_env=trust_env) as client:
            response = client.head(URL)
            row['status'] = response.status_code
    except httpx.HTTPError as exc:
        row['error_type'] = type(exc).__name__
    row['elapsed_ms'] = round(1000*(time.perf_counter()-started),1)
    return row

def public_dns(kind):
    if AUTHENTICATED_PROXY:
        return dict(type=kind, skipped='proxy URL contains credentials')
    try:
        with httpx.Client(timeout=5.0, follow_redirects=False, trust_env=True) as client:
            response = client.get('https://dns.google/resolve',params={'name': HOST,'type': kind})
            response.raise_for_status()
            data = response.json()
        return dict(type=kind, status=data.get('Status'),
                    answers=[item['data'] for item in data.get('Answer',[]) if item['type'] in (1,5,28)])
    except (httpx.HTTPError, ValueError, KeyError, TypeError) as exc:
        return dict(type=kind,error_type=type(exc).__name__)

def serial_connection():
    started = time.perf_counter()
    row = dict(per_address_timeout_s=1.5)
    try:
        with socket.create_connection((HOST,443), timeout=1.5, all_errors=True):
            row['connected'] = True
    except ExceptionGroup as group:
        row['errors'] = [type(exc).__name__ for exc in group.exceptions]
    except OSError as exc:
        row['errors'] = [type(exc).__name__]
    row['elapsed_ms'] = round(1000*(time.perf_counter()-started),1)
    return row

def main():
    with ThreadPoolExecutor(max_workers=7) as pool:
        probes = [pool.submit(probe,mode,i) for mode in (False,True) for i in (1,2)]
        dns = [pool.submit(public_dns,k) for k in ('A','AAAA')]
        serial = pool.submit(serial_connection)
    print(json.dumps(dict(sampled_at=datetime.now(timezone(timedelta(hours=8))).isoformat(),
        gateway=HOST,proxy_schemes=sorted(k for k in PROXIES if k in ('http','https','all')),
        probes=[x.result() for x in probes], public_dns=[x.result() for x in dns],
        serial_connect=serial.result(), scope='HEAD without application credentials; public DNS metadata; no model requests')))
if __name__ == '__main__':
    main()
