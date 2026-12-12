"""Matched reviewer substitution on sealed G6 histories; no model transport."""
import argparse
import gzip
import hashlib
import json
from pathlib import Path
import socket
import sqlite3
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch
import zlib

HERE = Path(__file__).resolve().parent
PREV = HERE.parent / '20261129_g6_trace_review_v1'
if hashlib.sha256((PREV/'manifest.json').read_bytes()).hexdigest() != '79bb0af39d0398526b94b95ef21335079ff51b8824220cd26df527f98a653335':
    raise ValueError('previous diagnostic identity')
if hashlib.sha256((PREV/'review.py').read_bytes()).hexdigest() != json.loads((PREV/'manifest.json').read_bytes())['files']['review.py']:
    raise ValueError('previous physical replay changed')
sys.path.insert(0, str(PREV))
from review import Inputs, EffectiveSnapshot, content_hash, db, integrate, require, score_frozen_phase
from responsivegpt.application.feedback_memory import FeedbackMemory
from responsivegpt.application.preference_committer import PreferenceCommitter
from responsivegpt.application.preference_reasoning import build_task, commit_output, validate_output
from responsivegpt.infrastructure.state_store import StateStore


def direct(task):
    return dict(schema_version=task['schema_version'], task_id=task['task_id'], input_sha256=content_hash(task),
                conclusions=task['required_conclusions'], proposal=dict(task['permitted_proposal']))


def controls(file, user):
    # WAL-aware: immutable mode is valid only after verifying the archived WAL is empty.
    path = file('requests.sqlite')
    if Path(str(path)+'-wal').exists():
        require(file('requests.sqlite-wal').stat().st_size == 0, 'live WAL; cannot use immutable DB')
    by_task = {}
    conn = sqlite3.connect(path.as_uri()+'?mode=ro&immutable=1', uri=True)
    try:
        for attempt, state, req, resp, usage, latency, lat_status in conn.execute(
            "select attempt_id,state,request,response,usage,latency_ms,latency_status from attempts where context='preference'"):
            require(state=='parsed' and lat_status=='observed', 'unresolved preference request')
            user_msg, = (m['content'] for m in json.loads(req)['messages'] if m['role']=='user')
            message = json.loads(user_msg)
            task = message['task']
            tid = task['task_id']
            require(tid not in by_task and task['snapshot']['user_id']==user and
                    content_hash(task)==message['input_sha256'], 'request owner or duplicate')
            response = json.loads(resp)['provider_response']['choices'][0]['message']['content']
            by_task[tid] = dict(input_hash=content_hash(task), output_hash=content_hash(json.loads(response)),
                                attempt_id=attempt, usage=json.loads(usage), observed_ms=latency)
    finally:
        conn.close()
    with db(file('execution.sqlite')) as ex:
        clocks = []
        for i, blob in ex.execute("select frame_id,body from phases where phase='before_retrieval' order by frame_id"):
            p = json.loads(zlib.decompress(blob))['payload']
            if p['slow_status'].get('status') in ('held','committed','no_change','stale_proposal'):
                clocks.append((i / 5, p['slow_status']))
    with db(file('slow.sqlite')) as slow:
        tasks = {}
        for tid, body, response, receipt, status in slow.execute(
            "select task_id,body,response,result,status from tasks where user_id=? and kind='preference'", (user,)):
            box, out, result = map(json.loads,(body,response,receipt))
            t = box['payload']
            require(status=='collected' and by_task[tid]['input_hash']==content_hash(t)
                    and by_task[tid]['output_hash']==content_hash(out), 'request/response mismatch')
            when, = [clock for clock, res in clocks if box['snapshot']['source_time_s'] <= clock < box['expires_at_time_s']
                     and res==result]
            key = t['permitted_proposal']['proposal_id']
            require(key not in tasks, 'duplicate proposal')
            tasks[key] = (t, out, result, when, by_task[tid])
    require({t[0]['task_id'] for t in tasks.values()} == set(by_task), 'unaccounted attempts')
    return tasks


