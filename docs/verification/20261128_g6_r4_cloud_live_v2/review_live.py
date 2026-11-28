"""Read completed batch artifacts and reconcile them to the approved plan."""
from collections import Counter
from contextlib import closing
import gzip
import hashlib
import json
import math
from pathlib import Path
import sqlite3
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
RUN = HERE / 'raw'
sys.path.insert(0, str(ROOT / 'src'))
from responsivegpt.domain.preference_state import content_hash
from responsivegpt.infrastructure.execution_store import unpack_body
from responsivegpt.simulation.longitudinal_env import bounded_travel, lead_acceleration
from responsivegpt.evaluation.staged_preference import score_frozen_phase
from responsivegpt.evaluation.preference_fixed_windows import FixedWindowPreferenceEvaluator

def sha(path):
    digest = hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(block)
    return digest.hexdigest()

def read(path):
    return json.loads(path.read_text())

def db_read(path):
    wal = path.with_name(path.name + '-wal')
    if wal.exists() and wal.stat().st_size:
        path = HERE/'replayed-sqlite'/path.relative_to(RUN)
        assert path.is_file(), 'Replay captured WAL before review'
    db = sqlite3.connect(path.resolve().as_uri() + '?mode=ro&immutable=1', uri=True)
    db.row_factory = sqlite3.Row
    return closing(db)

def review_requests(root, model):
    source = root / 'requests.sqlite'
    totals = Counter()
    by_context = {}
    invalid = []
    unresolved = []
    if not source.is_file():
        return dict(totals={}, by_context={}, invalid=[], unresolved=[])
    with db_read(source) as db:
        states = db.execute('SELECT * FROM attempts ORDER BY rowid').fetchall()
        for row in states:
            context = row['context']
            metrics = by_context.setdefault(context, Counter())
            metrics['attempts'] += 1
            metrics[row['state']] += 1
            local = context == 'retrieval' and row['model'] == model
            metrics['local_attempts' if local else 'chat_attempts'] += 1
            if row['response'] is not None:
                assert hashlib.sha256(row['response'].encode()).hexdigest() == row['response_sha256']
                metrics['responses_verified'] += 1
            if row['usage_status'] == 'known':
                usage = json.loads(row['usage'])
                for key in ('prompt_tokens', 'completion_tokens', 'cached_tokens', 'total_tokens'):
                    metrics['known_' + key] += usage.get(key, 0)
            else:
                metrics['reserved_tokens'] += row['reservation']
                if local and row['state'] == 'parsed' and row['response'] is not None:
                    metrics['local_embedding_unmetered'] += 1
                    metrics['local_embedding_reserved_tokens'] += row['reservation']
                else:
                    metrics['unknown_usage_requests'] += 1
            if row['state'] in ('prepared', 'dispatch_started', 'unknown'):
                metrics['unresolved_requests'] += 1
            if row['state'] in ('prepared', 'dispatch_started', 'unknown', 'invalid_response'):
                details = []
                for event in db.execute("SELECT detail FROM events WHERE attempt_id=? AND state IN ('unknown','invalid_response') ORDER BY seq",
                                        (row['attempt_id'],)):
                    detail = json.loads(event[0])
                    # Preserve raw bodies in SQLite. Expose only classification metadata.
                    details.append({k: v for k, v in detail.items()
                                    if k in ('error_class', 'status_code', 'reason', 'protocol_error')})
                item = dict(context=context, state=row['state'], attempt_id=row['attempt_id'],
                            reservation=row['reservation'], details=details)
                (invalid if row['state'] == 'invalid_response' else unresolved).append(item)
    for metrics in by_context.values():
        totals.update(metrics)
    return dict(totals=dict(totals), by_context={k: dict(v) for k, v in by_context.items()},
                invalid=invalid, unresolved=unresolved)

