"""Read aggregate progress from the active batch, without touching requests."""
from collections import Counter
from contextlib import closing
import datetime
import json
from pathlib import Path
import sqlite3
import time

HERE = Path(__file__).resolve().parent
RUN = HERE.parents[2]/'docs/plans/20261127_g6_r4_cloud_development_v2'

def query(path, sql):
    if not path.is_file():
        return []
    try:
        with closing(sqlite3.connect(path.resolve().as_uri()+'?mode=ro', uri=True, timeout=1)) as db:
            return db.execute(sql).fetchall()
    except sqlite3.Error:
        return []

status = RUN/'batch-status.json'
if not status.exists():
    print(json.dumps(dict(status='NO_BATCH_MARKER')))
    raise SystemExit()
batch = json.loads(status.read_text())
marker = json.loads((RUN/'batch-started.json').read_text())
rows = []
for slot in batch['runs']:
    if slot['status'] in ('NOT_STARTED','NOT_STARTED_BATCH_STOP'):
        continue
    path = RUN/'runs'/slot['slot_id']
    frames = query(path/'execution.sqlite', "SELECT count(*) FROM phases WHERE phase='outcome'")
    counts = query(path/'requests.sqlite', """SELECT context,state,count(*),
        coalesce(sum(json_extract(usage,'$.total_tokens')),0),
        coalesce(sum(CASE WHEN usage_status!='known' THEN reservation ELSE 0 END),0)
        FROM attempts GROUP BY context,state""")
    rows.append(dict(slot=slot['slot_id'],status=slot['status'],frames=frames[0][0] if frames else 0,
        calls=sum(x[2] for x in counts),known_tokens=sum(x[3] for x in counts),
        reserved_tokens=sum(x[4] for x in counts),
        invalid=sum(x[2] for x in counts if x[1]=='invalid_response'),
        unknown=sum(x[2] for x in counts if x[1]=='unknown'),
        pending_response=sum(x[2] for x in counts if x[1]=='dispatch_started')))
record = dict(sampled_at=datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=8))).isoformat(),
    elapsed_s=round(time.time()-marker['started_epoch_s']),
    states=dict(Counter(x['status'] for x in batch['runs'])),started_slots=rows)
with (HERE/'monitor.jsonl').open('a') as out:
    out.write(json.dumps(record)+'\n')
print(json.dumps(record))