def replay(path, meta, decisions, events, audits, tasks, user, mode):
    writer = PreferenceCommitter(StateStore(path,run_id=meta['run_id'],create=True),
                                 rule=meta['update_rule'],protocol=meta['learning_protocol'])
    require(writer.rule=='risk_conditioned' and writer.protocol=='online_predict_then_feedback', 'wrong gate')
    history = []
    for action, entry in audits:
        if action=='initialized':
            writer.initialize(user,values=entry['state']['values'])
        elif action=='decision_recorded':
            d = decisions[entry['decision_id']]
            snap = EffectiveSnapshot.from_dict(d['snapshot'])
            require(snap.effective_hash==entry['effective_hash'], 'decision identity')
            writer.record_decision(snap,decision_id=d['decision_id'],window_end_time_s=d['window_end_time_s'],
                local_contrast_mps2=d['local_contrast_mps2'],decision_output=d['decision_output'],
                longitudinal_observation=d.get('longitudinal_observation'),controller_bias=d['controller_bias'])
        elif action=='score_recorded':
            writer.record_score(user,entry['decision_id'],scored_at_time_s=entry['scored_at_time_s'])
        elif action.startswith('feedback_'):
            ev = events[entry['feedback_id']]
            got = writer.ingest(user,ev,now_s=ev['arrived_at_time_s'])
            require(action=='feedback_'+got['status'] and got['reason']==entry['reason'], 'feedback eligibility changed')
        elif action in ('proposal_held','proposal_committed'):
            original, response, expected, clock, cost = tasks[entry['proposal']['proposal_id']]
            context = original['snapshot']
            snap = writer.snapshot(user,now_s=context['source_time_s'],context_group_id=context['context_group_id'])
            task = build_task(writer,snap,task_id=original['task_id'],
                              feedback_ids=original['required_conclusions']['feedback_ids'])
            require(content_hash(task)==cost['input_hash'], 'rebuilt model input differs')
            output = response if mode=='archived' else direct(task)
            inject = mode=='veto' and task['required_conclusions']['eligibility']=='permitted'
            if inject:
                before = writer.store.load(user).to_dict()
                bad = dict(output, input_sha256='0'*64)
                try:
                    commit_output(writer,task,bad,now_s=clock)
                except ValueError as exc:
                    require('wrong input identity' in str(exc), 'unexpected rejection')
                else:
                    raise ValueError('foreign response accepted')
                require(writer.store.load(user).to_dict()==before, 'foreign response changed state')
                output['proposal'].update(update_decision='hold',delta=0.,expires_at_time_s=None)
            proposal = validate_output(task,output)
            result = commit_output(writer,task,output,now_s=clock)
            if mode=='archived':
                require(result==expected and proposal==entry['proposal'], 'factual commit not reproduced')
            feedback_state = [writer.store.feedback(user,f) for f in proposal['feedback_ids']]
            history.append(dict(task_id=task['task_id'], eligible=task['required_conclusions']['eligibility'],
                source_time_s=clock, input_hash=cost['input_hash'], raw_hash=content_hash(output),
                decision_hash=content_hash({k:v for k,v in proposal.items() if k!='summary'}),
                decision=proposal['update_decision'], receipt=result, profile=writer.store.load(user).to_dict(),
                votes=[(r['feedback_id'],r['status'],r['consumed_version']) for r in feedback_state],
                attempt=(cost if mode=='archived' else None)))
            if inject:
                require(result['status']=='held' and all(r['status']=='pending' and r['consumed_version'] is None
                        for r in feedback_state), 'veto did not withhold')
                history[-1]['invalid_input_rejected_without_update']=True
                break
            if result!=expected:
                break  # No valid subsequent historical model response on a divergent prefix.
        else:
            raise ValueError('unhandled audit event: '+action)
    return writer, history


