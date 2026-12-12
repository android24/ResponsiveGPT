"""Re-execute in a new process and reconcile to the prior independent trace audit."""
from collections import Counter
import json
import os
from pathlib import Path
import statistics
import subprocess
import sys
from tempfile import TemporaryDirectory

from compare import HERE, PREV, require


def verify(archive):
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE='1')
    root = HERE.parents[2]
    before = subprocess.run([sys.executable, str(root/'scripts/check_route_acceptance.py'), '--before','G6'],
                            capture_output=True,text=True,check=True)
    with TemporaryDirectory() as folder:
        out = Path(folder)/'pair.json'
        subprocess.run([sys.executable,str(HERE/'compare.py'),archive,str(out)],env=env,check=True)
        require(out.read_bytes()==(HERE/'result-v2.json').read_bytes(),'re-execution differs')
        result=json.loads(out.read_bytes())
    previous=json.loads((PREV/'result.json').read_bytes())
    old={u['slot']:u for u in previous['units']}
    require(set(old)=={u['slot'] for u in result['units']},'source cohort differs')
    votes=Counter()
    attempts=set()
    usage=Counter()
    durations=[]
    different_text=withheld=physical_frames=0
    for unit in result['units']:
        source=old[unit['slot']]
        require((source['frames'], source['feedback_count'])==(unit['observed_frames'],unit['feedback']),'denominator')
        require(len(source['tasks'])==len(unit['paired']), 'task count on audit')
        prior={t['task']:t for t in source['tasks']}
        for pair in unit['paired']:
            a,b=pair['model'],pair['direct']
            require(a['task_id']==b['task_id'] and a['attempt'] is not None and b['attempt'] is None, 'source role')
            require(a['raw_hash']==prior[a['task_id']]['response_hash'] and a['receipt']==prior[a['task_id']]['result'],
                    'prior audit mismatch')
            require(a['input_hash']==b['input_hash'] and all(a[k]==b[k] for k in
                    ('source_time_s','decision_hash','receipt','votes','profile')),'observed discrepancy')
            different_text+=not pair['canonical_reply_equal']
            votes[a['decision']]+=1
            request=a['attempt']
            require(request['attempt_id'] not in attempts, 'attempt double-count')
            attempts.add(request['attempt_id'])
            require(request['usage']['prompt_tokens']+request['usage']['completion_tokens']==request['usage']['total_tokens'],
                    'tokens fail reconciliation')
            usage.update(request['usage'])
            durations.append(request['observed_ms'])
        if unit['veto_control']:
            ctrl=unit['veto_control']
            require(ctrl['decision']=='hold' and ctrl['invalid_input_rejected_without_update'] and
                    all(status=='pending' and v is None for _,status,v in ctrl['votes']), 'veto setup')
            withheld+=1
        frozen=unit['frozen']
        if frozen:
            require(frozen['model']==frozen['direct']==source['frozen_replay']['factual']['value'] and
                    frozen['different_actions']==0 and frozen['private_memory_equal'],'frozen fixture')
            physical_frames+=2*frozen['frames_per_branch']
        else:
            require(source['frozen_replay'] is None and unit['status']!='COMPLETED','missing completed endpoint')
    stop=subprocess.run([sys.executable,str(root/'scripts/check_route_acceptance.py'),'--before','G7'],
                        capture_output=True,text=True)
    gate=json.loads(stop.stdout)
    require(stop.returncode==2 and gate['registry_integrity']=='PASS' and
            gate['gate_errors']==['Cannot enter G7: prerequisite not PASS: G6'],'formal gate drift')
    return dict(identical_reexecution=True,previous_audit_matched=True,rows=len(old),
        attempts=len(attempts),replies_different_only_in_summary=different_text,decisions=votes,
        positive_and_invalid_input_controls=withheld,frozen_physical_frames=physical_frames,
        historical_preference_tokens=usage, historical_observed_ms=dict(min=min(durations),
        median=statistics.median(durations),max=max(durations),sum=sum(durations)),
        g6_entry=json.loads(before.stdout)['validation_status'],g7=gate['gate_errors'],fresh_cloud_calls=0)


if __name__=='__main__':
    print(json.dumps(verify(sys.argv[1]),indent=2,ensure_ascii=False))
