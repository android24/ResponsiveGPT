"""Check every fixture send ID against its owned ledger and both historical seals."""
from contextlib import closing
import gzip
import hashlib
import json
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[2]
sys.path.insert(0,str(ROOT/'src'))
from responsivegpt.application import g6_cloud_contract as contract, g6_window_candidate as candidate

def read(path):
    return json.loads(path.read_bytes())

def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def verified_archive(name, expected):
    folder=HERE.parent/name
    m=folder/'manifest.json'
    assert digest(m)==expected
    files=read(m)['files']
    for n,h in files.items():
        assert digest(folder/n)==h,n
    return {'sha256':expected,'members':len(files)}

def main():
    old=verified_archive('20261127_g6_r4_cloud_entry_v1','a64b3de41123aed38120a208462c8a4ad69621a60d68bc32f9e833ec065d9bb9')
    live=verified_archive('20261128_g6_r4_cloud_live_v2','f81f32779ebf770b40e893c5593f3dae330d29622ba51cdb8ff91fe94c6fe410')
    controls=read(HERE/'final-bridge/negative-controls.json')
    assert controls==read(HERE.parent/'20261127_g6_r4_cloud_entry_v1/final-bridge/negative-controls.json')
    raw=HERE.parent/'20261128_g6_r4_cloud_live_v2/raw'
    plan=ROOT/'docs/plans/20261127_g6_r4_cloud_development_v2/development-plan.json'
    assert digest(plan)==digest(raw/'development-plan.json')
    prior=contract.validate_plan(plan,check_sources=False)
    assert prior['candidate']==candidate.method_contract()
    try:
        contract.validate_plan(plan)
    except PermissionError as e:
        assert 'source identity drift' in str(e)
    else:
        raise AssertionError('Old consumed manifest accepted current source')
    assert {n for n,h in prior['source_sha256'].items() if digest(ROOT/n)!=h}=={'src/responsivegpt/application/g6_cloud_contract.py'}
    live_review=read(raw.parent/'live-content-review.json')
    assert live_review['statuses']=={'FAILED':1,'NOT_STARTED_BATCH_STOP':4}
    assert live_review['totals']['unresolved_requests']==1 and read(raw.parent/'timeout-review.json')['attempt']['reservation']==19629
    original_sources=prior['source_sha256']
    current=contract.source_hashes()
    assert set(current)-set(original_sources)=={'src/responsivegpt/application/g6_transport_observer.py'}
    arms=[]
    for arm in contract.ARMS:
        folder=HERE/'final-bridge'/arm
        seen={}
        for role in ('fast','slow'):
            events=[json.loads(line) for line in (folder/f'g6-connection-{role}.jsonl').read_text().splitlines()]
            assert events[0]['event']=='enabled' and all(r['role']==role for r in events)
            for r in events[1:]:
                assert r['phase']=='sdk_send' and r['event']=='started' and r['attempt_id'] not in seen
                seen[r['attempt_id']]=role
        with TemporaryDirectory() as tmp:
            f=Path(tmp)/'s';f.write_bytes(gzip.decompress((folder/'requests.sqlite.gz').read_bytes()))
            with closing(sqlite3.connect(f.resolve().as_uri()+'?immutable=1',uri=True)) as db:
                rows=db.execute("SELECT attempt_id,model,context,state FROM attempts").fetchall()
        assert set(seen)=={aid for aid,model,_,_ in rows if model=='gpt-5.2'}
        for aid,model,context,state in rows:
            if model=='gpt-5.2':
                assert state=='parsed'
                assert seen[aid]==('fast' if context=='reactive' else 'slow'),(context,seen[aid])
        arms.append(dict(arm=arm,fast=sum(r=='fast' for r in seen.values()),slow=sum(r=='slow' for r in seen.values()),embedding_excluded=len(rows)-len(seen)))
    loops=[read(f) for f in sorted((HERE/'loopback').glob('*.json'))]
    assert len(loops)==7
    stages={}
    for case in loops:
        err=case['sdk_error']
        if err:
            assert err['attempt_id']==case['attempts'][0]['id'] and case['ledger']['unresolved_requests']==1
        stages[case['case']]=[[[v['phase'],v['event'],round(v['duration_ns']/1e6,3)] for v in a['events'] if 'duration_ns' in v] for a in case['attempts']]
    assert next(c for c in loops if c['case']=='tcp_error')['sdk_error']['exception_classes']==next(c for c in loops if c['case']=='tls_timeout')['sdk_error']['exception_classes']
    print(json.dumps(dict(prior_entry=old,prior_live=live,scope_refusals=len(controls),source_files=len(current),matched_ledger_ids=arms,
        loopback_cases=stages,loopback_sdk_attempts=sum(len(c['attempts']) for c in loops),real_cloud_dispatches=0,prior_cloud_reservation=19629),indent=2))

if __name__=='__main__':
    main()
