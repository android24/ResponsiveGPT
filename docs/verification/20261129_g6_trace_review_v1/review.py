"""Offline G6 trace audit and fixed-bias physical replay. Never dispatches a model."""
import argparse
from collections import Counter
from contextlib import closing
import gzip
import hashlib
import json
from pathlib import Path
import sqlite3
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT / 'src'))
from responsivegpt.application.control_proposal import control_context
from responsivegpt.application.effective_snapshot import EffectiveSnapshot, materialize
from responsivegpt.application.execution_service import ExecutionService
from responsivegpt.application.preference_reasoning import validate_output
from responsivegpt.domain.preference_state import PreferenceState, content_hash
from responsivegpt.evaluation.staged_preference import score_frozen_phase
from responsivegpt.simulation.longitudinal_env import LongitudinalEnv


def require(ok, why):
    if not ok:
        raise ValueError(why)


class Inputs:
    def __init__(self, root):
        self.root = root
        self.hashes = {}

    def checked(self, name, expected):
        path = self.root / name
        require(self.root in path.resolve().parents, 'outside archive')
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        require(digest == expected, f'input differs: {name}')
        self.hashes[str(name)] = digest
        return path

    def bundle(self, manifest, digest):
        manifest = Path(manifest)
        files = json.loads(self.checked(manifest, digest).read_bytes())['files']
        return lambda member: self.checked(manifest.parent / member, files[str(member)])


def db(path):
    require(not Path(str(path) + '-wal').exists(), 'immutable reader cannot ignore WAL')
    return closing(sqlite3.connect(path.resolve().as_uri() + '?mode=ro&immutable=1', uri=True))


def join_trace(slow, pref, rows, user):
    with db(pref) as store:
        versions = dict((v, json.loads(b)) for v, b in store.execute(
            'select version,body from versions where user_id=?', (user,)))
        consumed = dict(store.execute('select feedback_id,consumed_version from feedback where user_id=?', (user,)))
        receipts = dict(store.execute('select proposal_id,result from proposals where user_id=?', (user,)))
    events = []
    with db(slow) as store:
        tasks = store.execute('select task_id,body,response,result,status from tasks '
                              'where kind=? and user_id=? order by rowid', ('preference', user))
        for tid, body, response, result, status in tasks:
            body = json.loads(body)
            task = body['payload']
            event = dict(task=tid, status=status, source_time_s=body['snapshot']['source_time_s'],
                         eligibility=task['required_conclusions']['eligibility'],
                         permitted=task['permitted_proposal']['update_decision'], returned=None,
                         feedback_ids=task['required_conclusions']['feedback_ids'])
            if response:
                output = json.loads(response)
                proposal = validate_output(task, output)
                event.update(returned=proposal['update_decision'], dimension=proposal['dimension'],
                             delta=proposal['delta'], response_hash=content_hash(output))
            if result:
                receipt = json.loads(result)
                event['result'] = receipt
                if receipt.get('persistent_changed'):
                    require(response and json.loads(receipts[proposal['proposal_id']]) == receipt,
                            'commit differs across stores')
                    version = receipt['profile_version']
                    require(all(consumed[x] == version for x in receipt['feedback_ids']), 'vote not consumed')
                    require(set(receipt['feedback_ids']) == set(event['feedback_ids']), 'vote identity')
                    require(versions[version][proposal['dimension']] - versions[version-1][proposal['dimension']]
                            == proposal['delta'], 'profile delta')
                    ticks = [(r['source_frame'], r['execution']) for r in rows if r['execution']['is_decision_tick']
                             and r['execution']['effective_snapshot']['profile_version'] == version]
                    event['first_fast_use'] = None
                    if ticks:
                        i, x = ticks[0]
                        snap = EffectiveSnapshot.from_dict(x['effective_snapshot'])
                        raw = x['raw_candidate_proposal']
                        require(i / 5 >= event['source_time_s'] and snap.values == versions[version]
                                and raw['snapshot_hash'] == snap.effective_hash, 'fast snapshot mismatch')
                        event['first_fast_use'] = dict(frame=i, snapshot=snap.effective_hash, raw_bias=raw['longitudinal_bias_mps2'],
                            final_accel=x['outcome']['actual_accel_mps2'], native_status=x['raw_response_status'])
            events.append(event)
    require(sorted(versions) == list(range(1 + sum(bool(e.get('result', {}).get('persistent_changed'))
                                                    for e in events))), 'unexplained version')
    return versions, events, len(consumed)


def integrate(rows, cfg, initial, neutral=None):
    env = LongitudinalEnv(user_id=cfg['users'][0], episode_id='episode:2', program=cfg['programs'][2],
                          initial=initial, source_offset=600)
    service = ExecutionService()
    trace = []
    for r in rows:
        i, src = r['source_frame'], r['execution']
        snap = EffectiveSnapshot.from_dict(src['effective_snapshot'])
        require(snap.intent_version == 0 and snap.context_group_id == env.context_group_id
                and snap.source_time_s == i / 5, 'unsupported freeze context')
        if neutral is not None:
            snap = materialize(neutral, [], intent_version=0, source_time_s=i/5, context_group_id=env.context_group_id)
        did = src['decision_result']['decision_id']
        # Feed realized bias as an exogenous numeric input, not a counterfactual LLM response.
        p = dict(control_context(snap, did), longitudinal_bias_mps2=src['bias_mps2'])
        checked = service.check(env.observation(), snap, episode_id=r['episode_id'], decision_id=did, raw_proposal=p)
        actual = service.execute(env, checked)
        if neutral is None:
            require(actual['controller'] == src['controller'] and actual['outcome'] == src['outcome'],
                    f'factual replay diverges at {i}')
        trace.append(dict(source_frame=i, episode_id=r['episode_id'], execution=actual))
        if env.state.terminal:
            break
    return trace


