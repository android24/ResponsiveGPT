import json
import os
from pathlib import Path
from types import SimpleNamespace
from responsivegpt.application.preference_committer import PreferenceCommitter
from responsivegpt.domain.preference_state import SCHEMA_VERSION
from responsivegpt.infrastructure.state_store import StateStore
from responsivegpt.domain.models import SceneState

def create(root, *, protocol='adaptation', rule='risk_conditioned', users=('A','B')):
    store=StateStore(Path(root)/'preferences.sqlite',run_id='controlled-test-run',create=True)
    writer=PreferenceCommitter(store,protocol=protocol,rule=rule)
    for user in users:writer.initialize(user)
    return store,writer

def target(writer, *, user='A', decision_id='d0', now=0.0, group='context-1', contrast=0.1):
    snap=writer.snapshot(user,now_s=now,context_group_id=group)
    writer.record_decision(snap,decision_id=decision_id,window_end_time_s=now+3,local_contrast_mps2=contrast)
    return snap

def event(fid='f0', *, user='A', target_id='d0', direction=1, dimension='following_margin_s',
          scope='persistent', kind='explicit_preference', observed=3.0, arrived=3.2, expiry=None, source='controlled_simulation',text='typed coordinate feedback'):
    return {'schema_version':SCHEMA_VERSION,'feedback_id':fid,'user_id':user,'target_decision_id':target_id,
            'observed_at_time_s':observed,'arrived_at_time_s':arrived,'source':source,'kind':kind,'scope':scope,
            'dimension':dimension,'direction':direction,'expires_at_time_s':expiry,'raw_text':text}

def apply(writer, e, *, owner='A', now=3.2, proposal_id=None):
    result=writer.ingest(owner,e,now_s=now)
    if result['status']!='pending':return result
    proposal=writer.prepare(owner,[e['feedback_id']],now_s=now,proposal_id=proposal_id or 'p:'+e['feedback_id'])
    if proposal.get('status')=='held':return proposal
    return writer.commit(owner,proposal,now_s=now)

def scene(frame=0, *, headway=40):
    return SceneState('highD',20,headway,False,9999,'none',False,frame_index=frame,
                      lead_speed_mps=20,frame_rate_hz=5,source_time_s=frame/5)

def retain(name, body):
    root=os.environ.get('RESPONSIVEGPT_TEST_EVIDENCE')
    if root:
        path=Path(root)/'preference'/name
        path.parent.mkdir(parents=True,exist_ok=True)
        path.write_text(json.dumps(body,ensure_ascii=False,indent=2)+'\n')
