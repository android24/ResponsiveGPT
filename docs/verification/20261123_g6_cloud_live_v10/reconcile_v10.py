"""Reconcile all 27 declared continuation slots, including interrupted and unstarted slots."""
from collections import Counter
from contextlib import closing
from datetime import datetime, timedelta, timezone
import gzip
import json
import math
from pathlib import Path
import re
import sqlite3
import subprocess
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT/'src'))
from responsivegpt.application.control_proposal import validate_control_proposal
from responsivegpt.application.g6_cloud_contract import sha
from responsivegpt.application.preference_reasoning import validate_output
from responsivegpt.domain.logic import coerce_json

def read(path):
    return json.loads(path.read_text())

def db_read(path):
    wal = path.with_name(path.name+'-wal')
    if wal.exists() and wal.stat().st_size:
        path = HERE/'replayed-sqlite'/path.relative_to(HERE/'raw')
        assert path.is_file(), 'Replay captured WAL before review'
    db = sqlite3.connect(path.resolve().as_uri()+'?mode=ro&immutable=1', uri=True)
    db.row_factory = sqlite3.Row
    return closing(db)

def check_wire(root, arm):
    counts = Counter()
    if not (root/'requests.sqlite').is_file():
        return {}
    feedback = {}
    if arm=='full_history_direct' and (root/'preferences.sqlite').is_file():
        with db_read(root/'preferences.sqlite') as db:
            feedback = {row['feedback_id']: json.loads(row['body'])
                        for row in db.execute('SELECT feedback_id,body FROM feedback')}
    with db_read(root/'requests.sqlite') as db:
        rows = db.execute("SELECT context,state,request,response FROM attempts WHERE response IS NOT NULL")
        for row in rows:
            if row['context'] not in ('reactive','preference','planning'):
                continue
            counts[row['context']+'_'+row['state']]+=1
            response = json.loads(row['response'])
            if row['state'] != 'parsed':
                continue
            assert response['reported_model']=='gpt-5.2' and response['protocol_error'] is None
            content = response['provider_response']['choices'][0]['message']['content']
            if row['context']=='reactive':
                user = json.loads(row['request'])['messages'][-1]['content']
                expected = json.loads(user.rsplit('\nRead-only request identity:\n',1)[1])
                provider_output = coerce_json(content)
                assert set(provider_output)=={'longitudinal_bias_mps2'}
                validate_control_proposal(dict(expected,**provider_output),expected)
                counts['native_bias_only_verified']+=1
                if arm=='full_history_direct':
                    prefix = '[Complete Controlled Feedback History; no truncation]\n'
                    history, _ = json.JSONDecoder().raw_decode(user.split(prefix,1)[1])
                    assert history['truncated'] is False and history['snapshot_hash']==expected['snapshot_hash']
                    visible = {fid for fid,event in feedback.items()
                               if event['arrived_at_time_s'] <= history['source_time_s']}
                    assert history['item_count']==len(visible)
                    assert {item['feedback']['feedback_id'] for item in history['items']}==visible
                    counts['complete_history_prompts']+=1
                    if history['source_time_s']>=120:
                        assert history['item_count']==8
                        counts['frozen_complete_history_prompts']+=1
            elif row['context']=='preference':
                task = json.loads(json.loads(row['request'])['messages'][-1]['content'])['task']
                provider_output = coerce_json(content)
                extra = provider_output['proposal'].pop('scope',None)
                if extra is not None:
                    assert extra==task['required_conclusions']['scope']
                    counts['matching_redundant_scope']+=1
                validate_output(task,provider_output)
    return dict(counts)

def check_freeze(root):
    capsule = read(root/'freeze-capsule.json')
    summary = read(root/'summary.json')
    digest = sha(root/'preferences.sqlite')
    assert capsule['source_frame']==600 and capsule['source_time_s']==120
    assert digest==capsule['preference_store_sha256']
    assert summary['frozen_state_checks']==300 and summary['frozen_store_unchanged']
    with db_read(root/'evaluation/scores.sqlite') as db:
        feedback = db.execute("SELECT result FROM deliveries WHERE decision_id LIKE 'episode:2:%'").fetchall()
    assert len(feedback)==4 and all(json.loads(row[0])['status']=='withheld_frozen_evaluation' for row in feedback)
    with gzip.open(root/'trajectory.jsonl.gz','rt') as stream:
        frames = [json.loads(line) for line in stream]
    assert len(frames)==900
    for frame in frames[600:]:
        snapshot = frame['execution']['effective_snapshot']
        assert snapshot['profile_version']==capsule['state']['version'] and snapshot['values']==capsule['state']['values']
    return dict(store_sha256=digest,state_checks=300,withheld_feedback=4)