def run(root):
    src = Inputs(root)
    docs = Path('docs/verification')
    cohort = json.loads(src.checked(docs/'20261125_g6_decision_v1/analysis.json',
        'eaae8178f451c1d2a8117b7b7be7f23756f734e321cfac4d2b2c8428baf617cf').read_bytes())
    bundles = {a['version']: src.bundle(a['manifest']['path'], a['manifest']['sha256']) for a in cohort['source_archives']}
    units = []
    for row in cohort['outcomes']:
        if row['arm'] != 'full':
            continue
        slot = Path(row['raw_run'])
        def file(name):
            return bundles[row['source_batch']](Path('raw/runs')/slot.name/name)
        cfg = json.loads(file('config.json').read_bytes())
        user = cfg['users'][0]
        with gzip.open(file('trajectory.jsonl.gz'), 'rt') as stream:
            trace = list(map(json.loads, stream))
        require([r['source_frame'] for r in trace] == list(range(row['frames'])), 'incomplete trace export')
        versions, tasks, n = join_trace(file('slow.sqlite'), file('preferences.sqlite'), trace, user)
        unit = dict(slot=slot.name, status=row['batch_status'], frames=len(trace), profiles=versions,
                    tasks=tasks, feedback_count=n, frozen_replay=None)
        units.append(unit)
        if row['batch_status'] != 'COMPLETED':
            continue
        require(len(trace) == 900, 'unexpected completed horizon')
        initial = json.loads(file('study.json').read_bytes())['evaluation_initial']
        a = integrate(trace[600:], cfg, initial)
        b = integrate(trace[600:], cfg, initial, PreferenceState.create(user, versions[0]))
        targets = json.loads(file('evaluation/targets.json').read_bytes())['targets']
        scores = [score_frozen_phase(user, t, targets=targets, initial_gap_m=initial['gap_m']) for t in (a,b)]
        original = json.loads(file('g6-development-result.json').read_bytes())['frozen_evaluation']
        require(scores[0] == original and len(a) == 300, 'factual frozen evaluation mismatch')
        changed = [x['source_frame'] for x,y in zip(a,b) if
                   x['execution']['outcome']['actual_accel_mps2'] != y['execution']['outcome']['actual_accel_mps2']]
        unit['frozen_replay'] = dict(frames=[len(a),len(b)], changed_acceleration_frames=len(changed),
            first_difference=next(iter(changed), None), factual=scores[0], neutral=scores[1],
            loss_difference=(scores[0]['value'] - scores[1]['value']) if all(s['status']=='observed' for s in scores) else None)
    require(len(units) == len({u['slot'] for u in units}) == 7, 'Full cohort not complete')
    def read_member(folder, digest, name):
        return json.loads(src.bundle(docs/folder/'manifest.json', digest)(name).read_bytes())
    historical = read_member('20261126_g6_feedback_window_r3_v1',
        'fcb599d05a5ad684c3aacdb5b5af2b5746d73edfb2edb42764342d2409bcf89f','historical.json')
    mechanism = read_member('20261126_g6_window_writer_shadow_v1',
        '1c4e68bd7912f236ff4a42bca767178c014642adda694c768c54a4df09499bd7','mechanism.json')
    live = read_member('20261128_g6_r4_cloud_live_v2',
        'f81f32779ebf770b40e893c5593f3dae330d29622ba51cdb8ff91fe94c6fe410','candidate-review.json')
    held = {(w['slot'],w['source_frame']):w for w in historical['windows'] if w['v1_reason']=='held_uninformative'}
    for name in ('after_commit','other_disagreements'):
        for w in mechanism[name]['windows']:
            old = held[(mechanism[name]['slot'],w['start'])]
            require(old['direction']==w['direction'] and old['dimension']==w['dimension']
                    and (old['qualification']=='informative')==(w['candidate']['status']=='pending'), 'disagreement not linked')
    return dict(units=units, source_sha256=src.hashes, method='v1 observed tasks + fixed-realized-bias replay; not R4 efficacy',
                old_held_window_categories=dict(Counter(w['qualification'] for w in held.values())),
                sparse_fixture_receipt=mechanism['after_commit']['retry'], conflict_version=mechanism['opposite']['version'],
                r4_real_paired_units=live['observed_pair_count'], formal=False)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('archive',type=Path)
    parser.add_argument('output',type=Path)
    args = parser.parse_args()
    report = run(args.archive.resolve())
    with args.output.open('x') as stream:
        json.dump(report,stream,ensure_ascii=False,sort_keys=True,indent=2,allow_nan=False)
        stream.write('\n')
