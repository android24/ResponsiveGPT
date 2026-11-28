"""Keep both target-discriminating and correctly indistinguishable raw fixtures."""
import gzip,json,socket,sys,types
from pathlib import Path
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[2]
sys.path[:0]=[str(ROOT/'src'),str(ROOT)]
def deny(*a,**k):raise AssertionError('No network in calibration')
socket.socket.connect=deny;socket.socket.connect_ex=deny;socket.create_connection=deny
package=types.ModuleType('tests');package.__path__=[str(ROOT/'tests')];sys.modules['tests']=package
from tests.test_g6_development_v2 import trajectory,VALUES
from responsivegpt.evaluation.preference_fixed_windows import FixedWindowPreferenceEvaluator
results=[]
with gzip.GzipFile(filename=str(HERE/'calibration-trajectories.jsonl.gz'),mode='wb',mtime=0) as f:
    for name,oscillating in [('quiet',False),('independent_oscillating_positive_control',True)]:
        rows=trajectory(oscillating=oscillating);gap=120. if oscillating else 40.
        for row in rows:f.write((json.dumps(dict(fixture=name,**row),sort_keys=True,allow_nan=False)+'\n').encode())
        base=FixedWindowPreferenceEvaluator({'A':VALUES},initial_gap_m=gap).score_run('A',rows)
        comparisons=[]
        for key,value in [('following_margin_s',3.5),('comfort_jerk_mps3',.5),('progress_speed_mps',10.)]:
            other=FixedWindowPreferenceEvaluator({'A':dict(VALUES,**{key:value})},initial_gap_m=gap).score_run('A',rows)
            assert other['status']==base['status']=='observed'
            if oscillating:assert other['value']!=base['value']
            elif key=='comfort_jerk_mps3':assert other['value']==base['value']
            comparisons.append(dict(dimension=key,target=value,result=other,difference_from_base=other['value']-base['value']))
        results.append(dict(fixture=name,base_target=VALUES,base_result=base,comparisons=comparisons))
result=dict(result='PASS_PHYSICAL_TARGET_CALIBRATION_WITH_NULL_RETAINED',fixtures=results,
    raw_trajectory_frames=1200,zero_network_calls=True,formal_protocol_frozen=False,
    quiet_comfort_limitation='Both caps are met; equality is not evidence of hidden-parameter recovery.',
    forced_and_missing_evidence='offline-final/fixtures/preference/g6_v2_forced_window.json and 571-test raw log')
(HERE/'metric-calibration.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n')
print({'result':result['result'],'raw_frames':1200,'null_preserved':True})
