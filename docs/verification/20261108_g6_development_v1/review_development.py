"""Read raw G6 development outputs; do not promote fixture results to science."""
from collections import Counter
import csv
import gzip
import hashlib
import json
from pathlib import Path
import sqlite3
import sys
from urllib.parse import quote

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT/'src'))
from responsivegpt.domain.preference_state import content_hash
from responsivegpt.evaluation.preference_development import FeasibleTargetEvaluator
from responsivegpt.simulation.longitudinal_env import bounded_travel, lead_acceleration

HERE = Path(__file__).resolve().parent
DEV = HERE/'development'


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def db_read(path):
    wal = path.with_name(path.name+'-wal')
    assert not wal.exists() or wal.stat().st_size == 0, 'A live WAL must not be ignored'
    db = sqlite3.connect('file:'+quote(str(path), safe='/')+'?mode=ro&immutable=1', uri=True)
    db.row_factory = sqlite3.Row
    db.execute('PRAGMA query_only=ON')
    return db


def history_check(history, feedback):
    assert history['truncated'] is False and history['item_count'] == len(history['items'])
    time = history['source_time_s']
    expected = {e['feedback_id'] for e in feedback if e['arrived_at_time_s'] <= time}
    actual = {x['feedback']['feedback_id'] for x in history['items']}
    assert actual == expected, (actual, expected)
    assert all(x['feedback']['user_id'] == history['user_id'] for x in history['items'])
    assert len(history['items']) <= 8


def main():
    identity = json.loads((DEV/'identity.json').read_text())
    assert identity['scope'] == 'ZERO_API_ENGINEERING_ONLY'
    assert digest(DEV/'run-manifest.csv') == identity['manifest_sha256']
    for path, sha in identity['source_sha256'].items():
        assert digest(ROOT/path) == sha, 'Source changed during development'
    manifest = list(csv.DictReader((DEV/'run-manifest.csv').open()))
    status = json.loads((DEV/'run-status.json').read_text())
    assert len(manifest) == len(status['runs']) == 16 and status['missing'] == 0
    assert all(row['status'] == 'COMPLETED' and row['exit_code'] == 0 for row in status['runs'])
    output = []; all_attempts = 0; all_frames = 0; all_histories = 0
    for slot in manifest:
        cfg = json.loads((ROOT/slot['config_path']).read_text())
        assert content_hash(cfg) == slot['config_sha256']
        path = ROOT/slot['raw_path']; result = json.loads((path/'g6-result.json').read_text())
        owner = json.loads((path/'run_identity.json').read_text())
        assert owner['run_id'] == result['run_id']
        assert owner['identity']['source'] == {p: h for p, h in identity['source_sha256'].items() if p.startswith('src/')}
        with gzip.open(path/'trajectory.jsonl.gz', 'rt') as handle:
            rows = [json.loads(line) for line in handle]
        assert len(rows) == 600
        for index, row in enumerate(rows):
            assert row['source_frame'] == index
            execution = row['execution']; out = execution['outcome']; obs = execution['observation']
            assert obs['source_frame'] == index and obs['source_time_s'] == index/5
            assert out['observation'] == obs and content_hash(out['after']) == out['state_hash']
            assert execution['decision_result']['snapshot_hash'] == execution['effective_snapshot']['effective_hash']
            assert out['executed_accel_mps2'] == execution['decision_result']['final_accel_mps2']
            before = out['before']; after = out['after']
            distance, speed = bounded_travel(before['ego_speed_mps'], out['executed_accel_mps2'])
            assert abs(after['ego_speed_mps']-speed) < 1e-9 and abs(after['ego_x_m']-before['ego_x_m']-distance) < 1e-9
            episode = int(row['episode_id'].split(':')[1]); program = cfg['execution']['programs'][episode % 2]
            distance, speed = bounded_travel(before['lead_speed_mps'], lead_acceleration(program, before['local_frame']))
            assert abs(after['lead_speed_mps']-speed) < 1e-9 and abs(after['lead_x_m']-before['lead_x_m']-distance) < 1e-9
        targets = json.loads(Path(cfg['targets_path']).read_text()); user = cfg['execution']['users'][0]
        metric = FeasibleTargetEvaluator(targets).score(user, [r['execution'] for r in rows], required_frames=600)
        assert metric == result['candidate_metric']
        with db_read(path/'preferences.sqlite') as db:
            feedback = [json.loads(row[0]) for row in db.execute('SELECT body FROM feedback ORDER BY feedback_id')]
            assert len(feedback) == result['feedback_count'] == 8
            assert db.execute('SELECT max(version) FROM versions').fetchone()[0] == result['final_profile']['version']
        histories = 0; request_kinds = Counter(); states = Counter()
        with db_read(path/'requests.sqlite') as db:
            attempts = list(db.execute('SELECT * FROM attempts'))
            assert len(attempts) == result['summary']['cost']['attempts']
            for attempt in attempts:
                request_kinds[attempt['context']] += 1; states[attempt['state']] += 1
                assert attempt['response'] is not None
                assert hashlib.sha256(attempt['response'].encode()).hexdigest() == attempt['response_sha256']
                assert attempt['state'] not in ('prepared','dispatch_started','unknown','invalid_response')
                request = json.loads(attempt['request'])
                if attempt['context'] == 'reactive' and cfg['arm'] == 'full_history_direct':
                    text = request['messages'][-1]['content']
                    marker = '[Complete Controlled Feedback History; no truncation]\n'
                    history, end = json.JSONDecoder().raw_decode(text.split(marker,1)[1])
                    history_check(history, feedback); histories += 1
                if attempt['context'] == 'preference' and cfg['arm'] == 'full_history_direct':
                    history = json.loads(request['messages'][-1]['content'])['task']['complete_feedback_history']
                    history_check(history, feedback); histories += 1
        assert cfg['arm'] != 'fixed_profile' or result['final_profile']['version'] == 0
        assert all(len([e for e in feedback if e['target_decision_id'].startswith('episode:'+str(k)+':')]) == 4 for k in range(2))
        # Worst-case bounds retain undefined frames, rather than presenting a
        # favorable complete-case mean. Physical squared action error is [0,1].
        known_sum = (metric['diagnostic_observed_mean'] or 0.) * metric['valid_count']
        unknown = 600-metric['valid_count']
        bounds = [known_sum/600, (known_sum+unknown)/600]
        output.append(dict(unit_id=cfg['unit_id'], arm=cfg['arm'], run_id=result['run_id'], frames=600,
            feedback=8, profile_version=result['final_profile']['version'], metric=metric,
            partial_identification_bounds=bounds, request_kinds=dict(request_kinds), request_states=dict(states),
            complete_histories_verified=histories, raw_path=slot['raw_path']))
        all_frames += 600; all_attempts += len(attempts); all_histories += histories
    review = dict(result='PASS_RAW_ENGINEERING_REVIEW', real_network_calls=0, slots=16,
        frames_reintegrated=all_frames, request_responses_verified=all_attempts,
        full_histories_verified=all_histories, candidate_metric_statuses=dict(Counter(r['metric']['status'] for r in output)),
        paired_independent_development_units=4, formal_variance_estimate_available=False,
        scientific_claims_unchanged=True, rows=output)
    (HERE/'raw-development-review.json').write_text(json.dumps(review,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps({k:v for k,v in review.items() if k!='rows'}))


if __name__ == '__main__':
    main()
