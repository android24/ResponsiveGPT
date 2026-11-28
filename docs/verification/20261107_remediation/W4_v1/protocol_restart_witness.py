"""A restart must inherit online gating instead of silently becoming adaptation."""
import hashlib
import inspect
import json
from pathlib import Path
import socket
import sys
def deny(*a,**kw):raise AssertionError('Restart witness is offline')
socket.socket.connect=deny;socket.create_connection=deny
from responsivegpt.infrastructure.state_store import StateStore
from responsivegpt.application.preference_committer import PreferenceCommitter
root=Path(sys.argv[1]);root.mkdir(parents=True,exist_ok=False)
store=StateStore(root/'preferences.sqlite',run_id='restart-ordering-witness',create=True)
writer=PreferenceCommitter(store,protocol='online_predict_then_feedback');writer.initialize('A')
snapshot=writer.snapshot('A',now_s=0,context_group_id='controlled')
writer.record_decision(snapshot,decision_id='d0',window_end_time_s=3)
event={'schema_version':'responsivegpt_contracts_v1','feedback_id':'f0','user_id':'A','target_decision_id':'d0',
       'observed_at_time_s':3.,'arrived_at_time_s':3.2,'source':'controlled_simulation','kind':'explicit_preference',
       'scope':'persistent','dimension':'following_margin_s','direction':1,'expires_at_time_s':None,'raw_text':'controlled typed signal'}
first=writer.ingest('A',event,now_s=3.2)
reopened=PreferenceCommitter(StateStore(store.path,run_id=store.run_id))
second=reopened.ingest('A',event,now_s=4)
committed=None
if second['status']=='pending':
    proposal=reopened.prepare('A',['f0'],now_s=4,proposal_id='after-restart')
    committed=reopened.commit('A',proposal,now_s=4)
value={'first':first,'protocol_after_restart':reopened.protocol,'second':second,'committed':committed,
       'persistent_version':store.load('A').version,'source_sha256':{inspect.getfile(c):hashlib.sha256(Path(inspect.getfile(c)).read_bytes()).hexdigest() for c in (StateStore,PreferenceCommitter)}}
(root/'result.json').write_text(json.dumps(value,ensure_ascii=False,indent=2)+'\n')
print(json.dumps(value,ensure_ascii=False))
