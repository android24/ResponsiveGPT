"""Reintegrate v2 outputs, preserve original v1 results, inspect actual controls."""
from collections import Counter
from contextlib import contextmanager
import csv
import gzip
import hashlib
import json
from pathlib import Path
import sqlite3
import sys
from urllib.parse import quote

HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[2];DEV=HERE/'development'
sys.path.insert(0,str(ROOT/'src'))
from responsivegpt.domain.preference_state import content_hash
from responsivegpt.domain.feedback import FeedbackEvent
from responsivegpt.evaluation.preference_fixed_windows import FixedWindowPreferenceEvaluator,paired_interval,WINDOWS
from responsivegpt.infrastructure.execution_store import unpack_body
from responsivegpt.simulation.longitudinal_env import bounded_travel,lead_acceleration


def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()


@contextmanager
def read_db(path):
    wal=path.with_name(path.name+'-wal');assert not wal.exists() or wal.stat().st_size==0
    db=sqlite3.connect('file:'+quote(str(path),safe='/')+'?mode=ro&immutable=1',uri=True);db.row_factory=sqlite3.Row
    db.execute('PRAGMA query_only=ON')
    try:yield db
    finally:db.close()


def read_trace(path):
    with gzip.open(path/'trajectory.jsonl.gz','rt') as f:return [json.loads(line) for line in f]


def numeric_signature(rows):
    return content_hash([dict(after=r['execution']['outcome']['after'],bias=r['execution']['bias_mps2'],
        values=r['execution']['effective_snapshot']['values'],version=r['execution']['effective_snapshot']['profile_version']) for r in rows])


def check_history(view,events):
    assert view['truncated'] is False and view['item_count']==len(view['items'])
    assert {e['feedback']['feedback_id'] for e in view['items']}=={k for k,e in events.items() if e['arrived_at_time_s']<=view['source_time_s']}


