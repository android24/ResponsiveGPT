"""Reproduce W3 counterexamples using the immutable W2 source snapshot."""
import hashlib
import json
from pathlib import Path
import socket
import sys
from dataclasses import asdict
from types import SimpleNamespace
HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE/'before/src'))
def deny(*args,**kwargs):raise RuntimeError('Network forbidden in baseline witness')
socket.socket.connect=deny
socket.create_connection=deny
from responsivegpt.domain.models import SceneState
from responsivegpt.evaluation.safety_metrics import compute_frame_safety_metrics,aggregate_episode_safety_metrics,compute_llm_physics_alignment,compute_behavior_safety_metrics,thresholds_for_dataset
from responsivegpt.evaluation.planning_quality import compute_planning_quality
from responsivegpt.experiments.aggregate_shards import _group_key,_rollup_group
frame=compute_frame_safety_metrics(SceneState('custom',None,None,None,None,'unknown',None,frame_index=0),thresholds_for_dataset('highd'))
safety=aggregate_episode_safety_metrics([frame])
alignment=compute_llm_physics_alignment([frame],[{'risk_level':'low','is_potential_violation':False}])
def metric(i,risky=False):return SimpleNamespace(frame_index=i,unsafe_ttc=risky,unsafe_drac=False,unsafe_dcpa=False,unsafe_future_distance=False,physical_risk_index=.8 if risky else .1)
behavior=compute_behavior_safety_metrics([metric(100,True),metric(150)],[{'is_potential_violation':False},{'is_potential_violation':True}])
planning=compute_planning_quality([{'frame_pos':0,'planning':{'risk_forecast':{'risk_level':'high'}}}],[metric(0),metric(1)],[{},{}],horizon=10)
base=dict(dataset='highd',profile_name='balanced',rag_variant='none',rag_mode='none',planning_variant='off',llm_policy_variant='always',frame_selection='all',total_events=1,total_frames=100,llm_attempts=100,num_shards=2)
a=dict(base,baseline_variant='responsivegpt_full',use_profile_learner=1,shard_id=0,reactive_latency_ms_p95=1)
b=dict(base,baseline_variant='risk_rule',use_profile_learner=0,shard_id=1,reactive_latency_ms_p95=100)
rollup=_rollup_group([a,b])
assert safety.physical_risk_exposure==0 and alignment.alignment_accuracy==1
assert behavior.reaction_delay_frames==1 and planning['planning_confusion']['fp']==1
assert _group_key(a)==_group_key(b) and rollup['reactive_latency_ms_p95']==50.5
out=HERE/'baseline_witness';out.mkdir(exist_ok=False)
result={'scope':'Immutable W3 before snapshot (W2 version), deterministic synthetic fixtures; zero provider/network calls',
 'source_sha256':{str(p.relative_to(HERE/'before')):hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted((HERE/'before/src').rglob('*.py'))},
 'F10':{'frame':asdict(frame),'episode':asdict(safety),'alignment':asdict(alignment)},'F12':planning,'F13':asdict(behavior),
 'F16':{'rows':[a,b],'same_group':True,'events':rollup['total_events']},'F17':{'reported_merged_p95_ms':50.5,'actual_nearest_rank_ms':100,'raw_samples_A':[1]*100,'raw_samples_B':[100]*100},
 'command':[sys.executable,str(Path(__file__).resolve())]}
(out/'result.json').write_text(json.dumps(result,indent=2)+'\n')
print('Five original W3 counterexamples reproduced from immutable before snapshot')
