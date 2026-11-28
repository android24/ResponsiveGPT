"""Deterministic Darwin zombie-only process-group probe; no model/network calls."""
import json
import os
from pathlib import Path
import subprocess
import time

HERE=Path(__file__).resolve().parent
read_fd,write_fd=os.pipe()
pid=os.fork()
if pid==0:
    os.close(read_fd)
    os.setpgid(0,0)
    os.write(write_fd,b'ready')
    os.close(write_fd)
    os._exit(0)
os.close(write_fd)
assert os.read(read_fd,5)==b'ready'
os.close(read_fd)
time.sleep(.05)
records=[]
def probe(label):
    try:
        os.killpg(pid,0)
        records.append(dict(label=label,result='exists',errno=None))
    except OSError as exc:
        records.append(dict(label=label,result=type(exc).__name__,errno=exc.errno,message=exc.strerror))
try:
    inventory=subprocess.run(['/bin/ps','-o','pid=,ppid=,pgid=,stat=','-g',str(pid)],capture_output=True,text=True)
    probe('unreaped_zombie_only_group')
finally:
    reaped,status=os.waitpid(pid,0)
assert reaped==pid and os.waitstatus_to_exitcode(status)==0
probe('after_parent_reap')
output=dict(model_calls=0,network_calls=0,child_pid=pid,inventory=dict(exit_code=inventory.returncode,stdout=inventory.stdout,stderr=inventory.stderr),records=records)
(HERE/'zombie-group-diagnosis.json').write_text(json.dumps(output,indent=2)+'\n')
print(json.dumps(output))
