"""Offline wire-prompt lineage audit; generate no new model outputs."""
import argparse
from collections import Counter, defaultdict
from contextlib import closing, contextmanager
import gzip
import hashlib
import json
from pathlib import Path
import shutil
import socket
import sqlite3
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch
import zlib

HERE = Path(__file__).resolve().parent
PREV = HERE.parent/'20261129_g6_trace_review_v1'
sha = lambda b: hashlib.sha256(b).hexdigest()
if sha((PREV/'manifest.json').read_bytes())!='79bb0af39d0398526b94b95ef21335079ff51b8824220cd26df527f98a653335' or (
    sha((PREV/'review.py').read_bytes()) != json.loads((PREV/'manifest.json').read_bytes())['files']['review.py']):
    raise ValueError('archive helper changed')
sys.path.insert(0,str(PREV))
from review import Inputs, require, db, EffectiveSnapshot, content_hash
from responsivegpt.application.control_proposal import control_context, validate_control_proposal
from responsivegpt.application.g6_cloud_runtime import DevelopmentChatModel
from responsivegpt.application.longitudinal_risk import controller
from responsivegpt.application.planning_policy import hint_metadata_is_fresh
from responsivegpt.application.planning_schema import validate_planning_output
from responsivegpt.application.planning_service import PlanningService
from responsivegpt.application.service import ResponsiveGPTService
from responsivegpt.application.slow_tasks import stable_snapshot
from responsivegpt.domain.models import SceneState
from responsivegpt.infrastructure.llm_jiekou import JiekouChatModel
from responsivegpt.simulation.longitudinal_env import LongitudinalEnv


class Captured(BaseException):
    """Stop after all cloud prompt formatting but before any cache/SDK operation."""


def capture(_, system, user):
    raise Captured([dict(role='system',content=system),dict(role='user',content=user)])


class Formatter:
    def __init__(self,role):
        self.adapter=object.__new__(DevelopmentChatModel)  # Deliberately no SDK client.
        self.adapter.arm='full'
        self.adapter._usage_context=role

    def complete_json(self,system,user):
        return self.adapter.complete_json(system,user)


def render(service, payload, *, without_hint=False):
    snap=EffectiveSnapshot.from_dict(payload['snapshot'])
    try:
        if isinstance(service,PlanningService):
            service.plan(**payload['payload'],effective_snapshot=snap,cache_context=payload['cache_context'])
        else:
            service.step(SceneState(**payload['scene']),'typed_preference','',allow_profile_update=False,
                effective_snapshot=snap,cache_context=payload['context'], evidence_pack=payload['rag']['evidence_pack'],
                planning_hint='' if without_hint else payload['planning_hint'],
                planning_metadata=None if without_hint else payload['planning_metadata'],
                numerical_risk=payload['numerical_risk'],feedback_memory=payload['private_memory'],
                control_context=control_context(snap,payload['decision_id']))
    except Captured as out:
        return out.args[0]
    raise ValueError('prompt did not reach transport boundary')


@contextmanager
def ledger(file):
    path=file('requests.sqlite')
    wal=Path(str(path)+'-wal')
    # Only disposable copies can cause SQLite to build an index or recover a WAL.
    with TemporaryDirectory() as temp:
        if wal.exists() and file('requests.sqlite-wal').stat().st_size:
            local=Path(temp)/'requests.sqlite'
            shutil.copyfile(path,local)
            shutil.copyfile(wal,Path(str(local)+'-wal'))
            uri=local.as_uri()+'?mode=ro'
        else:
            uri=path.as_uri()+'?mode=ro&immutable=1'
        with closing(sqlite3.connect(uri,uri=True)) as conn:
            conn.row_factory=sqlite3.Row
            yield conn


def parsed(row):
    require(row['state']=='parsed' and sha(row['response'].encode())==row['response_sha256'],'response integrity')
    envelope=json.loads(row['response'])
    require(not envelope.get('protocol_error') and envelope['reported_model']==row['model'],'reported model')
    txt=envelope['provider_response']['choices'][0]['message']['content']
    return json.loads(txt),sha(txt.encode())


def check_origin(origin,p,frame):
    snap=origin['body']['snapshot']
    require(origin['result']['status']=='planning_ready' and
            origin['body']['payload']['current_frame']==p['planning_metadata']['last_update_frame'] and
            p['planning_advisory_origin_hash']==origin['result']['origin_snapshot_hash']==snap['effective_hash'] and
            stable_snapshot(snap)==stable_snapshot(p['snapshot']) and
            snap['source_time_s']<=frame/5<origin['body']['expires_at_time_s'] and
            hint_metadata_is_fresh(p['planning_metadata'],frame) and
            origin['result']['planning']==json.loads(p['planning_hint']), 'foreign, stale or changed advisory')


