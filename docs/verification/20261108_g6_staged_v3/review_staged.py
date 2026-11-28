"""Read actual stage journals, state images, prompts, budgets and physical steps."""
from collections import Counter
from contextlib import contextmanager
import csv,gzip,hashlib,json,sqlite3,sys
from pathlib import Path
from urllib.parse import quote
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[2];DEV=HERE/'development'
sys.path.insert(0,str(ROOT/'src'))
from responsivegpt.domain.preference_state import content_hash
from responsivegpt.evaluation.preference_fixed_windows import FixedWindowPreferenceEvaluator
from responsivegpt.evaluation.staged_preference import score_frozen_phase
from responsivegpt.infrastructure.execution_store import unpack_body
from responsivegpt.simulation.longitudinal_env import bounded_travel,lead_acceleration


def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()


@contextmanager
def db_read(path):
    wal=path.with_name(path.name+'-wal');assert not wal.exists() or wal.stat().st_size==0
    db=sqlite3.connect('file:'+quote(str(path),safe='/')+'?mode=ro&immutable=1',uri=True);db.row_factory=sqlite3.Row
    db.execute('PRAGMA query_only=ON')
    try:yield db
    finally:db.close()


def read_rows(path):
    with gzip.open(path/'trajectory.jsonl.gz','rt') as f:return [json.loads(line) for line in f]


def numeric_signature(rows):
    return content_hash([dict(after=r['execution']['outcome']['after'],bias=r['execution']['bias_mps2'],
        values=r['execution']['effective_snapshot']['values'],version=r['execution']['effective_snapshot']['profile_version']) for r in rows])


