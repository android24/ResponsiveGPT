"""Reconcile the approved two-control execution with the v5 companion slots."""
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
    assert not wal.exists() or wal.stat().st_size == 0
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

raw = HERE/'raw'
plan = read(raw/'development-plan.json')
marker = read(raw/'batch-started.json')
batch = read(raw/'batch-status.json')
review = read(HERE/'live-content-review.json')
assert marker['clock_includes_suspend'] is True
assert marker['power_guard']['assertions']==['PreventSystemSleep','PreventUserIdleSystemSleep']
assert batch['pending']==0
origin = plan['continuation']
v5 = ROOT/'docs/verification/20261111_g6_cloud_live_v5'
manifest = v5/'manifest.json'
assert sha(manifest)==origin['source_evidence_sha256']
members = read(manifest)['files']
for name in ('raw/development-plan.json','live-content-review.json','cumulative-accounting.json'):
    assert sha(v5/name)==members[name]
prior_plan = read(v5/'raw/development-plan.json')
assert sha(v5/'raw/development-plan.json')==origin['source_plan_sha256']
for key in ('binding','split_sha256','targets_sha256','exposure_index_sha256','holdout_manifest'):
    assert plan[key]==prior_plan[key]
prior = read(v5/'live-content-review.json')
prior_slots = {slot['slot_id']:slot for slot in prior_plan['slots']}
records = []
for entry in prior['records']:
    if entry['slot_id'] in origin['completed_companion_ids']:
        assert entry['unit_id']=='dev-cloud-v1-0002' and entry['batch_status']=='COMPLETED'
        assert entry['trajectory']['frames']==900
        records.append(dict(id=entry['slot_id'],version='v5',arm=entry['arm'],status=entry['batch_status'],
                            frames=entry['trajectory']['frames'],frozen=entry['trajectory']['frozen']))

freeze = {}
wire = {}
transport = {}
for slot, old_id, entry in zip(plan['slots'],origin['source_slot_ids'],review['records'],strict=True):
    assert slot['slot_id']==entry['slot_id']==old_id+'__v6'
    assert dict(slot,slot_id=old_id)==prior_slots[old_id]
    root = raw/'runs'/slot['slot_id']
    wire[entry['arm']] = check_wire(root, entry['arm'])
    trace = root/'g6-transport-errors.jsonl'
    if trace.is_file():
        transport[entry['arm']] = [json.loads(line) for line in trace.read_text().splitlines()]
    if entry['batch_status']=='COMPLETED':
        assert entry['trajectory']['frames']==900 and entry['trajectory']['frozen_frames']==300
        totals = entry['requests']['totals']
        assert totals.get('unresolved_requests',0)==totals.get('unknown_usage_requests',0)==0
        limits = slot['public_execution']['run_limits']
        assert totals['attempts']<=limits['max_attempts']
        assert totals['known_total_tokens']+totals['reserved_tokens']<=limits['max_tokens']
        freeze[entry['arm']] = check_freeze(root)
    records.append(dict(id=entry['slot_id'],version='v6',arm=entry['arm'],status=entry['batch_status'],
                        frames=entry.get('trajectory',{}).get('frames',0),
                        frozen=entry.get('trajectory',{}).get('frozen')))
assert len(records)==len({row['arm'] for row in records})==5
total = review['totals']
cumulative = dict(attempts=origin['spent_attempts']+total.get('attempts',0),
    known_plus_reserved_tokens=origin['spent_tokens']+total.get('known_total_tokens',0)+total.get('reserved_tokens',0),
    wall_seconds=origin['spent_wall_s']+math.ceil(batch['wall_elapsed_s']))
assert cumulative['attempts']<=6000 and cumulative['known_plus_reserved_tokens']<=20000000
assert cumulative['wall_seconds']<=18000
power = verify_power(marker,batch['wall_elapsed_s'])
status = Counter(row['status'] for row in records)
result = dict(unit_id='dev-cloud-v1-0002',records=records,engineering_feasibility_complete=status=={'COMPLETED':5},
              independent_units_for_new_comparison=1,same_version_five_arm_units=0,
              cumulative_v3_v4_v5_v6=cumulative, wire_contract=wire, frozen_evaluation_checks=freeze,
              transport_errors=transport, power=power, historical_failed_slots_preserved=4,
              formal_N=None, scientific_claims='NOT_EVALUATED')
(HERE/'paired-feasibility-review.json').write_text(json.dumps(result,indent=2,ensure_ascii=False)+'\n')
print(json.dumps({k:v for k,v in result.items() if k not in ('records','power')},ensure_ascii=False))