def gate_reasons(prior,p):
    if prior is None:
        return ['no_prior']
    reasons=[]
    if p['clock']['source_time_s']>=prior['expires_at_time_s']:
        reasons.append('expired')
    if stable_snapshot(p['snapshot'])!=stable_snapshot(prior['snapshot']):
        reasons.append('snapshot_changed')
    if any(p['context'].get(k)!=prior['context'].get(k) for k in ('protocol','caller_protocol','knowledge_hash')):
        reasons.append('context_identity_changed')
    return reasons


def physics(x):
    model=controller(x['observation'],x['effective_snapshot']['values'],bias=x['bias_mps2'])
    require(model==x['controller'] and model['final_accel_mps2']==x['decision_result']['final_accel_mps2'],
            'controller does not reproduce archived control')
    return [controller(x['observation'],x['effective_snapshot']['values'],bias=v)['final_accel_mps2'] for v in (-1.,1.)]


def detailed(row,file,requests,planner,reactive):
    by_role={role:{content_hash(json.loads(r['request'])['messages']):r for r in requests if r['context']==role}
             for role in ('reactive','planning')}
    require(sum(map(len,by_role.values()))==len(requests),'ambiguous repeated wire messages')
    seen=set()
    plans={}
    with db(file('slow.sqlite')) as conn:
        for tid,state,b,resp,res in conn.execute("select task_id,status,body,response,result from tasks where kind='risk_planning' order by rowid"):
            body=json.loads(b)
            snap=body['snapshot']
            messages=render(planner,body)
            req=by_role['planning'][content_hash(messages)]
            require(json.loads(req['request'])['messages']==messages and req['attempt_id'] not in seen,'planning request identity')
            seen.add(req['attempt_id'])
            frame=body['payload']['current_frame']
            require(frame not in plans and snap['source_time_s']==frame/5,'planning source clock')
            result=json.loads(res) if res else None
            plan=dict(task=tid,frame=frame,state=state,request_state=req['state'],attempt=req['attempt_id'],
                      origin=snap['effective_hash'],usage=json.loads(req['usage']) if req['usage'] else None,
                      reserved=req['reservation'] if req['state']=='unknown' else 0,
                      collection=result['status'] if result else None,seen_in_fast=[],body=body,result=result)
            if req['state']=='parsed':
                native,_=parsed(req)
                normalized=validate_planning_output(native)
                require(resp is not None and normalized==validate_planning_output(json.loads(resp)),'normalized plan differs')
                if result and result['status']=='planning_ready':
                    require(normalized==result['planning'],'different collected plan')
            else:
                require(req['state']=='unknown' and state=='unresolved' and not resp,'unaccounted slow failure')
            plans[frame]=plan
    with gzip.open(file('trajectory.jsonl.gz'),'rt') as io:
        trajectory=list(map(json.loads,io))
    require([r['source_frame'] for r in trajectory]==list(range(row['frames'])),'trajectory coverage')
    cfg=json.loads(file('config.json').read_bytes())
    study=json.loads(file('study.json').read_bytes())
    env=None
    for r in trajectory:
        ep=r['episode_id']
        if env is None or env.episode_id!=ep:
            index=int(ep.split(':')[-1])
            env=LongitudinalEnv(user_id=cfg['users'][0],episode_id=ep,program=cfg['programs'][index],
                initial=study['evaluation_initial'] if index==2 else cfg['initial'], source_offset=r['source_frame'])
        x=r['execution']
        require(env.step(x['decision_result']['final_accel_mps2'])==x['outcome'], 'physical replay differs')
    ticks={r['source_frame']:r['execution'] for r in trajectory if r['execution']['is_decision_tick']}
    decisions=[]
    with db(file('execution.sqlite')) as conn:
        for i,blob in conn.execute("select frame_id,body from phases where phase='before_reactive' order by frame_id"):
            checkpoint=json.loads(zlib.decompress(blob))
            p=checkpoint['payload']
            snap=EffectiveSnapshot.from_dict(p['snapshot'])
            x=ticks[i]
            require(snap.source_time_s==i/5 and x['effective_snapshot']==p['snapshot'],'fast snapshot')
            messages=render(reactive,p)
            req=by_role['reactive'][content_hash(messages)]
            kwargs=json.loads(req['request'])
            require(kwargs['messages']==messages and req['attempt_id'] not in seen,'fast request identity')
            seen.add(req['attempt_id'])
            raw,text_hash=parsed(req)
            proposal=validate_control_proposal({**control_context(snap,p['decision_id']),**raw},control_context(snap,p['decision_id']))
            require(set(raw)=={'longitudinal_bias_mps2'} and proposal==x['raw_candidate_proposal'] and
                    x['decision_result']['raw_response_sha256']==text_hash and
                    x['bias_mps2']==proposal['longitudinal_bias_mps2'] and x['outcome']['observation']==x['observation'],
                    'wrong fast action lineage')
            key='[Planning Thread Insight]'
            text=messages[-1]['content']
            admitted=p['planning_hint_status']=='admitted'
            prior=checkpoint['session_runtime']['plans'].get(snap.user_id)
            reasons=gate_reasons(prior,p)
            expected_status='missing' if prior is None else 'stale_suppressed' if reasons else 'admitted'
            require(p['planning_hint_status']==expected_status,'persisted gate decision differs')
            require(bool(p['planning_hint'])==admitted and text.count(key)==int(admitted),'wire hint mismatch')
            endpoints=physics(x)
            tick=dict(frame=i,phase='adaptation' if i<600 else 'frozen',decision_id=p['decision_id'],
                      snapshot=snap.effective_hash,status=p['planning_hint_status'],reactive_attempt=req['attempt_id'],
                      wire_sha256=content_hash(kwargs),identity=req['identity'],bias=x['bias_mps2'],
                      final_accel=x['decision_result']['final_accel_mps2'],actual_accel=x['outcome']['actual_accel_mps2'],
                      endpoint_accels=endpoints,source_plan=None,gate_reasons=reasons)
            if admitted:
                origin=plans[p['planning_metadata']['last_update_frame']]
                check_origin(origin,p,i)
                require(prior['source_frame']==origin['frame'] and prior['snapshot']==origin['body']['snapshot']
                        and prior['planning']==origin['result']['planning'],'runtime plan differs')
                require(p['planning_hint'] in text,'plan body absent on wire')
                origin['seen_in_fast'].append(i)
                off=render(reactive,p,without_hint=True)
                require(off[0]==messages[0] and key not in off[-1]['content'] and off!=messages,'mask not effective')
                tick.update(source_plan=origin['task'],age_frames=i-origin['frame'],
                            masked_request_hash=content_hash(dict(kwargs,messages=off)))
            decisions.append(tick)
    require(seen=={r['attempt_id'] for r in requests} and len(ticks)==len(decisions),'unlinked requests or decisions')
    return dict(slot=row['slot_id'],unit=row['unit_id'],status=row['batch_status'],frames=len(trajectory),
                plans=[{k:v for k,v in x.items() if k not in ('body','result')} for x in plans.values()],
                decisions=decisions)


