"""Substantive re-integration of actual SDK/HTTP fixtures, never real model evidence."""
from collections import Counter
from contextlib import contextmanager
import gzip,hashlib,json,sqlite3,sys
from pathlib import Path
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[2]
sys.path[:0]=[str(ROOT/'src'),str(ROOT)]
from responsivegpt.domain.preference_state import content_hash
from responsivegpt.interface.g6_cloud_development import ledger_cost
from responsivegpt.simulation.longitudinal_env import bounded_travel,lead_acceleration
from responsivegpt.evaluation.staged_preference import score_frozen_phase
from responsivegpt.evaluation.preference_fixed_windows import FixedWindowPreferenceEvaluator

def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
@contextmanager
def db_read(path):
    wal=Path(str(path)+'-wal');assert not wal.exists() or wal.stat().st_size==0
    db=sqlite3.connect(path.resolve().as_uri()+'?mode=ro&immutable=1',uri=True);db.row_factory=sqlite3.Row
    try:yield db
    finally:db.close()

def main():
    tests=json.loads((HERE/'offline-final-v5/result.json').read_text());assert tests['success'] and tests['run']==609 and tests['blocked_socket_attempts']==0
    for name,want in tests['source_sha256'].items():assert sha(ROOT/name)==want
    raw=HERE/'offline-final-v5/fixtures/g6_cloud_raw';arms=('fixed_profile','full_history_direct','transparent_update','respond_pattern_plus_transparent','full')
    report=[];total_responses=total_history=frozen_history=0;metric_status=Counter()
    all_targets=set();all_contexts=set()
    for arm in arms:
        path=raw/arm;cfg=json.loads((path/'config.json').read_text());summary=json.loads((path/'summary.json').read_text())
        owner=json.loads((path/'run_identity.json').read_text());study=json.loads((path/'study.json').read_text());capsule=json.loads((path/'freeze-capsule.json').read_text())
        assert summary['technical_complete'] and summary['source_frames']==900 and summary['frozen_state_checks']==300 and summary['frozen_store_unchanged']
        assert owner['identity']['config']==cfg and owner['identity']['study']==study and owner['run_id']==summary['run_id']==capsule['run_id']
        assert cfg['inference_mode']=='g6_cloud_development' and summary['formal_result_eligibility']=='DEVELOPMENT_ONLY'
        assert capsule['source_frame']==600 and capsule['source_time_s']==120 and capsule['run_limits']==cfg['run_limits']
        assert sha(path/'preferences.sqlite')==capsule['preference_store_sha256'] and sha(path/'study.json')==capsule['study_sha256']
        inputs=path/'declared-inputs';plan=json.loads((inputs/'development-plan.json').read_text())
        assert sha(inputs/'development-plan.json')==cfg['g6_binding']['plan_sha256']
        assert sha(inputs/'authorization.json')==cfg['g6_binding']['authorization_sha256']
        for field in ('split','targets','exposure_index'):assert sha(inputs/plan[field])==plan[field+'_sha256']
        for name,want in plan['source_sha256'].items():assert sha(ROOT/name)==want
        assert plan['binding']['chat_endpoint']['host']=='api.highwayapi.ai'
        with gzip.open(path/'trajectory.jsonl.gz','rt') as f:rows=[json.loads(line) for line in f]
        assert len(rows)==900
        for index,item in enumerate(rows):
            execution=item['execution'];out=execution['outcome'];before,after=out['before'],out['after']
            assert item['source_frame']==index==execution['observation']['source_frame']
            assert execution['observation']['source_time_s']==index/5 and out['outcome_time_s']==(index+1)/5
            assert content_hash(after)==out['state_hash'] and out['observation']==execution['observation']
            assert execution['decision_result']['final_accel_mps2']==out['executed_accel_mps2']
            d,v=bounded_travel(before['ego_speed_mps'],out['executed_accel_mps2'])
            assert abs(v-after['ego_speed_mps'])<1e-9 and abs(after['ego_x_m']-before['ego_x_m']-d)<1e-9
            episode=int(item['episode_id'].split(':')[1]);program=cfg['programs'][episode]
            d,v=bounded_travel(before['lead_speed_mps'],lead_acceleration(program,before['local_frame']))
            assert abs(v-after['lead_speed_mps'])<1e-9 and abs(after['lead_x_m']-before['lead_x_m']-d)<1e-9
            if index>=600:
                assert episode==2 and execution['effective_snapshot']['profile_version']==capsule['state']['version']
                assert execution['effective_snapshot']['values']==capsule['state']['values']
                assert execution['effective_snapshot']['context_group_id']==study['phases'][1]['context_groups'][0]
        for k,v in study['evaluation_initial'].items():assert rows[600]['execution']['observation'][k]==v
        with db_read(path/'preferences.sqlite') as db:
            counts={name:db.execute('SELECT count(*) FROM '+name).fetchone()[0] for name in capsule['table_counts']}
            assert counts==capsule['table_counts'] and counts['feedback']==8 and counts['decisions']==120
            assert not db.execute("SELECT 1 FROM decisions WHERE decision_id LIKE 'episode:2:%'").fetchone()
            feedback={r['feedback_id']:json.loads(r['body']) for r in db.execute('SELECT feedback_id,body FROM feedback')}
        with db_read(path/'evaluation/scores.sqlite') as db:
            withheld=list(db.execute("SELECT * FROM deliveries WHERE decision_id LIKE 'episode:2:%'"));assert len(withheld)==4
            assert all(json.loads(r['result'])['status']=='withheld_frozen_evaluation' and r['feedback_id'] not in feedback for r in withheld)
        histories=frozen_histories=0;kinds=Counter()
        with db_read(path/'requests.sqlite') as db:
            owners=list(db.execute('SELECT * FROM owner'));assert len(owners)==1 and owners[0]['run_id']==owner['run_id']
            attempts=list(db.execute('SELECT * FROM attempts'));assert len(attempts)==summary['cost']['attempts']>capsule['cost_before_frozen']['attempts']
            assert len(attempts)<=cfg['run_limits']['max_attempts']
            bound=list(db.execute("SELECT detail FROM events WHERE state='run_limits_bound'"));assert len(bound)==1 and json.loads(bound[0]['detail'])==cfg['run_limits']
            for row in attempts:
                assert row['response'] and hashlib.sha256(row['response'].encode()).hexdigest()==row['response_sha256']
                assert row['state'] not in ('prepared','dispatch_started','unknown','invalid_response')
                kinds[row['context']]+=1;request=json.loads(row['request'])
                if row['context']=='preference':assert json.loads(request['messages'][-1]['content'])['task']['snapshot']['source_time_s']<120
                if row['context']=='retrieval':
                    assert row['usage_status']=='unknown' and row['state']=='parsed'
                    vector=json.loads(json.loads(row['response'])['http_text'])
                    assert vector['embedding'] and 'prompt_eval_count' not in vector
                else:
                    assert row['usage_status']=='known'
                    response=json.loads(row['response']);assert response['reported_model']=='gpt-5.2' and response['protocol_error'] is None
                if arm=='full_history_direct' and row['context']=='reactive':
                    text=request['messages'][-1]['content'];view,_=json.JSONDecoder().raw_decode(text.split('[Complete Controlled Feedback History; no truncation]\n',1)[1])
                    assert not view['truncated'];histories+=1
                    assert {e['feedback']['feedback_id'] for e in view['items']}=={k for k,v in feedback.items() if v['arrived_at_time_s']<=view['source_time_s']}
                    if view['source_time_s']>=120:
                        assert view['item_count']==8 and view['items']==capsule['complete_feedback_history']['items'];frozen_histories+=1
            total_responses+=len(attempts)
        accounting=ledger_cost(path/'requests.sqlite',embedding_model=plan['binding']['embedding_model'])
        assert accounting['local_embedding_unmetered']==kinds['retrieval']
        assert accounting['local_embedding_reserved_tokens']==summary['cost']['reserved_tokens']
        assert accounting['unresolved_requests']==accounting['unknown_usage_requests']==0
        pids={json.loads(line)['pid'] for line in (path/'provider_calls.jsonl').read_text().splitlines()};assert len(pids)==2
        if arm in ('transparent_update','respond_pattern_plus_transparent'):
            approvals=[json.loads(line) for line in (path/'g6-local-approvals.jsonl').read_text().splitlines()]
            assert len(approvals)==8 and all(v['source']=='deterministic_transparent_approval_not_LLM' for v in approvals)
        with db_read(path/'slow.sqlite') as db:
            for row in db.execute('SELECT kind,body FROM tasks'):
                body=json.loads(row['body'])
                if row['kind']=='preference':assert body['snapshot']['source_time_s']<120
                elif body['snapshot']['source_time_s']>=120:assert body['cache_context']['protocol'].startswith('frozen_evaluation:')
        z=json.loads((path/'evaluation/targets.json').read_text())['targets'];user=cfg['users'][0]
        metric=score_frozen_phase(user,rows,targets=z,initial_gap_m=study['evaluation_initial']['gap_m'])
        adaptation=FixedWindowPreferenceEvaluator(z,initial_gap_m=cfg['initial']['gap_m']).score_run(user,rows[:600])
        metric_status[metric['status']]+=1
        report.append(dict(arm=arm,frames=900,freeze_sha256=capsule['preference_store_sha256'],state_checks=300,
            withheld=4,attempts=len(attempts),contexts=dict(kinds),accounting=accounting,history_prompts=histories,frozen_history_prompts=frozen_histories,
            sdk_pids=sorted(pids),frozen_metric=metric,adaptation_metric=adaptation))
        total_history+=histories;frozen_history+=frozen_histories
    wall=json.loads((HERE/'offline-final-v5/fixtures/preference/g6_cloud_actual_process_group_wall_stop.json').read_text())
    first=wall['report']['runs'][0];assert first['status']=='INTERRUPTED_WALL_LIMIT' and first['cost']['reserved_tokens']==12345 and first['cost']['unresolved_requests']==1
    assert wall['fast_terminated'] and wall['slow_terminated'];assert len(wall['report']['runs'])==5
    result=dict(result='PASS_SDK_PATH_ENGINEERING_ONLY',matched_arms=5,reintegrated_frames=4500,frozen_state_hash_checks=1500,
        withheld_frozen_feedback=20,raw_response_sha256_verified=total_responses,full_history_reactive_prompts=total_history,
        frozen_history_prompts=frozen_history,frozen_metric_status=dict(metric_status),runs=report,
        actual_process_group_stop=dict(fast_terminated=wall['fast_terminated'],slow_terminated=wall['slow_terminated'],reserved_tokens=12345,unknown_attempts=1),
        real_model_calls=0,scientific_claims='NOT_EVALUATED',scope='Actual production SDK/HTTP interfaces mocked at external boundary; no real language model effect or formal variance')
    (HERE/'raw-content-review.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps({k:v for k,v in result.items() if k!='runs'}))
if __name__=='__main__':main()
