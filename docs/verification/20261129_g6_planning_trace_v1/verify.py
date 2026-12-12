"""Reproduce the audit; check relaxed prompt support and reject mismatched plans."""
from collections import Counter
import copy
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import zlib

from audit import HERE, Inputs, check_origin, content_hash, db, ledger, require


def verify(archive):
    root=HERE.parents[2]
    def gate(*args):
        r=subprocess.run([sys.executable,str(root/'scripts/check_route_acceptance.py'),*args],capture_output=True,text=True)
        status=json.loads(r.stdout)
        require(status['registry_integrity']=='PASS','bad registry')
        return r.returncode,status['gate_errors']
    require(gate('--before','G6')==(0,[]),'G6 entry')
    with TemporaryDirectory() as tmp:
        path=Path(tmp)/'lineage.json'
        subprocess.run([sys.executable,str(HERE/'audit.py'),str(archive),str(path)],check=True,
                       env=dict(os.environ,PYTHONDONTWRITEBYTECODE='1'))
        require(path.read_bytes()==(HERE/'lineage.json').read_bytes(),'non-reproducible audit')
    data=json.loads((HERE/'lineage.json').read_bytes())
    units=data['units']
    ticks=[t for u in units for t in u['decisions']]
    plans=[p for u in units for p in u['plans']]
    admitted=[t for t in ticks if t['status']=='admitted']
    ids={p['task'] for p in plans}
    require(len(ids)==len(plans) and set(t['source_plan'] for t in admitted)<=ids,'task identity')
    off={t['masked_request_hash'] for t in admitted}
    reads=Inputs(archive)
    def member(name):
        return reads.checked(name,data['inputs'][name])
    hits=[]
    attempts=Counter()
    for s in data['slots_scanned']:
        suffix='/raw/runs/'+s['slot']+'/requests.sqlite'
        db_name,=[name for name in data['inputs'] if name.endswith(suffix)]
        with ledger(lambda n:member(str(Path(db_name).with_name(n)))) as conn:
            for rid,state,request in conn.execute("select attempt_id,state,request from attempts where context='reactive'"):
                attempts[state]+=1
                if content_hash(json.loads(request)) in off:
                    hits.append(dict(slot=s['slot'],attempt=rid,state=state))
    # Known-positive real linkage, then three independent failures on the same persisted objects.
    first=admitted[0]
    plan=next(p for p in plans if p['task']==first['source_plan'])
    slot=next(u['slot'] for u in units if first in u['decisions'])
    base,=[Path(name).parent for name in data['inputs'] if name.endswith('/'+slot+'/slow.sqlite')]
    with db(member(str(base/'slow.sqlite'))) as conn:
        b,res=conn.execute('select body,result from tasks where task_id=?',(plan['task'],)).fetchone()
        orig=dict(body=json.loads(b),result=json.loads(res))
    with db(member(str(base/'execution.sqlite'))) as conn:
        blob=conn.execute("select body from phases where frame_id=? and phase='before_reactive'",(first['frame'],)).fetchone()[0]
        prepared=json.loads(zlib.decompress(blob))['payload']
    check_origin(orig,prepared,first['frame'])
    rejected=[]
    for k in ('expired','foreign_user','altered_plan'):
        o,p=copy.deepcopy(orig),copy.deepcopy(prepared)
        if k=='expired':
            o['body']['expires_at_time_s']=first['frame']/5
        elif k=='foreign_user':
            p['snapshot']['user_id']='other-controlled-subject'
        else:
            p['planning_hint']='{}'
        try:
            check_origin(o,p,first['frame'])
        except ValueError:
            rejected.append(k)
        else:
            raise AssertionError('accepted '+k)
    require(gate('--before','G7')==(2,['Cannot enter G7: prerequisite not PASS: G6']),'G7 unexpectedly open')
    return dict(repeat_bytes_identical=True,negative_controls_rejected=rejected,gate_before_g6='PASS',gate_before_g7='DENIED',
        full_units=len(units),all_arm_slots=len(data['slots_scanned']),physical_frames=sum(u['frames'] for u in units),
        reactive_calls=len(ticks),planning_attempts=len(plans),planning_states=Counter(p['request_state'] for p in plans),
        planning_injection_counts=Counter(len(p['seen_in_fast']) for p in plans),admission=Counter(t['status'] for t in ticks),
        suppression=Counter('+'.join(t['gate_reasons']) for t in ticks if t['status']!='admitted'),
        age_frames=Counter(t['age_frames'] for t in admitted),endpoint_distinguishable=sum(
            t['endpoint_accels'][0]!=t['endpoint_accels'][1] for t in admitted),
        observed_strict_off_requests=sum(len(t['observed_off_requests']) for t in admitted),
        relaxed_off_hits_all_units_ignoring_scope=hits,scanned_fast_attempts=attempts,
        planning_usage={k:sum((p['usage'] or {}).get(k,0) for p in plans)
                        for k in ('prompt_tokens','completion_tokens','cached_tokens','total_tokens')},
        planning_unknown_reservation=sum(p['reserved'] for p in plans),new_model_calls=0)


if __name__=='__main__':
    print(json.dumps(verify(Path(sys.argv[1]).resolve()),indent=2))