def run(archive):
    src=Inputs(archive)
    cohort=json.loads(src.checked('docs/verification/20261125_g6_decision_v1/analysis.json',
         'eaae8178f451c1d2a8117b7b7be7f23756f734e321cfac4d2b2c8428baf617cf').read_bytes())
    bundles={a['version']:src.bundle(a['manifest']['path'],a['manifest']['sha256']) for a in cohort['source_archives']}
    planner=PlanningService(Formatter('planning'),cache_enabled=False)
    reactive=ResponsiveGPTService(None,Formatter('reactive'),None,None,None)
    units=[]
    search=defaultdict(list)
    slots=[]
    for row in cohort['outcomes']:
        bundle=bundles[row['source_batch']]
        def file(name):
            return bundle(Path('raw/runs')/row['slot_id']/name)
        with ledger(file) as conn:
            states=Counter()
            # Hash requests as scoped transport objects, including model and generation settings.
            for r in conn.execute("select attempt_id,identity,request,state from attempts where context='reactive'"):
                states[r['state']]+=1
                search[(row['unit_id'],r['identity'],content_hash(json.loads(r['request'])))].append(
                    dict(slot=row['slot_id'],attempt=r['attempt_id'],state=r['state']))
            slots.append(dict(slot=row['slot_id'],unit=row['unit_id'],arm=row['arm'],status=row['batch_status'],reactive_states=states))
            if row['arm']=='full':
                requests=list(conn.execute("select * from attempts where context in ('reactive','planning')"))
                units.append(detailed(row,file,requests,planner,reactive))
    require(len({u['unit'] for u in units})==len(units)==7 and len({s['slot'] for s in slots})==35,'incomplete cohort')
    for u in units:
        for t in u['decisions']:
            self_hits=search[(u['unit'],t['identity'],t['wire_sha256'])]
            require(any(h['slot']==u['slot'] and h['attempt']==t['reactive_attempt'] and h['state']=='parsed'
                        for h in self_hits),'actual request missing from the comparison index')
            if t['source_plan'] is not None:
                t['observed_off_requests']=search.get((u['unit'],t['identity'],t['masked_request_hash']),[])
    return dict(scope='historical Full G6 frozen dev cohort; support audit, not a causal experiment',
                slots_scanned=slots,units=units,inputs=src.hashes,new_cloud_calls=0)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('archive',type=Path)
    p.add_argument('output',type=Path)
    args=p.parse_args()
    with patch.object(socket,'socket',side_effect=AssertionError('offline only')) as guard, patch.object(JiekouChatModel,'complete_json',capture):
        report=run(args.archive.resolve())
        guard.assert_not_called()
    with args.output.open('x') as output:
        json.dump(report,output,indent=2,sort_keys=True,allow_nan=False)
        output.write('\n')
