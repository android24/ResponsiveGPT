"""Inspect only the PIDs and groups recorded by this completed batch."""
from datetime import datetime
import json
import os
from pathlib import Path
from zoneinfo import ZoneInfo

HERE = Path(__file__).resolve().parent
RUN = HERE / 'raw'
def read(p):
    return json.loads(p.read_bytes())
def status(pid, *, group=False):
    if not isinstance(pid,int) or pid <= 1:
        raise ValueError('Missing owned process identifier')
    try:
        (os.killpg if group else os.kill)(pid,0)
    except ProcessLookupError:
        return 'exited'
    except PermissionError:
        return 'permission_denied'
    return 'present'

batch = read(RUN/'batch-status.json')
marker = read(RUN/'batch-started.json')
report = {'checked_at':datetime.now(ZoneInfo('Asia/Shanghai')).isoformat(), 'elapsed_s':batch['wall_elapsed_s'],
          'supervisor':status(marker['supervisor_pid']), 'sleep_assertion_process':status(marker['power_guard']['caffeinate_pid']), 'slots':[]}
for slot in batch['runs']:
    group = slot.get('process_group_id')
    worker = RUN/'runs'/slot['slot_id']/'worker_state.json'
    result = dict(id=slot['slot_id'],status=slot['status'],process_group=status(group,group=True) if group else None)
    if worker.is_file():
        w = read(worker)
        result.update(worker_state=w.get('status'),worker_exit_check=status(w['pid']))
    report['slots'].append(result)
print(json.dumps(report,indent=2))
