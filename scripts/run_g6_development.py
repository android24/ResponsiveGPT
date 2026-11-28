"""Bounded G6 engineering feasibility, never paid inference or formal evidence."""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
import csv
import gzip
import hashlib
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
sys.dont_write_bytecode = True


def deny_network(*args, **kwargs):
    raise AssertionError('G6 zero-API feasibility cannot make a real network request')


def save(path, value):
    from responsivegpt.infrastructure.atomic_io import atomic_json
    atomic_json(path, value)


def run_one(config_path):
    from responsivegpt.application.g6_matched_controls import MatchedDevelopmentRunner
    from responsivegpt.evaluation.preference_development import FeasibleTargetEvaluator
    config = json.loads(config_path.read_text())
    targets = json.loads(Path(config['targets_path']).read_text())
    runner = MatchedDevelopmentRunner(config['run_root'], config['execution'], targets, arm=config['arm'])
    try:
        summary = runner.run()
        rows = [row['execution'] for _, row in runner.store.rows('outcome')]
        user = config['execution']['users'][0]
        with runner.session.committer.store.connection() as db:
            state = runner.session.committer.store.load(user, db)
            feedback = [dict(row) for row in db.execute('SELECT feedback_id,status,reason,body FROM feedback ORDER BY feedback_id')]
        from responsivegpt.application.g6_matched_controls import full_feedback_history
        snapshot = runner.session.committer.snapshot(user, now_s=runner.frame / 5, context_group_id=runner.env.context_group_id)
        history = full_feedback_history(runner.session.committer.store, snapshot)
        result = dict(unit_id=config['unit_id'], arm=config['arm'], run_id=runner.owned.run_id,
            engineering_only=True, real_network_calls=0, summary=summary,
            candidate_metric=FeasibleTargetEvaluator(targets).score(user, rows, required_frames=600),
            final_profile=dict(version=state.version, values=state.values, content_hash=state.content_hash),
            feedback_count=len(feedback), feedback_statuses=dict(Counter(row['status'] for row in feedback)),
            complete_history_count=history['item_count'])
        save(Path(config['run_root']) / 'g6-result.json', result)
        return 0 if summary['technical_complete'] else 1
    finally:
        runner.close()


