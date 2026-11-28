"""Correlate one sealed request with local power-management events."""
from contextlib import closing
from datetime import datetime, timedelta, timezone
import hashlib
import importlib.metadata
import json
from pathlib import Path
import re
import sqlite3
import statistics
import subprocess
import time

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
LIVE = ROOT / 'docs/verification/20261110_g6_cloud_live_v3'
ORIGINAL = ROOT / 'docs/plans/20261110_g6_cloud_development_v3'
SLOT = 'dev-cloud-v1-0001__full_history_direct'
ID = '054c5684c27040368db5df82dfe2e485'
SHANGHAI = timezone(timedelta(hours=8))

def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def local(iso):
    return datetime.fromisoformat(iso).astimezone(SHANGHAI)

manifest_path = LIVE / 'manifest.json'
assert sha(manifest_path) == '0be9ac432e55043cfaa26fde5bc1b88d86700d8332731d66e60f3eb5bd604f03'
manifest = json.loads(manifest_path.read_text())
ledger = LIVE/'raw/runs'/SLOT/'requests.sqlite'
assert sha(ledger) == manifest['files'][str(ledger.relative_to(LIVE))]
with closing(sqlite3.connect(ledger.resolve().as_uri()+'?mode=ro&immutable=1',uri=True)) as db:
    db.row_factory = sqlite3.Row
    request = db.execute('SELECT rowid,* FROM attempts WHERE attempt_id=?',(ID,)).fetchone()
    assert request['state'] == 'unknown' and request['response'] is None
    events = list(db.execute('SELECT state,occurred_at,detail FROM events WHERE attempt_id=? ORDER BY seq',(ID,)))
    by_state = {row['state']: row for row in events}
    dispatch = local(by_state['dispatch_started']['occurred_at'])
    unknown = local(by_state['unknown']['occurred_at'])
    error = json.loads(by_state['unknown']['detail'])
    assert error['error_class']=='APITimeoutError' and error['status_code'] is None
    call = json.loads(request['request'])
    scope = json.loads(by_state['prepared']['detail'])['request_scope']
    nearest = db.execute("""SELECT rowid,context,latency_ms,reservation,request,usage
        FROM attempts WHERE context='reactive' AND state='parsed' AND rowid<?
        ORDER BY ABS(reservation-?),rowid DESC LIMIT 3""",
        (request['rowid'],request['reservation'])).fetchall()
    comparison = [dict(rowid=r['rowid'],latency_ms=r['latency_ms'],
        serialized_request_bytes=len(r['request'].encode()),reservation=r['reservation'],
        prompt_tokens=json.loads(r['usage'])['prompt_tokens']) for r in nearest]
    previous = db.execute("""SELECT e.occurred_at,a.context,a.latency_ms
        FROM events e JOIN attempts a ON a.attempt_id=e.attempt_id
        WHERE e.state='response_recorded' AND a.context!='retrieval'
          AND e.occurred_at<? ORDER BY e.seq DESC LIMIT 1""",
        (by_state['dispatch_started']['occurred_at'],)).fetchone()
    distribution = [r[0] for r in db.execute("SELECT latency_ms FROM attempts WHERE context='reactive' AND state='parsed'")]
    sdk_seconds = request['latency_ms']/1000

command = ['/usr/bin/pmset','-g','log']
power = subprocess.run(command,capture_output=True,text=True,timeout=25,check=True)
rows = []
for line in power.stdout.splitlines():
    match = re.match(r'^(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d [+-]\d{4})\s+(Sleep|DarkWake|Wake)\s+(.*)$',line)
    if not match:
        continue
    stamp = datetime.strptime(match[1],'%Y-%m-%d %H:%M:%S %z').astimezone(SHANGHAI)
    if not dispatch-timedelta(seconds=120) <= stamp <= unknown+timedelta(seconds=15):
        continue
    info = match[3]
    reason = re.search(r"Entering Sleep state due to '([^']+)'",info)
    duration = re.search(r'\b(\d+) secs\s*$',info)
    if reason or 'Wake from' in info or 'DarkWake to FullWake' in info:
        rows.append(dict(time=stamp.isoformat(),event=match[2],reason=reason[1] if reason else None,
                         duration_s=int(duration[1]) if duration else None))
sleep_row = next(r for r in rows if r['reason']=='Maintenance Sleep' and abs((local(r['time'])-dispatch).total_seconds())<3)
wake_row = next(r for r in rows if r['event']=='DarkWake' and abs(
    (local(r['time'])-local(sleep_row['time'])).total_seconds()-sleep_row['duration_s'])<2)
wall_seconds = (unknown-dispatch).total_seconds()
gap = wall_seconds-sdk_seconds
after_wake = (unknown-local(wake_row['time'])).total_seconds()
assert abs(gap-sleep_row['duration_s'])<2
assert abs(after_wake-sdk_seconds)<1
batch = json.loads((LIVE/'raw/batch-status.json').read_text())
started = json.loads((LIVE/'raw/batch-started.json').read_text())['started_epoch_s']
finish_epoch = (ORIGINAL/'batch-status.json').stat().st_mtime
assert finish_epoch == (LIVE/'raw/batch-status.json').stat().st_mtime
finish = datetime.fromtimestamp(finish_epoch,SHANGHAI)
clock = {k:time.get_clock_info(k).implementation for k in ('perf_counter','monotonic')}
assert all('mach_absolute_time' in v for v in clock.values())

result = dict(
    case='G6 v3 second-slot frame 265, APITimeoutError', source_manifest_sha256=sha(manifest_path),
    ledger=dict(path=str(ledger.relative_to(ROOT)),sha256=sha(ledger)),
    request=dict(attempt_id=ID,frame=scope['decision_id'],dispatch=dispatch.isoformat(),
        unknown_recorded=unknown.isoformat(),sdk_seconds=round(sdk_seconds,3),
        wall_interval_s=wall_seconds,wall_minus_sdk_s=round(gap,3),
        reservation=request['reservation'],serialized_request_bytes=len(request['request'].encode()),
        provider_response_present=False,error_class=error['error_class']),
    power_log=dict(command=command,events=rows,sleep_entry=sleep_row,first_darkwake=wake_row,
                   seconds_from_darkwake_to_timeout=after_wake),
    previous_cloud_response=dict(context=previous['context'],time=local(previous['occurred_at']).isoformat(),
        seconds_before_dispatch=(dispatch-local(previous['occurred_at'])).total_seconds()),
    similar_successful_reactive_requests=comparison,
    reactive_successes=dict(count=len(distribution),median_ms=statistics.median(distribution),max_ms=max(distribution)),
    batch_timing=dict(supervisor_monotonic_seconds=batch['wall_elapsed_s'],
        elapsed_to_final_status_mtime_seconds=round(finish_epoch-started,3),
        final_status_mtime=finish.isoformat(),clock_implementation=clock),
    sdk_versions={n:importlib.metadata.version(n) for n in ('openai','httpx')},
    conclusion='Host maintenance sleep overlaps dispatch and explains the wall/active time discrepancy. It is the strongest observed trigger of the timeout.',
    limitation='Dispatch is a local journal event. Exact HTTPX phase, vendor receipt and service-side completion remain unobserved.',
    new_model_calls=0)
(HERE/'timeout-content-review.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n')
print(json.dumps({k:result[k] for k in ('request','power_log','previous_cloud_response','similar_successful_reactive_requests','batch_timing')},ensure_ascii=False))
