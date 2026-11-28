"""Local-only reproduction of process/group probes; no model or network calls."""
import errno
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time

HERE = Path(__file__).resolve().parent
results = []

def probe(label, pid, action):
    try:
        value = action()
        result = dict(label=label,pid=pid,result=value,error=None)
    except OSError as exc:
        result = dict(label=label,pid=pid,result=None,error=type(exc).__name__,errno=exc.errno,message=exc.strerror)
    results.append(result)

for pid in (45000,45014):
    probe('actual_v9_pid_signal_zero',pid,lambda:os.kill(pid,0))
    probe('actual_v9_group_signal_zero',pid,lambda:os.killpg(pid,0))
    probe('actual_v9_getpgid',pid,lambda:os.getpgid(pid))
    p = subprocess.run(['/bin/ps','-o','pid=,ppid=,pgid=,stat=','-g',str(pid)],capture_output=True,text=True)
    results.append(dict(label='actual_v9_group_inventory',pid=pid,exit_code=p.returncode,stdout=p.stdout,stderr=p.stderr))

p = subprocess.Popen([sys.executable,'-c','pass'],start_new_session=True)
exit_code = p.wait(timeout=5)
probe('reaped_child_pid_signal_zero',p.pid,lambda:os.kill(p.pid,0))
probe('reaped_child_group_signal_zero',p.pid,lambda:os.killpg(p.pid,0))
probe('reaped_child_getpgid',p.pid,lambda:os.getpgid(p.pid))
q = subprocess.Popen([sys.executable,'-c','import time;time.sleep(20)'],start_new_session=True)
try:
    probe('owned_live_pid_signal_zero',q.pid,lambda:os.kill(q.pid,0))
    probe('owned_live_group_signal_zero',q.pid,lambda:os.killpg(q.pid,0))
    probe('owned_live_group_sigterm',q.pid,lambda:os.killpg(q.pid,signal.SIGTERM))
finally:
    if q.poll() is None:
        q.terminate()
    q.wait(timeout=5)
output = dict(local_model_calls=0,network_calls=0,short_child_exit=exit_code,results=results)
(HERE/'process-group-diagnosis.json').write_text(json.dumps(output,indent=2)+'\n')
print(json.dumps(output))
