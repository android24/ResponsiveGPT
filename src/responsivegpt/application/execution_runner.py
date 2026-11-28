"""ResponsiveGPT source-frame execution, independent scoring and safe recovery.

The source-time simulator pauses for explicit IO barriers; this is not a real-time
controller. Immutable frame phases survive before the first checkpoint. No
network call, user update or external cost is rolled back with environment state.
"""
from collections import Counter
from pathlib import Path
from dataclasses import asdict
import gzip,hashlib,json,os,time
from ..domain.models import SceneState
from ..domain.preference_state import canonical,content_hash
from ..domain.logic import coerce_json
from ..infrastructure.execution_store import ExecutionStore
from ..infrastructure.evaluation_store import EvaluationStore
from ..infrastructure.atomic_io import atomic_json
from ..infrastructure.request_ledger import RequestUnresolved,ReservationExceeded
from ..infrastructure.llm_jiekou import LLMBudgetExceeded
from ..simulation.longitudinal_env import LongitudinalEnv
from ..simulation.feedback_evaluator import ControlledEvaluator
from .effective_snapshot import EffectiveSnapshot
from .execution_components import build_execution_session
from .execution_worker import SlowProcess
from .execution_service import ExecutionService
from .control_proposal import control_context,control_decision
from .run_identity import RunDirectory

class InvalidExecution(ValueError):pass


def source_identity():
    root=Path(__file__).resolve().parents[3]
    return {str(p.relative_to(root)):hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted((root/'src/responsivegpt').rglob('*.py'))}


def scene_from_observation(o):
    return SceneState('custom',o['ego_speed_mps'],o['gap_m'],False,9999.,'none',False,
        lead_speed_mps=o['lead_speed_mps'],frame_index=o['source_frame'],source_time_s=o['source_time_s'],frame_rate_hz=5)


