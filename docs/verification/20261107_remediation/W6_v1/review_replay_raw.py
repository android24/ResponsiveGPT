"""Substantive retained-row review of the shared CLI replay dependencies."""
from pathlib import Path
from collections import Counter
import csv,hashlib,json,sqlite3,sys
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[3];sys.path[:0]=[str(ROOT/'src'),str(ROOT)]
from responsivegpt.experiments.validate_runs import validate_run_dir
from responsivegpt.experiments.selection_manifest import validate_selection_manifest
def sha_text(text):return hashlib.sha256(text.encode()).hexdigest()
resource=HERE/'replay_resources';result=json.loads((resource/'result.json').read_text())
assert result['result']=='PASS' and result['concurrent_observed']==4 and result['code_unchanged_during_run']
assert result['complete_resume_added_provider_calls']==0
code=json.loads((HERE/'final_v4/result.json').read_text())['source_sha256']
assert json.loads((resource/'validation-manifest.json').read_text())['source_sha256']==code
reviews=[];ids=set()
for i in range(4):
    root=resource/f'run_{i}';run=root/'run';observed=json.loads((root/'resource_observation.json').read_text())
    assert observed['frames']==10000 and observed['rss_bytes']<=1024**3 and observed['output_bytes']<=512*1024**2
    assert observed['blocked_socket_attempts']==observed['real_network_calls']==0
    manifest=json.loads((run/'selection_manifest.json').read_text());validate_selection_manifest(manifest,source_sha256=manifest['source_sha256'])
    assert set(manifest['selected_ids'])==set(manifest['executed_ids'])==set(range(34))
    valid=validate_run_dir(run);assert valid['execution_valid']
    expected={(e,f) for e in range(34) for f in range(300 if e<33 else 100)};pairs=set();n=0
    with (run/'temporal_trace.jsonl').open() as stream:
        for line in stream:
            row=json.loads(line);n+=1;pairs.add((row['event_index'],row['clock']['source_frame']))
            assert row['clock']['source_time_s']==row['clock']['source_frame']/5
            assert max(row['runtime_history_lengths'].values())<=64 and row['cache_budget']['entries']<=256
    assert n==10000 and pairs==expected
    with (run/'frame_metrics.csv').open() as stream:rows=list(csv.DictReader(stream))
    assert len(rows)==10000 and {(int(v['event_index']),int(v['frame_index'])) for v in rows}==expected
    db=sqlite3.connect('file:'+str(run/'requests.sqlite')+'?mode=ro',uri=True);db.row_factory=sqlite3.Row
    owner=dict(db.execute('SELECT * FROM owner').fetchone());ids.add(owner['run_id']);calls=Counter();contexts=Counter();tokens=0
    for row in db.execute('SELECT * FROM attempts'):
        assert row['response'] and sha_text(row['response'])==row['response_sha256'] and row['usage_status']=='known'
        assert row['state'] not in ('prepared','dispatch_started','unknown')
        request=json.loads(row['request']);contexts[row['context']]+=1;tokens+=json.loads(row['usage'])['total_tokens']
        key=('embedding',sha_text(request['prompt'])) if row['context']=='retrieval' else (row['context'],sha_text(json.dumps(request,sort_keys=True)))
        calls[key]+=1
    db.close();sent=Counter()
    with (root/'provider_calls.jsonl').open() as stream:
        for line in stream:
            row=json.loads(line);sent[(row['context'] if row['kind']=='chat' else 'embedding',row['request_hash'])]+=1
    assert calls==sent and {'reactive','planning','retrieval'}<=set(contexts)
    summary=json.loads((run/'summary.json').read_text())
    assert summary['technical_complete'] and not summary['evaluation_valid'] and not summary['claim_supported']
    assert summary['request_ledger']['known_tokens']==tokens
    reviews.append({'index':i,'source_frames':n,'attempts_and_sends':sum(contexts.values()),'contexts':dict(contexts),
        'known_tokens':tokens,'owner':owner,'resources':observed,'execution_valid':True})
assert len(ids)==4
complete=json.loads((resource/'run_0/completed_resume_resource.json').read_text());assert complete['rss_bytes']<=1024**3 and complete['output_bytes']<=512*1024**2
report={'result':'PASS','command':sys.argv,'runs':reviews,'frames_total':40000,'complete_resume_added_provider_calls':0,
        'source_identity_matches_final_256_files':True,'scope':'Historical CLI engineering replay, not new-method executed trajectory or scientific support.'}
(HERE/'replay-raw-review.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n')
print({'result':'PASS','replay_frames':40000,'runs':4})
