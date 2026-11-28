"""Read-only compact monitoring of the owned R4 v2 supervisor and slot states."""
from collections import Counter
from contextlib import closing
from datetime import datetime,timedelta,timezone
import json
from pathlib import Path
import sqlite3
import time

HERE=Path(__file__).resolve().parent
RUN=HERE.parents[2]/'docs/plans/20261127_g6_r4_cloud_development_v2'
last=None
last_frames=0
while True:
    state=json.loads((RUN/'batch-status.json').read_text())
    active=[record for record in state['runs'] if record['status']=='STARTED_WITHOUT_FINAL_STATUS']
    frames=0
    if active:
        db=RUN/'runs'/active[0]['slot_id']/'execution.sqlite'
        if db.is_file():
            try:
                with closing(sqlite3.connect(db.resolve().as_uri()+'?mode=ro',uri=True,timeout=1)) as connection:
                    frames=connection.execute("SELECT count(*) FROM phases WHERE phase='outcome'").fetchone()[0]
            except sqlite3.Error:
                pass
    signature=tuple((row['slot_id'],row['status']) for row in state['runs'])
    terminal=not active and not any(row['status']=='NOT_STARTED' for row in state['runs'])
    if signature!=last or frames//300!=last_frames//300 or terminal:
        record=dict(at=datetime.now(timezone(timedelta(hours=8))).isoformat(),
                    states=dict(Counter(row['status'] for row in state['runs'])),
                    active=active[0]['slot_id'] if active else None,frames=frames,terminal=terminal)
        print(json.dumps(record),flush=True)
        with (HERE/'checkpoints.jsonl').open('a') as out:
            out.write(json.dumps(record)+'\n')
        last=signature
    last_frames=frames
    if terminal:
        break
    time.sleep(45)