class ExecutionRunner:
    def __init__(self,root,config,targets,*,resume=False,fault=None,worker_fault=None):
        from .execution_config import execution_config
        self.root=Path(root);self.config=execution_config(**config);self.fault=fault or (lambda phase:None)
        self.owned=RunDirectory(root,mode='resume' if resume else 'create',identity={'config':self.config,'source':source_identity(),'knowledge':'default_public_kb_v1','metric':'controlled_feedback_and_behavior_v1'})
        self.worker=None;self.ledger=None
        try:
            create=not resume
            # Target identity is separate from all model/cache identities.
            self.evaluator=ControlledEvaluator(targets,program=self.config['feedback_program'])
            evaluation_identity=content_hash({'targets':targets,'program':self.config['feedback_program']})
            self.evaluations=EvaluationStore(self.root/'evaluation'/'scores.sqlite',run_id=self.owned.run_id,target_identity=evaluation_identity,create=create)
            if create:
                atomic_json(self.root/'config.json',self.config)
                atomic_json(self.root/'evaluation'/'targets.json',{'source':'independent_controlled_simulation','targets':targets,'program':self.config['feedback_program'],'identity':evaluation_identity})
                (self.root/'evaluation'/'targets.json').chmod(0o444)
            self.session,self.ledger,self.cache=build_execution_session(self.root,self.owned,self.config,create=create,fault=self.fault)
            self.store=ExecutionStore(self.root/'execution.sqlite',run_id=self.owned.run_id,identity_hash=self.owned.identity_hash,create=create)
            self.executor=ExecutionService()
            checkpoint=self.store.checkpoint()
            self.frame=checkpoint['next_frame'] if checkpoint else 0
            self.episode=checkpoint['episode_index'] if checkpoint else 0
            self.offset=checkpoint['source_offset'] if checkpoint else 0
            self.held=checkpoint.get('held_bias') if checkpoint else None
            self.env=self._environment(checkpoint.get('environment') if checkpoint else None)
            state=self.store.session_runtime(self.frame)
            if state:self.session.restore_runtime(state)
            self.worker=SlowProcess(self.root,self.owned,self.config,fault_spec=worker_fault)
        except BaseException:
            self.close();raise

    def _environment(self,state=None):
        c=self.config
        return LongitudinalEnv(user_id=c['users'][self.episode%len(c['users'])],episode_id='episode:'+str(self.episode),
            program=c['programs'][self.episode%len(c['programs'])],initial=c['initial'],source_offset=self.offset,state=state)

    def _sink(self,phase,body):
        self.store.put(self.frame,phase,{'payload':body,'session_runtime':self.session.runtime_state()})
        self.fault(phase)

    def _recover_fast(self,prepared):
        scope=dict(run_id=self.owned.run_id,user_id=prepared['user_id'],decision_id=prepared['decision_id'],kind='reactive')
        attempts=self.ledger.scoped_attempts(scope,context='reactive')
        if not attempts:return None
        if len(attempts)!=1:raise ValueError('Ambiguous fast request identity')
        attempt=attempts[0]
        if attempt['response'] is None:
            if attempt['state']=='prepared':self.ledger.authorize_unsent_resume(attempt['attempt_id']);return None
            raise RequestUnresolved('Fast response unknown; no retry and no cost rollback')
        raw=self.ledger.response_object(attempt['attempt_id'])
        if raw.get('protocol_error'):raise ValueError('Invalid provider response protocol')
        response=coerce_json(raw['provider_response']['choices'][0]['message']['content'])
        self._replay_digest=hashlib.sha256(raw['provider_response']['choices'][0]['message']['content'].encode()).hexdigest()
        self.ledger.mark(attempt['attempt_id'],'parsed',{'replayed_locally_for_execution':True})
        return response

    def _fast(self,obs,snapshot):
        stored=self.store.get(self.frame,'after_reactive')
        if stored:
            self.session.restore_runtime(stored['session_runtime']);return stored['payload']
        ready=self.store.get(self.frame,'before_reactive') or self.store.get(self.frame,'before_retrieval')
        try:
            if ready:
                self.session.restore_runtime(ready['session_runtime']);prepared=ready['payload']
                raw=self._recover_fast(prepared)
                return self.session.infer_prepared(prepared,prepared_sink=self._sink,known_response=raw,
                    known_response_digest=getattr(self,'_replay_digest',None) if raw is not None else None)
            return self.session.decide(scene_from_observation(obs),user_id=self.env.user_id,context_group_id=self.env.context_group_id,
                decision_id='episode:'+str(self.episode)+':frame:'+str(self.frame),longitudinal_observation=obs,control_output=True,prepared_sink=self._sink)
        except ValueError:
            ready=self.store.get(self.frame,'before_reactive')
            if ready is None:raise
            p=ready['payload'];scope=dict(run_id=self.owned.run_id,user_id=p['user_id'],decision_id=p['decision_id'],kind='reactive')
            attempts=self.ledger.scoped_attempts(scope,context='reactive')
            if len(attempts)!=1 or attempts[0]['state']!='invalid_response' or attempts[0]['response'] is None:raise
            decision={'native_status':'invalid_response','native_success':False,'response_status':'invalid_response',
                      'raw_response_sha256':attempts[0]['response_sha256']}
            result={'snapshot':p['snapshot'],'decision':decision,'numerical_risk':p['numerical_risk'],
                    'private_memory':p['private_memory'],'rag':p['rag'],'planning':p['planning'],
                    'protocol':self.session.committer.protocol,'execution_status':'not_executed_G5_pending'}
            snap=EffectiveSnapshot.from_dict(p['snapshot'])
            if self.session.committer.token is not None:
                self.session.committer.record_decision(snap,decision_id=p['decision_id'],window_end_time_s=(self.frame+15)/5,decision_output=decision)
            self._sink('after_reactive',result)
            return result

    def _window_outcomes(self,start_frame,count):
        result=[]
        for frame in range(start_frame,start_frame+count):
            row=self.store.get(frame,'outcome')
            if row is None or row.get('episode_id')!=self.env.episode_id:break
            result.append(row['execution'])
        return result

    def _score_closed_windows(self):
        # At most three seconds of target decisions, queried from the immutable
        # journal. Reads are bounded; no whole-history scorer or learner target.
        current=self.env.state.local_frame
        start=max(0,current-15)
        if start%5==0:
            global_start=self.offset+start;row=self.store.get(global_start,'after_reactive')
            if row and current-start>=15:
                public=row['payload'];decision_id='episode:'+str(self.episode)+':frame:'+str(global_start)
                if self.evaluations.get(decision_id) is None:
                    score=self.evaluator.score(self.env.user_id,self._window_outcomes(global_start,15),required_frames=15)
                    closed=(global_start+15)/5
                    receipt=dict(decision_id=decision_id,user_id=self.env.user_id,episode_id=self.env.episode_id,
                        source_snapshot_hash=public['snapshot']['effective_hash'],scored_at_time_s=closed,window_end_time_s=closed,score=score)
                    feedback=self.evaluator.feedback(user_id=self.env.user_id,decision_id=decision_id,source_snapshot=public['snapshot'],
                        window_score=score,observed_at_s=closed,query_index=start//5)
                    self.evaluations.record(receipt,feedback)
                    self.fault('after_score_receipt')
                receipt=self.evaluations.get(decision_id)
                if self.session.committer.token is not None:
                    self.session.committer.record_score(self.env.user_id,decision_id,scored_at_time_s=receipt['scored_at_time_s'])

    def _deliver(self,now):
        for event in self.evaluations.due(self.env.user_id,now):
            receipt=self.evaluations.get(event['target_decision_id'])
            if receipt is None or receipt['scored_at_time_s']>now:raise ValueError('Feedback cannot precede durable external score')
            if self.session.committer.token is None:result={'status':'withheld_frozen_evaluation','persistent_changed':False}
            else:
                self.session.committer.record_score(self.env.user_id,event['target_decision_id'],scored_at_time_s=receipt['scored_at_time_s'])
                result=self.session.submit_queued_feedback(self.env.user_id,event,now_s=now,context_group_id=self.env.context_group_id)
            self.evaluations.delivered(event['feedback_id'],result)
            self.fault('after_feedback_delivery')

    def _postwork(self,task_id):
        if task_id:
            self.worker.execute_and_wait(task_id,inbox=self.session.slow_tasks,ledger=self.ledger)
        self.fault('after_slow_response')

    def run(self):
        started=time.perf_counter();initial_frame=self.frame
        try:
            while self.frame<self.config['max_frames']:
                existing=self.store.get(self.frame,'outcome')
                if existing:
                    self.env.state=type(self.env.state)(**existing['execution']['outcome']['after'])
                    checked=existing['execution'];self.held=checked['bias_origin']
                else:
                    obs=self.env.observation();now=obs['source_time_s']
                    if self.session.committer.token is not None:self.session.committer.expire(self.env.user_id,now_s=now)
                    snapshot=self.session.committer.snapshot(self.env.user_id,now_s=now,context_group_id=self.env.context_group_id)
                    self.session.slow_tasks.observe(snapshot)
                    self._deliver(now)
                    snapshot=self.session.committer.snapshot(self.env.user_id,now_s=now,context_group_id=self.env.context_group_id)
                    tick=self.env.state.local_frame%5==0
                    fast=self._fast(obs,snapshot) if tick else None
                    if fast:
                        snapshot=EffectiveSnapshot.from_dict(fast['snapshot'])
                        proposal=fast['decision'].get('control_proposal')
                    else:proposal=None
                    decision_id='episode:'+str(self.episode)+':frame:'+str(self.frame)
                    checked=self.store.get(self.frame,'checked')
                    if checked is None:
                        checked=self.executor.check(obs,snapshot,decision_id=decision_id,raw_proposal=proposal,held_bias=self.held,
                            episode_id=self.env.episode_id,is_decision_tick=tick,
                            native_error='invalid_response' if fast and fast['decision'].get('native_status')=='invalid_response' else None,
                            raw_response_digest=fast['decision'].get('raw_response_sha256') if fast else None)
                        self.store.put(self.frame,'checked',checked);self.fault('checked')
                    actual=self.session.committer.snapshot(self.env.user_id,now_s=now,context_group_id=self.env.context_group_id)
                    if actual.effective_hash!=checked['effective_snapshot']['effective_hash']:raise ValueError('Effective state changed before actual execution')
                    checked=self.executor.execute(self.env,checked);self.fault('after_env_step')
                    if checked['outcome'] is None:raise InvalidExecution('Previous acceleration unavailable; simulator step refused')
                    self.store.put(self.frame,'outcome',{'episode_id':self.env.episode_id,'execution':checked})
                    self.held=checked['bias_origin'];self.fault('outcome')
                self._score_closed_windows()
                active=self.session.slow_tasks.active(self.env.user_id)
                task_id=active['task_id'] if active else None
                if self.store.get(self.frame,'postwork') is None:
                    self._postwork(task_id)
                    self.store.put(self.frame,'postwork',{'slow_task_id':task_id,'source_time_s':self.env.observation()['source_time_s']})
                next_frame=self.frame+1
                if self.env.state.terminal:
                    self.episode+=1;self.offset=next_frame;self.held=None;next_state=None
                else:next_state=self.env.state.to_dict()
                checkpoint=dict(next_frame=next_frame,episode_index=self.episode,source_offset=self.offset,environment=next_state,held_bias=self.held)
                self.store.complete(self.frame,checkpoint);self.fault('complete')
                self.frame=next_frame
                if next_state is None:self.env=self._environment()
            result=self.summary('technical_complete')
        except (RequestUnresolved,LLMBudgetExceeded,ReservationExceeded,InvalidExecution) as exc:
            stop='invalid_execution_stop' if isinstance(exc,InvalidExecution) else 'budget_stop' if isinstance(exc,(LLMBudgetExceeded,ReservationExceeded)) else 'unresolved_request_stop'
            self.store.stop(self.frame,{'status':stop,'error_type':type(exc).__name__,'reason':str(exc),'cost':self.ledger.summary()})
            result=self.summary(stop)
        result['wall_elapsed_s']=time.perf_counter()-started;result['source_frames_this_invocation']=self.frame-initial_frame
        atomic_json(self.root/'summary.json',result)
        self.export_trace()
        return result

    def summary(self,status):
        import resource,sys
        counts=Counter();frames=0;episode_rows=[];episode_name=None;declared=[]
        def close_episode(name,rows):
            if name is None:return
            for low,high in ((3.,12.),(42.,57.)):
                selected=[v for v in rows if v['outcome'] is not None and low<=v['outcome']['episode_time_s']<high]
                score=self.evaluator.score(rows[0]['decision_result']['user_id'],selected,required_frames=round((high-low)*5))
                declared.append({'episode_id':name,'window_s':[low,high],'score':score})
        for frame,row in self.store.rows('outcome'):
            frames+=1;v=row['execution'];counts[v['decision_result']['execution_status']]+=1
            counts['collision']+=bool(v['outcome'] and v['outcome']['collision']);counts['normal_success']+=v['normal_success']
            if episode_name!=row['episode_id']:
                close_episode(episode_name,episode_rows);episode_rows=[];episode_name=row['episode_id']
            episode_rows.append(v)
        close_episode(episode_name,episode_rows)
        scores=Counter(r['score']['status'] for r in self.evaluations.receipt_rows())
        usage=self.ledger.summary();rss=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss*(1 if sys.platform=='darwin' else 1024)
        slow_stats=json.loads((self.root/'slow_cache_stats.json').read_text()) if (self.root/'slow_cache_stats.json').exists() else {'entries':0,'peak_entries':0}
        return dict(schema_version='executed_route_summary_v1',status=status,run_id=self.owned.run_id,source_frames=frames,
            technical_complete=status=='technical_complete' and frames==self.config['max_frames'],
            evaluation_valid=bool(declared) and all(r['score']['status']=='observed' for r in declared),
            claim_supported=False,formal_result_eligibility='PILOT_ONLY' if self.config['inference_mode']=='cloud_pilot' else 'ENGINEERING_ONLY',feedback_source='controlled_simulation',
            outcomes=dict(counts),score_window_status=dict(scores),declared_preference_windows=declared,
            cost=usage,source_clock='5Hz integer frames; source time pauses during IO',
            fast_cache=self.cache.stats(),slow_cache=slow_stats,rss_parent_bytes=rss,
            scope=('Actual cloud-model integration pilot + real longitudinal env.step; no formal scientific claim' if self.config['inference_mode']=='cloud_pilot'
                else 'Actual ResponsiveGPT protocol pipeline + real longitudinal env.step; fixed zero-API transports, no real language effect claim'))

    def export_trace(self):
        from ..infrastructure.atomic_io import sync_directory
        target=self.root/'trajectory.jsonl.gz';temp=self.root/'trajectory.jsonl.gz.pending'
        with temp.open('wb') as out:
            # Full rows, lossless and deterministic headers. The previous trace
            # and its atomic replacement can coexist within the run disk bound.
            with gzip.GzipFile(filename='',mode='wb',fileobj=out,mtime=0) as compressed:
                for frame,row in self.store.rows('outcome'):
                    compressed.write((canonical({'source_frame':frame,**row})+'\n').encode())
            out.flush();os.fsync(out.fileno())
        os.replace(temp,target);sync_directory(self.root)

    def close(self):
        if getattr(self,'worker',None) is not None:self.worker.close();self.worker=None
        if getattr(self,'ledger',None) is not None:self.ledger.close();self.ledger=None
        if getattr(self,'owned',None) is not None:self.owned.close()