def main():
    identity=json.loads((DEV/'identity.json').read_text());assert identity['scope']=='ZERO_API_ENGINEERING_ONLY'
    for p,h in identity['source_sha256'].items():assert sha(ROOT/p)==h,p
    assert sha(DEV/'run-manifest.csv')==identity['manifest_sha256']
    manifest=list(csv.DictReader((DEV/'run-manifest.csv').open()));statuses=json.loads((DEV/'run-status.json').read_text())
    assert len(manifest)==len(statuses['runs'])==20 and statuses['missing']==0
    assert all(r['exit_code']==0 and r['status']=='COMPLETED' for r in statuses['runs'])
    results=[];signatures={};frames=attempts_total=histories_total=patterns_total=local_total=0
    for slot in manifest:
        cfg=json.loads((ROOT/slot['config_path']).read_text());assert content_hash(cfg)==slot['config_sha256']
        path=ROOT/slot['raw_path'];saved=json.loads((path/'g6-result.json').read_text());rows=read_trace(path)
        assert len(rows)==600
        owner=json.loads((path/'run_identity.json').read_text());assert owner['run_id']==saved['run_id']
        assert owner['identity']['source']=={p:h for p,h in identity['source_sha256'].items() if p.startswith('src/')}
        with read_db(path/'preferences.sqlite') as db:
            events={r['feedback_id']:json.loads(r['body']) for r in db.execute('SELECT feedback_id,body FROM feedback')}
        assert len(events)==saved['feedback_count']==8
        assert all(sum(e['target_decision_id'].startswith('episode:'+str(k)+':') for e in events.values())==4 for k in (0,1))
        for i,r in enumerate(rows):
            x=r['execution'];o=x['outcome'];assert r['source_frame']==i==x['observation']['source_frame']
            assert o['observation']==x['observation'] and content_hash(o['after'])==o['state_hash']
            assert x['decision_result']['final_accel_mps2']==o['executed_accel_mps2']
            before,after=o['before'],o['after'];d,v=bounded_travel(before['ego_speed_mps'],o['executed_accel_mps2'])
            assert abs(after['ego_speed_mps']-v)<1e-9 and abs(after['ego_x_m']-before['ego_x_m']-d)<1e-9
            episode=int(r['episode_id'].split(':')[1]);program=cfg['execution']['programs'][episode%2]
            d,v=bounded_travel(before['lead_speed_mps'],lead_acceleration(program,before['local_frame']))
            assert abs(after['lead_speed_mps']-v)<1e-9 and abs(after['lead_x_m']-before['lead_x_m']-d)<1e-9
        targets=json.loads(Path(cfg['targets_path']).read_text());user=cfg['execution']['users'][0]
        metric=FixedWindowPreferenceEvaluator(targets,initial_gap_m=cfg['execution']['initial']['gap_m']).score_run(user,rows)
        assert metric==saved['fixed_window_metric']
        request_kinds=Counter();response_texts={};histories=0
        with read_db(path/'requests.sqlite') as db:
            attempts=list(db.execute('SELECT * FROM attempts'));assert len(attempts)==saved['summary']['cost']['attempts']
            for a in attempts:
                assert a['response'] is not None and hashlib.sha256(a['response'].encode()).hexdigest()==a['response_sha256']
                assert a['state'] not in ('prepared','dispatch_started','unknown','invalid_response')
                request_kinds[a['context']]+=1;request=json.loads(a['request']);response=json.loads(a['response'])
                if a['context']=='reactive':
                    text=response['provider_response']['choices'][0]['message']['content']
                    response_texts[hashlib.sha256(text.encode()).hexdigest()]=json.loads(text)
                if cfg['arm']=='full_history_direct' and a['context']=='reactive':
                    text=request['messages'][-1]['content'].split('[Complete Controlled Feedback History; no truncation]\n',1)[1]
                    view,_=json.JSONDecoder().raw_decode(text);check_history(view,events);histories+=1
                if cfg['arm']=='full_history_direct' and a['context']=='preference':
                    check_history(json.loads(request['messages'][-1]['content'])['task']['complete_feedback_history'],events);histories+=1
        patterns=0
        with read_db(path/'execution.sqlite') as db:
            for phase in db.execute("SELECT frame_id,phase,body,body_hash FROM phases WHERE phase IN ('after_reactive','outcome') ORDER BY frame_id,phase"):
                body=unpack_body(phase['body']);assert content_hash(body)==phase['body_hash']
                if phase['phase']=='outcome':assert body=={k:v for k,v in rows[phase['frame_id']].items() if k!='source_frame'}
                else:
                    decision=body['payload']['decision'];raw=response_texts[decision['raw_response_sha256']]
                    view=decision.get('pattern_memory')
                    if view:
                        assert content_hash(view)==decision['pattern_policy_sha256']
                    if decision.get('control_policy_source')=='respond_style_pattern_plus_transparent_v1':
                        patterns+=1;selected=view['selected'];event=events[selected['feedback_id']]
                        assert selected['event_sha256']==FeedbackEvent.parse(event).content_hash
                        assert event['arrived_at_time_s']<=body['payload']['snapshot']['source_time_s']
                        assert view['current_pattern']['risk_level']=='low' and view['deployment']=='matched_low_risk_pattern'
                        assert raw==decision['native_control_proposal']
                        assert decision['control_proposal']['longitudinal_bias_mps2']==selected['preferred_bias_mps2']
                    else:assert raw==decision['control_proposal']
        local=0
        if cfg['arm'] in ('transparent_update','respond_pattern_plus_transparent'):
            assert request_kinds['preference']==0
            approvals=[json.loads(z) for z in (path/'g6-local-approvals.jsonl').read_text().splitlines()]
            with read_db(path/'slow.sqlite') as db:
                tasks={r['task_id']:dict(r) for r in db.execute("SELECT * FROM tasks WHERE kind='preference'")}
            assert len(approvals)==len(tasks)==8
            for a in approvals:
                t=tasks[a['task_id']];body=json.loads(t['body']);response=json.loads(t['response'])
                assert t['status']=='collected' and a['input_sha256']==content_hash(body['payload'])
                assert a['response_sha256']==content_hash(response)==t['response_hash']
            local=len(approvals)
        signatures[(cfg['unit_id'],cfg['arm'])]=numeric_signature(rows)
        if cfg['arm'] in ('fixed_profile','full'):
            v1=ROOT/'docs/verification/20261108_g6_development_v1/development/runs'/slot['slot_id']
            assert numeric_signature(rows)==numeric_signature(read_trace(v1))
        results.append(dict(unit_id=cfg['unit_id'],arm=cfg['arm'],run_id=saved['run_id'],metric=metric,
            profile_version=saved['final_profile']['version'],pattern_selections=patterns,local_approvals=local,
            request_kinds=dict(request_kinds),full_histories_verified=histories,raw_path=slot['raw_path']))
        frames+=600;attempts_total+=len(attempts);histories_total+=histories;patterns_total+=patterns;local_total+=local
    for unit in ('dev-01','dev-02','dev-03','dev-04'):
        assert signatures[(unit,'transparent_update')]==signatures[(unit,'full_history_direct')], 'Timing/input-independent behavior differs under identical synthetic responses'
    assert patterns_total>0
    pairs=[]
    for unit in ('dev-01','dev-02','dev-03','dev-04'):
        by={r['arm']:r for r in results if r['unit_id']==unit}
        for arm in by:
            if arm!='full':pairs.append(dict(unit_id=unit,comparison='full-minus-'+arm,interval=paired_interval(by['full']['metric'],by[arm]['metric'])))
    review=dict(result='PASS_RAW_ENGINEERING_REVIEW',scope='ZERO_API_ENGINEERING_ONLY',slots=20,frames_reintegrated=frames,
        request_responses_verified=attempts_total,complete_histories_verified=histories_total,pattern_deployments_verified=patterns_total,
        deterministic_approvals_verified=local_total,matched_history_transparent_trajectories=4,
        metric_statuses=dict(Counter(r['metric']['status'] for r in results)),paired_development_units=4,
        formal_model_variance_available=False,scientific_claims_unchanged=True,rows=results,paired_intervals=pairs)
    (HERE/'raw-development-review.json').write_text(json.dumps(review,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps({k:v for k,v in review.items() if k not in ('rows','paired_intervals')}))


if __name__=='__main__':main()