def prepare_and_run(output, jobs):
    from responsivegpt.application.g6_matched_controls import ARMS, VERSION
    from responsivegpt.domain.preference_state import content_hash
    output.mkdir(parents=True, exist_ok=False)
    gate = subprocess.run([sys.executable, 'scripts/check_route_acceptance.py', '--before', 'G6'], cwd=ROOT,
                          text=True, capture_output=True)
    (output / 'dependency-gate.json').write_text(gate.stdout)
    if gate.returncode:
        raise RuntimeError('G6 dependency gate failed; no run started')
    # Deliberately development/exposed synthetic units. These are not holdout
    # targets, real people, stochastic model repetitions or a power calculation.
    units = [
        ('dev-01', (15.3, 18.2, 41.7), (2.7, 1.0, 23.0)),
        ('dev-02', (18.4, 20.3, 56.2), (1.4, 2.4, 25.0)),
        ('dev-03', (20.2, 17.4, 66.1), (3.1, 0.8, 16.0)),
        ('dev-04', (12.3, 15.1, 33.4), (2.2, 1.8, 18.0)),
    ]
    fields = ('following_margin_s', 'comfort_jerk_mps3', 'progress_speed_mps')
    manifest = []; configs = []
    for unit, initial, target in units:
        user = 'controlled-' + unit
        target_path = output / 'evaluation-inputs' / (unit + '.json')
        target_path.parent.mkdir(exist_ok=True)
        save(target_path, {user: dict(zip(fields, target))})
        target_path.chmod(0o444)
        for arm in ARMS:
            slot = unit + '__' + arm
            execution = dict(max_frames=600, users=[user], programs=['constant', 'brake_recover'],
                initial=dict(zip(('ego_speed_mps', 'lead_speed_mps', 'gap_m', 'previous_accel_mps2'), (*initial, 0.))),
                update_rule='risk_conditioned' if arm == 'full' else 'transparent',
                reasoning_mode='structured' if arm == 'full' else 'direct',
                feedback_program='P1', run_limits=dict(max_attempts=800, max_tokens=2000000, stop_on_unresolved=True))
            path = output / 'configs' / (slot + '.json'); path.parent.mkdir(exist_ok=True)
            value = dict(version=VERSION, slot_id=slot, unit_id=unit, arm=arm, execution=execution,
                targets_path=str(target_path.resolve()), run_root=str((output / 'runs' / slot).resolve()))
            save(path, value); path.chmod(0o444); configs.append(path)
            manifest.append(dict(slot_id=slot, unit_id=unit, arm=arm, config_path=str(path.relative_to(ROOT)),
                config_sha256=content_hash(value), raw_path=str((output / 'runs' / slot).relative_to(ROOT)),
                independent_unit=unit, max_frames=600, max_feedback_opportunities=8,
                max_attempts=800, max_tokens=2000000, max_wall_seconds=900, status='PLANNED_ZERO_API'))
    with (output / 'run-manifest.csv').open('x', newline='') as handle:
        writer = csv.DictWriter(handle, fieldnames=list(manifest[0])); writer.writeheader(); writer.writerows(manifest)
    identity = dict(version=VERSION, scope='ZERO_API_ENGINEERING_ONLY', units=4, slots=len(configs),
        max_parent_concurrency=jobs, max_process_concurrency=jobs * 2,
        source_sha256={str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest()
            for pattern in ('src/**/*.py', 'scripts/run_g6_development.py') for p in sorted(ROOT.glob(pattern))},
        manifest_sha256=hashlib.sha256((output / 'run-manifest.csv').read_bytes()).hexdigest(),
        formal_holdout_generated=False, paid_inference_authorized=False)
    save(output / 'identity.json', identity); (output / 'identity.json').chmod(0o444)

    def launch(path):
        slot = path.stem; started = time.time(); log = output / (slot + '.log')
        command = [sys.executable, 'scripts/run_g6_development.py', '--run-one', str(path)]
        with log.open('x') as handle:
            try:
                process = subprocess.run(command, cwd=ROOT, stdout=handle, stderr=subprocess.STDOUT,
                                         timeout=900, env=dict(os.environ, PYTHONDONTWRITEBYTECODE='1'))
                status, exit_code = 'COMPLETED' if process.returncode == 0 else 'FAILED', process.returncode
            except subprocess.TimeoutExpired:
                status, exit_code = 'INTERRUPTED_WALL_LIMIT', None
        return dict(slot_id=slot, command=command, status=status, exit_code=exit_code,
                    wall_elapsed_s=time.time() - started, log_path=str(log.relative_to(ROOT)))

    results = []
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        futures = {pool.submit(launch, path): path for path in configs}
        for future in as_completed(futures):
            result = future.result(); results.append(result)
            save(output / 'run-status.json', dict(runs=results, planned=len(configs),
                                                 missing=len(configs)-len(results)))
            print(json.dumps(result), flush=True)
    return 0 if all(row['status'] == 'COMPLETED' for row in results) else 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output-dir', type=Path)
    parser.add_argument('--run-one', type=Path)
    parser.add_argument('--jobs', type=int, choices=(1, 2), default=2)
    args = parser.parse_args()
    socket.socket.connect = deny_network; socket.socket.connect_ex = deny_network
    socket.create_connection = deny_network
    if bool(args.output_dir) == bool(args.run_one):
        parser.error('Select exactly one fresh output directory or one prepared run config')
    return run_one(args.run_one.resolve()) if args.run_one else prepare_and_run(args.output_dir.resolve(), args.jobs)


if __name__ == '__main__':
    raise SystemExit(main())
