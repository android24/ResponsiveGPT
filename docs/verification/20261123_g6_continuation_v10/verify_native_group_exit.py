"""Native zombie-only groups must pass after reaping, without cloud/model calls."""
import json
import os
from pathlib import Path
import subprocess
import sys
import threading
import time

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[2]
sys.path.insert(0,str(ROOT/'src'))
from responsivegpt.interface.g6_cloud_development import require_group_exit
from types import SimpleNamespace

records=[]
for _ in range(2):
    read_fd,write_fd=os.pipe()
    pid=os.fork()
    if pid==0:
        os.close(read_fd);os.setpgid(0,0);os.write(write_fd,b'ready');os.close(write_fd);os._exit(0)
    os.close(write_fd);assert os.read(read_fd,5)==b'ready';os.close(read_fd);time.sleep(.05)
    inventory=subprocess.run(['/bin/ps','-o','pid=,ppid=,pgid=,stat=','-g',str(pid)],capture_output=True,text=True)
    assert inventory.returncode==0 and 'Z' in inventory.stdout
    def reap():
        time.sleep(.2)
        child,status=os.waitpid(pid,0)
        assert child==pid and os.waitstatus_to_exitcode(status)==0
    thread=threading.Thread(target=reap);thread.start()
    started=time.monotonic()
    try:
        require_group_exit(SimpleNamespace(pid=pid))
    finally:
        thread.join(timeout=3)
    elapsed=time.monotonic()-started
    assert not thread.is_alive() and .1<=elapsed<2
    records.append(dict(pid=pid,initial_inventory=inventory.stdout,elapsed_seconds=elapsed,verified_exit=True))
output=dict(result='PASS_TWO_NATIVE_ZOMBIE_GROUP_TRANSITIONS',model_calls=0,network_calls=0,records=records)
(HERE/'native-group-exit-review.json').write_text(json.dumps(output,indent=2)+'\n')
print(json.dumps(output))