def unit(row, file):
    cfg = json.loads(file('config.json').read_bytes())
    user, = cfg['users']
    tasks = controls(file,user)
    with db(file('preferences.sqlite')) as orig:
        meta = dict(orig.execute('select key,value from meta'))
        def bodies(table, key):
            return {k:json.loads(b) for k,b in orig.execute(f'select {key},body from {table} where user_id=?',(user,))}
        decisions, events = bodies('decisions','decision_id'), bodies('feedback','feedback_id')
        audits = [(a,json.loads(b)) for a,b in orig.execute('select action,body from audits where user_id=? order by sequence',(user,))]
        archived_votes = list(orig.execute('select feedback_id,status,reason,consumed_version,validated_version from feedback '
                                           'where user_id=? order by feedback_id',(user,)))
    result = dict(unit=row['unit_id'],slot=row['slot_id'],status=row['batch_status'],observed_frames=row['frames'],
                  feedback=len(events), paired=[], veto_control=None, frozen=None)
    with TemporaryDirectory() as tmp:
        def branch(mode):
            return replay(Path(tmp)/(mode+'.sqlite'),meta,decisions,events,audits,tasks,user,mode)
        aw, ah = branch('archived')
        bw, bh = branch('direct')
        require(len(ah)==len(tasks), 'missing factual receipt')
        for a,b in zip(ah,bh):
            require(a['task_id']==b['task_id'] and a['input_hash']==b['input_hash'], 'unmatched pair')
            same = all(a[k]==b[k] for k in ('decision_hash','receipt','profile','votes'))
            result['paired'].append(dict(model=a,direct=b,decision_and_state_equal=same,
                                         canonical_reply_equal=a['raw_hash']==b['raw_hash']))
            if not same:
                result['stop']='first divergent prefix; downstream unknown'
                return result
        require(len(bh)==len(ah), 'dropped comparator task')
        for w in (aw,bw):
            with w.store.connection() as con:
                votes = list(map(tuple,con.execute('select feedback_id,status,reason,consumed_version,validated_version '
                                                   'from feedback where user_id=? order by feedback_id',(user,))))
            require(votes==archived_votes, 'end-of-prefix votes differ')
        eligible = next((t for t in ah if t['eligible']=='permitted'),None)
        if eligible:
            vw, vh = branch('veto')
            v = vh[-1]
            require(v['task_id']==eligible['task_id'] and v['input_hash']==eligible['input_hash']
                    and v['profile']['version']!=eligible['profile']['version'], 'veto insensitive')
            result['veto_control'] = v
        if row['batch_status']!='COMPLETED':
            return result
        capsule = json.loads(file('freeze-capsule.json').read_bytes())
        with gzip.open(file('trajectory.jsonl.gz'),'rt') as stream:
            trajectory = list(map(json.loads,stream))
        require([r['source_frame'] for r in trajectory]==list(range(900)), 'incomplete trajectory')
        context = trajectory[599]['execution']['effective_snapshot']['context_group_id']
        initial = json.loads(file('study.json').read_bytes())['evaluation_initial']
        branches = []
        for w in (aw,bw):
            profile=w.store.load(user)
            require(profile.to_dict()==capsule['state'], 'wrong frozen profile')
            snap=w.snapshot(user,now_s=120.,context_group_id=context)
            require(FeedbackMemory(w.store).query(snap)==capsule['production_private_memory'],'wrong frozen private memory')
            branches.append(integrate(trajectory[600:],cfg,initial,neutral=profile))
        targets=json.loads(file('evaluation/targets.json').read_bytes())['targets']
        scores=[score_frozen_phase(user,t,targets=targets,initial_gap_m=initial['gap_m']) for t in branches]
        expected=json.loads(file('g6-development-result.json').read_bytes())['frozen_evaluation']
        require(all(len(t)==300 for t in branches) and all(s==expected for s in scores),'frozen scoring changed')
        for old,a,b in zip(trajectory[600:],*branches):
            require(all(old['execution'][k]==a['execution'][k]==b['execution'][k] for k in ('controller','outcome')),
                    'frozen dynamics changed')
        result['frozen']=dict(frames_per_branch=300,model=scores[0]['value'],direct=scores[1]['value'],
                              safety=scores[0]['safety'],different_actions=0,private_memory_equal=True)
    return result


def run(archive):
    src=Inputs(archive)
    cohort=json.loads(src.checked('docs/verification/20261125_g6_decision_v1/analysis.json',
        'eaae8178f451c1d2a8117b7b7be7f23756f734e321cfac4d2b2c8428baf617cf').read_bytes())
    bundles={a['version']:src.bundle(a['manifest']['path'],a['manifest']['sha256']) for a in cohort['source_archives']}
    units=[unit(r,lambda name:bundles[r['source_batch']](Path('raw/runs')/r['slot_id']/name))
           for r in cohort['outcomes'] if r['arm']=='full']
    require(len({u['unit'] for u in units})==len(units)==7,'missing units')
    return dict(scope='G6 v1 historical reviewer substitution, conditioned on recorded tasks, clocks and fast biases',
                units=units, source_sha256=src.hashes, fresh_model_calls=0, formal=False)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('archive',type=Path)
    parser.add_argument('output',type=Path)
    args=parser.parse_args()
    with patch.object(socket,'socket',side_effect=AssertionError('network disabled')) as guard:
        result=run(args.archive.resolve())
        guard.assert_not_called()
    with args.output.open('x') as stream:
        json.dump(result,stream,indent=2,sort_keys=True,ensure_ascii=False,allow_nan=False)
        stream.write('\n')
