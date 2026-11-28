"""Verify deterministic physical outcomes and the common v7 model interface."""
from collections import Counter
from contextlib import closing
import gzip
import hashlib
import json
from pathlib import Path
import sqlite3

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
OLD = ROOT/'docs/verification/20261123_g6_continuation_v9'
ARMS = ('fixed_profile','full_history_direct','transparent_update','respond_pattern_plus_transparent','full')

def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def read(path):
    return json.loads(path.read_text())

def physical_rows(path):
    cfg=read(path.parent/'config.json')
    user,=cfg['users']
    with gzip.open(path,'rt') as stream:
        for line in stream:
            row=json.loads(line)
            execution=row['execution']
            outcome=execution['outcome']
            assert outcome['user_id']==outcome['observation']['user_id']==user
            outcome['user_id']=outcome['observation']['user_id']='<fixture owner>'
            yield row['source_frame'],row['episode_id'],outcome,execution['effective_snapshot']['values']

def request_counts(path,*,v7):
    wal=path.with_name(path.name+'-wal')
    assert not wal.exists() or wal.stat().st_size==0
    counts=Counter()
    with closing(sqlite3.connect(path.resolve().as_uri()+'?mode=ro&immutable=1',uri=True)) as db:
        for context,request,response in db.execute('SELECT context,request,response FROM attempts ORDER BY rowid'):
            counts[context]+=1
            if v7 and context=='reactive':
                output=read_response(response)
                assert set(output)=={'longitudinal_bias_mps2'}
                prompt=json.loads(request)['messages'][-1]['content']
                identity=json.loads(prompt.rsplit('\nRead-only request identity:\n',1)[1])
                assert identity['decision_id'] and len(identity['snapshot_hash'])==64
    return counts

def read_response(value):
    envelope=json.loads(value)
    content=envelope['provider_response']['choices'][0]['message']['content']
    return json.loads(content)

assert sha(OLD/'manifest.json')=='d797a47ab39a14f7f71a22c05a07085873bbb6f7596f02cdcfc100eb5c74d4e4'
manifest=read(OLD/'manifest.json')
reviews=[]
for arm in ARMS:
    old=OLD/'offline-final/fixtures/g6_cloud_raw'/arm
    new=HERE/'offline-final/fixtures/g6_cloud_raw'/arm
    for name in ('requests.sqlite','trajectory.jsonl.gz','config.json'):
        assert sha(old/name)==manifest['files'][str((old/name).relative_to(OLD))]
    current=list(physical_rows(new/'trajectory.jsonl.gz'))
    assert len(current)==900 and current==list(physical_rows(old/'trajectory.jsonl.gz')),arm
    before=request_counts(old/'requests.sqlite',v7=False)
    after=request_counts(new/'requests.sqlite',v7=True)
    assert before==after
    reviews.append(dict(arm=arm,frames=900,requests_by_context=dict(after),numeric_physical_outcomes_equal=True,
                        owner_namespace='v7/v8 fixture identity retained; v10 changes bounded group-exit verification and exact continuation scope only',new_bias_only_fast_requests=after['reactive']))
test=read(HERE/'offline-final/fixtures/preference/g6_cloud_v7_common_output.json')
assert test['requests_identical'] and test['snapshot_cache_check']=='PASS' and tuple(test['arms'])==ARMS
result=dict(result='PASS_COMMON_WIRE_AND_PHYSICAL_FIXTURE_COMPATIBILITY',fixtures=reviews,real_model_calls=0,
    common_wire=test,limitation='Numeric deterministic traces and request counts match. User and run identities use v7 namespaces. Model distribution equivalence is not inferred from these fixtures.')
(HERE/'compatibility-review.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n')
print(json.dumps(result,ensure_ascii=False))