def review_frames(root, slot, targets):
    source = root / 'execution.sqlite'
    if not source.exists():
        return dict(frames=0, frozen_frames=0, stops=[])
    with db_read(source) as db:
        rows = []
        stops = [dict(frame=row['frame_id'], **json.loads(row['body']))
                 for row in db.execute('SELECT frame_id,body FROM stops ORDER BY seq')]
        for frame, body, digest in db.execute("SELECT frame_id,body,body_hash FROM phases WHERE phase='outcome' ORDER BY frame_id"):
            value = unpack_body(body)
            assert content_hash(value) == digest
            rows.append(dict(source_frame=frame, **value))
    if (root/'trajectory.jsonl.gz').exists():
        with gzip.open(root/'trajectory.jsonl.gz', 'rt') as stream:
            assert [json.loads(line) for line in stream] == rows
    counts = Counter()
    for frame, item in enumerate(rows):
        execution = item['execution']
        out = execution['outcome']
        before, after = out['before'], out['after']
        assert frame == item['source_frame'] == execution['observation']['source_frame']
        assert execution['observation']['source_time_s'] == frame / 5
        assert out['outcome_time_s'] == (frame + 1) / 5
        assert content_hash(after) == out['state_hash']
        assert execution['decision_result']['final_accel_mps2'] == out['executed_accel_mps2']
        dist, speed = bounded_travel(before['ego_speed_mps'], out['executed_accel_mps2'])
        assert math.isclose(after['ego_speed_mps'], speed, rel_tol=0, abs_tol=1e-9)
        assert math.isclose(after['ego_x_m']-before['ego_x_m'], dist, rel_tol=0, abs_tol=1e-9)
        episode = int(item['episode_id'].split(':')[1])
        program = slot['public_execution']['programs'][episode]
        dist, speed = bounded_travel(before['lead_speed_mps'], lead_acceleration(program, before['local_frame']))
        assert math.isclose(after['lead_speed_mps'], speed, rel_tol=0, abs_tol=1e-9)
        assert math.isclose(after['lead_x_m']-before['lead_x_m'], dist, rel_tol=0, abs_tol=1e-9)
        counts['collision_frames'] += int(out['collision'])
        counts['hard_violation_frames'] += execution['decision_result']['compliance'] == 'violation'
        counts['intervention_frames'] += 'common_constraint_projection' in execution['controller']['intervention_reasons']
    user = slot['public_execution']['users'][0]
    adaptation = FixedWindowPreferenceEvaluator(targets, initial_gap_m=slot['public_execution']['initial']['gap_m']).score_run(user, rows[:600])
    frozen = score_frozen_phase(user, rows, targets=targets, initial_gap_m=slot['evaluation_initial']['gap_m'])
    stored = root/'g6-development-result.json'
    if stored.is_file():
        result = read(stored)
        assert result['adaptation'] == adaptation and result['frozen_evaluation'] == frozen
        assert result['summary']['source_frames'] == len(rows)
    return dict(frames=len(rows), frozen_frames=max(0,len(rows)-600), counts=dict(counts),
                stops=stops, adaptation=adaptation, frozen=frozen)

def main():
    plan_path = RUN/'development-plan.json'
    plan = read(plan_path)
    authorization = RUN/'authorization.json'
    plan_sha = sha(plan_path)
    approval_sha = sha(authorization)
    assert read(authorization)['plan_sha256'] == plan_sha
    assert all(sha(ROOT/name) == digest for name,digest in plan['source_sha256'].items())
    targets = read(RUN/plan['targets'])['targets_by_unit']
    status = read(RUN/'batch-status.json')
    assert status['plan_sha256'] == plan_sha and status['authorization_sha256'] == approval_sha
    assert len(status['runs']) == len(plan['slots']) == 5
    totals = Counter()
    records = []
    for slot, item in zip(plan['slots'], status['runs']):
        assert slot['slot_id'] == item['slot_id']
        root = RUN/'runs'/slot['slot_id']
        record = dict(slot_id=slot['slot_id'], unit_id=slot['unit_id'], arm=slot['arm'],
                      batch_status=item['status'], exit_code=item.get('exit_code'))
        if root.exists():
            if (root/'config.json').is_file():
                binding = read(root/'config.json')['g6_binding']
                assert binding['plan_sha256'] == plan_sha and binding['authorization_sha256'] == approval_sha
            entry_path = root/'candidate-entry.json'
            if entry_path.is_file():
                entry = read(entry_path)
                assert entry['plan_sha256'] == plan_sha and entry['comparison'] == plan['candidate']
                assert entry['run_id'] == read(root/'run_identity.json')['run_id']
                assert entry['effective_method'] == (plan['candidate']['method_hash'] if slot['arm'] == 'full' else slot['arm'])
                record['entry_sha256'] = sha(entry_path)
            else:
                assert item['status'] != 'COMPLETED'
            requests = review_requests(root, plan['binding']['embedding_model'])
            frames = review_frames(root, slot, targets[slot['unit_id']])
            totals.update(requests['totals'])
            totals['executed_frames'] += frames['frames']
            totals['frozen_frames'] += frames['frozen_frames']
            record.update(requests=requests, trajectory=frames)
            if item.get('cost') is not None:
                for name in ('attempts','reserved_tokens','unresolved_requests','unknown_usage_requests',
                             'local_embedding_unmetered','local_embedding_reserved_tokens'):
                    assert item['cost'][name] == requests['totals'].get(name, 0)
                assert item['cost']['known_tokens'] == requests['totals'].get('known_total_tokens', 0)
        else:
            assert item['status'].startswith('NOT_STARTED')
            record['declared_missing_frozen'] = score_frozen_phase(
                slot['public_execution']['users'][0], [], targets=targets[slot['unit_id']],
                initial_gap_m=slot['evaluation_initial']['gap_m'])
        records.append(record)
    assert totals['attempts'] <= plan['budgets']['max_attempts']
    assert totals['known_total_tokens'] + totals['reserved_tokens'] <= plan['budgets']['max_tokens']
    output = dict(plan_sha256=plan_sha, authorization_sha256=approval_sha,
        elapsed_seconds=status['wall_elapsed_s'], statuses=dict(Counter(r['batch_status'] for r in records)),
        totals=dict(totals), records=records, formal_N=None, scientific_claims='NOT_EVALUATED')
    (HERE/'live-content-review.json').write_text(json.dumps(output,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps({k:v for k,v in output.items() if k!='records'}))
if __name__ == '__main__':
    main()