def verify_power(marker, elapsed):
    tz = timezone(timedelta(hours=8))
    started = datetime.fromtimestamp(marker['started_epoch_s'],tz)
    ended = started + timedelta(seconds=elapsed)
    pid = marker['power_guard']['caffeinate_pid']
    log = subprocess.check_output(['/usr/bin/pmset','-g','log'],text=True)
    window = []
    assertion_events = []
    for line in log.splitlines():
        match = re.match(r'^(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d [+-]\d{4})\s+(Sleep|Wake|DarkWake|Assertions)\s+\t',line)
        if not match:
            continue
        stamp = datetime.strptime(match[1],'%Y-%m-%d %H:%M:%S %z')
        if match[2]!='Assertions' and started <= stamp <= ended:
            window.append(line.rstrip())
        if match[2]=='Assertions' and f'PID {pid}(caffeinate)' in line and started-timedelta(seconds=1) <= stamp <= ended+timedelta(seconds=4):
            assertion_events.append(line.rstrip())
    return dict(sample_window=[started.isoformat(),ended.isoformat()], sleep_wake_events=window,
                owned_assertion_events=assertion_events)

raw=HERE/'raw'
plan=read(raw/'development-plan.json')
review=read(HERE/'live-content-review.json')
marker=read(raw/'batch-started.json')
batch=read(raw/'batch-status.json')
assert plan['schema_version']=='g6_cloud_adapt_frozen_development_v7'
assert len(plan['slots'])==len(review['records'])==27
assert marker['clock_includes_suspend'] is True
assert marker['power_guard']['assertions']==['PreventSystemSleep','PreventUserIdleSystemSleep']
assert batch['pending']==0
assert review['plan_sha256']==sha(raw/'development-plan.json')
assert review['authorization_sha256']==sha(raw/'authorization.json')
assert all(sha(ROOT/name)==digest for name,digest in plan['source_sha256'].items())
wire={}
freeze={}
by_unit={}
errors={}
for slot,entry in zip(plan['slots'],review['records'],strict=True):
    assert slot['slot_id']==entry['slot_id']
    record=dict(slot_id=slot['slot_id'],arm=slot['arm'],status=entry['batch_status'])
    root=raw/'runs'/slot['slot_id']
    if root.exists():
        assert read(root/'config.json')['g6_binding']['plan_sha256']==review['plan_sha256']
        cost=entry['requests']['totals']
        cap=slot['public_execution']['run_limits']
        assert cost.get('attempts',0)<=cap['max_attempts']
        assert cost.get('known_total_tokens',0)+cost.get('reserved_tokens',0)<=cap['max_tokens']
        wire[slot['slot_id']]=check_wire(root,slot['arm'])
        trace=root/'g6-transport-errors.jsonl'
        if trace.exists():
            errors[slot['slot_id']]=[json.loads(line) for line in trace.read_text().splitlines()]
        if entry['batch_status']=='COMPLETED' or (root/'summary.json').is_file() and read(root/'summary.json').get('technical_complete'):
            assert entry['trajectory']['frames']==900 and entry['trajectory']['frozen_frames']==300
            assert cost.get('unresolved_requests',0)==cost.get('unknown_usage_requests',0)==0
            freeze[slot['slot_id']]=check_freeze(root)
    else:
        assert entry['batch_status'].startswith('NOT_STARTED')
    by_unit.setdefault(slot['unit_id'],[]).append(record)
expected=['fixed_profile','full_history_direct','transparent_update','respond_pattern_plus_transparent','full']
for unit,records in by_unit.items():
    assert [record['arm'] for record in records]==[slot['arm'] for slot in plan['slots'] if slot['unit_id']==unit]
paired=[unit for unit,records in by_unit.items() if len(records)==5 and all(record['status']=='COMPLETED' for record in records)]
totals=review['totals']
assert totals.get('attempts',0)<=plan['budgets']['max_attempts']
assert totals.get('known_total_tokens',0)+totals.get('reserved_tokens',0)<=plan['budgets']['max_tokens']
assert batch['wall_elapsed_s']<=plan['budgets']['max_wall_time_s']
result=dict(status='RECONCILED_REAL_CALIBRATION',plan_sha256=review['plan_sha256'],same_version_five_arm_units=paired,
            independent_units=7,slots_by_unit=by_unit,frozen_evaluation_checks=freeze,wire_contract=wire,
            transport_errors=errors,power=verify_power(marker,batch['wall_elapsed_s']),
            totals=totals,elapsed_seconds=batch['wall_elapsed_s'],formal_N=None,scientific_claims='NOT_EVALUATED')
(HERE/'calibration-content-review.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n')
print(json.dumps({k:v for k,v in result.items() if k not in ('slots_by_unit','frozen_evaluation_checks','wire_contract','power')},ensure_ascii=False))