def main():
    identity=json.loads((DEV/'identity.json').read_text());assert identity['scope']=='ZERO_API_STAGED_DEVELOPMENT_ONLY'
    for name,want in identity['source_sha256'].items():assert sha(ROOT/name)==want
    assert sha(DEV/'run-manifest.csv')==identity['manifest_sha256']
    manifest=list(csv.DictReader((DEV/'run-manifest.csv').open()));statuses=json.loads((DEV/'run-status.json').read_text())
    assert len(manifest)==len(statuses['runs'])==20 and statuses['missing']==0
    assert all(s['status']=='COMPLETED' and s['exit_code']==0 for s in statuses['runs'])
    report=[];total_attempts=0;history_packets=0;frozen_history_packets=0;withheld_total=0;all_patterns=Counter()
    signatures={}
    for slot in manifest:
        cfg=json.loads((ROOT/slot['config_path']).read_text());assert content_hash(cfg)==slot['config_sha256']
        assert sha(Path(cfg['targets_path']))==slot['targets_sha256']
        path=ROOT/slot['raw_path'];result=json.loads((path/'g6-staged-result.json').read_text());rows=read_rows(path)
        assert len(rows)==900 and result['summary']['technical_complete']
        owner=json.loads((path/'run_identity.json').read_text());study=json.loads((path/'study.json').read_text())
        assert owner['run_id']==result['run_id'] and owner['identity']['study']==study
        capsule=json.loads((path/'freeze-capsule.json').read_text());assert capsule==result['freeze_capsule']
        assert sha(path/'study.json')==capsule['study_sha256']==result['summary']['study_sha256']
        assert capsule['source_frame']==600 and capsule['source_time_s']==120.
        assert capsule['run_id']==owner['run_id'] and capsule['owned_identity_hash']==owner['identity_hash']
        assert capsule['run_limits']==cfg['execution']['run_limits']
        assert capsule['old_cache_context']['protocol']!=capsule['new_cache_context']['protocol']
        assert sha(path/'preferences.sqlite')==capsule['preference_store_sha256']
        assert result['summary']['frozen_state_checks']==300 and result['summary']['frozen_store_unchanged']
        assert result['final_profile']==capsule['state']
        assert len(capsule['complete_feedback_history']['items'])==8
        for index,item in enumerate(rows):
            execution=item['execution'];out=execution['outcome'];before,after=out['before'],out['after']
            assert item['source_frame']==index==execution['observation']['source_frame']
            assert execution['observation']['source_time_s']==index/5 and out['outcome_time_s']==(index+1)/5
            assert out['observation']==execution['observation'] and content_hash(after)==out['state_hash']
            assert execution['decision_result']['final_accel_mps2']==out['executed_accel_mps2']
            d,v=bounded_travel(before['ego_speed_mps'],out['executed_accel_mps2'])
            assert abs(after['ego_speed_mps']-v)<1e-9 and abs(after['ego_x_m']-before['ego_x_m']-d)<1e-9
            episode=int(item['episode_id'].split(':')[1]);program=cfg['execution']['programs'][episode]
            d,v=bounded_travel(before['lead_speed_mps'],lead_acceleration(program,before['local_frame']))
            assert abs(after['lead_speed_mps']-v)<1e-9 and abs(after['lead_x_m']-before['lead_x_m']-d)<1e-9
            if index>=600:
                assert episode==2 and execution['effective_snapshot']['profile_version']==capsule['state']['version']
                assert execution['effective_snapshot']['values']==capsule['state']['values']
                assert execution['effective_snapshot']['context_group_id']==study['phases'][1]['context_groups'][0]
            else:
                assert execution['effective_snapshot']['context_group_id']==study['phases'][0]['context_groups'][episode]
        initial_test=rows[600]['execution']['observation']
        for name,value in cfg['evaluation_initial'].items():assert initial_test[name]==value
        targets=json.loads(Path(cfg['targets_path']).read_text());user=cfg['execution']['users'][0]
        adaptation=FixedWindowPreferenceEvaluator(targets,initial_gap_m=cfg['execution']['initial']['gap_m']).score_run(user,rows[:600])
        frozen=score_frozen_phase(user,rows,targets=targets,initial_gap_m=cfg['evaluation_initial']['gap_m'])
        assert adaptation==result['adaptation_metric'] and frozen==result['frozen_evaluation_metric']
        old=ROOT/'docs/verification/20261108_g6_development_v2/development/runs'/slot['slot_id']
        assert numeric_signature(rows[:600])==numeric_signature(read_rows(old))
        signatures[(cfg['unit_id'],cfg['arm'])]=numeric_signature(rows)
        with db_read(path/'preferences.sqlite') as db:
            counts={name:db.execute('SELECT count(*) FROM '+name).fetchone()[0] for name in capsule['table_counts']}
            assert counts==capsule['table_counts'] and counts['feedback']==8 and counts['decisions']==120
            assert not db.execute("SELECT 1 FROM decisions WHERE decision_id LIKE 'episode:2:%'").fetchone()
            feedback={r['feedback_id']:json.loads(r['body']) for r in db.execute('SELECT feedback_id,body FROM feedback')}
        with db_read(path/'evaluation/scores.sqlite') as db:
            withheld=list(db.execute("SELECT * FROM deliveries WHERE decision_id LIKE 'episode:2:%'"))
            assert len(withheld)==4
            for row in withheld:
                assert json.loads(row['result'])==dict(status='withheld_frozen_evaluation',persistent_changed=False)
                assert row['feedback_id'] not in feedback
        kinds=Counter();histories=0;frozen_histories=0
        with db_read(path/'requests.sqlite') as db:
            owners=list(db.execute('SELECT * FROM owner'));assert len(owners)==1 and owners[0]['run_id']==owner['run_id']
            attempts=list(db.execute('SELECT * FROM attempts'))
            assert len(attempts)==result['summary']['cost']['attempts']>capsule['cost_before_frozen']['attempts']
            assert len(attempts)<=cfg['execution']['run_limits']['max_attempts']
            for row in attempts:
                assert row['response'] is not None and hashlib.sha256(row['response'].encode()).hexdigest()==row['response_sha256']
                assert row['state'] not in ('prepared','dispatch_started','unknown','invalid_response')
                kinds[row['context']]+=1;request=json.loads(row['request'])
                if row['context']=='preference':
                    task=json.loads(request['messages'][-1]['content'])['task'];assert task['snapshot']['source_time_s']<120
                if cfg['arm']=='full_history_direct' and row['context']=='reactive':
                    text=request['messages'][-1]['content'];view,_=json.JSONDecoder().raw_decode(text.split('[Complete Controlled Feedback History; no truncation]\n',1)[1])
                    assert view['truncated'] is False
                    assert {e['feedback']['feedback_id'] for e in view['items']}=={k for k,v in feedback.items() if v['arrived_at_time_s']<=view['source_time_s']}
                    histories+=1
                    if view['source_time_s']>=120:
                        assert view['items']==capsule['complete_feedback_history']['items']
                        assert view['item_count']==8;frozen_histories+=1
                if cfg['arm']=='full_history_direct' and row['context']=='preference':histories+=1
        with db_read(path/'slow.sqlite') as db:
            for row in db.execute('SELECT kind,body FROM tasks'):
                body=json.loads(row['body'])
                if row['kind']=='preference':assert body['snapshot']['source_time_s']<120
                elif body['snapshot']['source_time_s']>=120:assert body['cache_context']['protocol'].startswith('frozen_evaluation:')
            for pending in capsule['known_pending_tasks_withheld']:
                row=db.execute('SELECT status,result,body_hash,response_hash FROM tasks WHERE task_id=?',(pending['task_id'],)).fetchone()
                assert row['status']=='stale' and json.loads(row['result'])['reason']=='withheld_at_frozen_phase_boundary'
                assert row['body_hash']==pending['body_hash'] and row['response_hash']==pending['response_hash']
        pattern_counts=Counter()
        with db_read(path/'execution.sqlite') as db:
            for row in db.execute("SELECT frame_id,body,body_hash FROM phases WHERE phase='after_reactive' ORDER BY frame_id"):
                body=unpack_body(row['body']);assert content_hash(body)==row['body_hash'];payload=body['payload']
                if row['frame_id']>=600:
                    assert payload['protocol']=='frozen_evaluation'
                    assert payload['private_memory']['items']==capsule['production_private_memory']['items']
                if payload['decision'].get('control_policy_source')=='respond_style_pattern_plus_transparent_v1':
                    view=payload['decision']['pattern_memory'];assert view['current_pattern']['risk_level']=='low'
                    assert view['selected']['feedback_id'] in feedback
                    pattern_counts['frozen' if row['frame_id']>=600 else 'adaptation']+=1
        if cfg['arm']=='full_history_direct':assert frozen_histories==60
        report.append(dict(unit_id=cfg['unit_id'],arm=cfg['arm'],run_id=owner['run_id'],adaptation_metric=adaptation,frozen_metric=frozen,
            profile_version=capsule['state']['version'],learning_feedback=8,withheld_test_feedback=4,
            frozen_store_sha256=capsule['preference_store_sha256'],frozen_state_checks=300,request_kinds=dict(kinds),
            complete_histories_checked=histories,frozen_histories_checked=frozen_histories,pattern_counts=dict(pattern_counts),raw_path=slot['raw_path']))
        total_attempts+=len(attempts);history_packets+=histories;frozen_history_packets+=frozen_histories;withheld_total+=4;all_patterns.update(pattern_counts)
    for unit in ('dev-01','dev-02','dev-03','dev-04'):
        assert signatures[(unit,'transparent_update')]==signatures[(unit,'full_history_direct')]
    result=dict(result='PASS_STAGED_RAW_ENGINEERING_REVIEW',scope='ZERO_API_DEVELOPMENT_NOT_FORMAL',slots=20,independent_development_units=4,
        actual_frames_reintegrated=18000,adaptation_frames=12000,frozen_frames=6000,request_responses_verified=total_attempts,
        full_history_packets=history_packets,frozen_full_history_packets=frozen_history_packets,withheld_test_feedback=withheld_total,
        byte_immutable_user_stores=20,frozen_state_hash_checks=6000,unchanged_adaptation_trajectories_vs_v2=20,
        history_transparent_equal_full_trajectories=4,pattern_deployments=dict(all_patterns),
        adaptation_metric_statuses=dict(Counter(r['adaptation_metric']['status'] for r in report)),
        frozen_metric_statuses=dict(Counter(r['frozen_metric']['status'] for r in report)),
        formal_model_variance_available=False,scientific_claims_unchanged=True,rows=report)
    (HERE/'raw-staged-review.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps({k:v for k,v in result.items() if k!='rows'}))


if __name__=='__main__':main()
