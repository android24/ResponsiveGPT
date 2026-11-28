"""Keep full read-only checkpoints on disk and display compact totals."""
import json
from pathlib import Path
import subprocess
import sys

HERE=Path(__file__).resolve().parent
result=json.loads(subprocess.check_output([sys.executable,str(HERE/'monitor_live.py')],text=True))
rows=result.get('started_slots',[])
active=[r for r in rows if r['status']=='STARTED_WITHOUT_FINAL_STATUS']
print(json.dumps(dict(at=result.get('sampled_at'),elapsed_s=result.get('elapsed_s'),states=result.get('states'),
    active=active,attempts=sum(r['calls'] for r in rows),known_tokens=sum(r['known_tokens'] for r in rows),
    reserved_tokens=sum(r['reserved_tokens'] for r in rows),frames=sum(r['frames'] for r in rows),
    last_terminal=[r for r in rows if r['status']!='STARTED_WITHOUT_FINAL_STATUS'][-1:])))
