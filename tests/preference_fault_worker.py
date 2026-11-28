"""Actual SQLite process deaths and simultaneous CAS writers; no external calls."""
import json
import os
from pathlib import Path
import socket
import sys
import time

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src'))
def deny(*args,**kwargs):raise AssertionError('Preference persistence worker forbids network')
socket.socket.connect=deny
socket.create_connection=deny
from responsivegpt.infrastructure.state_store import StateStore
from responsivegpt.application.preference_committer import PreferenceCommitter

root=Path(sys.argv[1]);mode=sys.argv[2]
store=StateStore(root/'preferences.sqlite',run_id='controlled-test-run')
proposal=json.loads((root/(mode+'.json' if mode.startswith('cas_') else 'proposal.json')).read_text())
if mode.startswith('cas_'):
    writer=PreferenceCommitter(store)
    (root/(mode+'.ready')).write_text(str(os.getpid()))
    deadline=time.monotonic()+20
    while not (root/'start').exists():
        if time.monotonic()>deadline:raise TimeoutError('CAS start barrier')
        time.sleep(.01)
    result=writer.commit('A',proposal,now_s=4)
    (root/(mode+'.result.json')).write_text(json.dumps(result))
else:
    def fault(stage):
        if stage==mode:os._exit(83)
    PreferenceCommitter(store,fault=fault).commit('A',proposal,now_s=4)
