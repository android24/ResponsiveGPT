"""One current snapshot for fast/risk-planning/public RAG/private memory.

Optional durable split-phase slow work keeps network IO out of the decision
process. The inline planning adapter remains for historical replay integration;
G5 still owns simulation execution, not this check-only decision facade.
"""
from collections import deque
from contextlib import nullcontext
from dataclasses import asdict
import json
from .temporal_inputs import TaskClock
from .online_inputs import current_risk_scene
from .longitudinal_risk import risk_context, controller
from .feedback_memory import FeedbackMemory
from .planning_schema import validate_planning_output
from .planning_policy import planning_freshness
from .slow_tasks import stable_snapshot
from ..domain.preference_state import content_hash


class PreferenceSession:
    def __init__(self, committer, reactive, planning, rag, *, slow_tasks=None):
        self.committer=committer
        self.reactive=reactive
        self.planning=planning
        self.rag=rag
        self.slow_tasks=slow_tasks
        self.feedback_memory=FeedbackMemory(committer.store)
        self.clocks={}
        self.last_planning={}
        self.plans={}
        self.history={}

    def _context(self,snapshot):
        return {**self.reactive.cache_namespace,**snapshot.cache_context(),
                'caller_protocol':self.reactive.cache_namespace.get('protocol'),
                'protocol':self.committer.protocol+':'+self.committer.rule+':preference_session_w5_v1'}

    def _admit_plan(self,body,result):
        if result.get('status')=='planning_ready':
            self.plans[body['snapshot']['user_id']]={'snapshot':body['snapshot'],'planning':result['planning'],
                'expires_at_time_s':body['expires_at_time_s'],'context':body['cache_context'],
                'source_frame':body['payload']['current_frame']}

    def decide(self, scene, *, user_id, context_group_id, decision_id, longitudinal_observation=None, controller_bias=0., control_output=False, prepared_sink=None):
        scene=current_risk_scene(scene)
        clock=self.clocks.setdefault(user_id,TaskClock()).observe(scene)
        now=clock['source_time_s']
        if now is None:
            raise ValueError('Preference session requires reliable source time')
        snapshot=self.committer.snapshot(user_id,now_s=now,context_group_id=context_group_id)
        slow_status={'status':'inline_planning_adapter'}
        if self.slow_tasks is not None:
            self.slow_tasks.observe(snapshot)
            active=self.slow_tasks.active(user_id)
            if active:
                slow_status={'status':active['status'],'task_id':active['task_id']}
                if active['status']=='responded':
                    slow_status=self.slow_tasks.collect(active['task_id'],self.committer,cache_context=self._context(snapshot))
                    self._admit_plan(json.loads(active['body']),slow_status)
                    snapshot=self.committer.snapshot(user_id,now_s=now,context_group_id=context_group_id)
                    self.slow_tasks.observe(snapshot)
        context=self._context(snapshot)
        if self.slow_tasks is not None and self.committer.token is not None:
            # Pending feedback survives a busy risk worker. Schedule it before
            # the next risk refresh; a completed hold on identical evidence is
            # not a new vote or a reason to repeatedly call the model.
            self._queue_pending_feedback(snapshot)
        risk=risk_context(longitudinal_observation,user_id=user_id,source_frame=scene.frame_index,now_s=now)
        if risk['validity']=='valid':
            risk=controller(longitudinal_observation,snapshot.values,bias=controller_bias)['risk']
        memory=self.feedback_memory.query(snapshot)
        usage=getattr(self.reactive.llm,'usage_context',None)
        last=self.last_planning.get(user_id)
        planning_due=last is None or now-last>=2.0
        planning={'diagnostics':{'response_status':'not_scheduled','reason':'two_second_minimum_interval'}}
        planning_input_hash=None
        if planning_due:
            self.last_planning[user_id]=now
            payload=dict(dataset=scene.scene_type,driver_type='typed_preference',feedback='',
                planning_interval=10,current_frame=scene.frame_index,time_horizon_s=2.0,
                recent_scene_summaries=json.dumps(asdict(scene),sort_keys=True),
                recent_safety_summaries='[]',recent_decision_summaries=json.dumps(list(self.history.get(user_id,[]))[-4:],sort_keys=True),
                current_safety_snapshot=json.dumps(risk,sort_keys=True),feedback_memory=memory)
            if self.slow_tasks is not None:
                task_id='risk:'+content_hash({'decision_id':decision_id,'snapshot':snapshot.to_dict(),'context':context})
                queued=self.slow_tasks.enqueue(task_id=task_id,kind='risk_planning',snapshot=snapshot,payload=payload,cache_context=context)
                planning={'diagnostics':{'response_status':queued['status'],'task_id':queued['task_id']}}
                if queued['status']=='queued':planning_input_hash=snapshot.effective_hash
            else:
                planning_input_hash=snapshot.effective_hash
                scope=getattr(self.planning.chat_model,'set_request_scope',None)
                if callable(scope):scope(run_id=self.committer.store.run_id,user_id=user_id,decision_id=decision_id,kind='risk_planning')
                with usage('planning') if callable(usage) else nullcontext():
                    planning=self.planning.plan(**payload,cache_context=context,effective_snapshot=snapshot)
                if planning.get('diagnostics',{}).get('response_status') != 'invalid_response':
                    self.plans[user_id]={'snapshot':snapshot.to_dict(),'planning':validate_planning_output(planning),
                        'expires_at_time_s':now+2.,'context':context,'source_frame':scene.frame_index}
        hint='';metadata=None
        admitted=self.plans.get(user_id)
        plan_status='missing'
        if admitted:
            current=self.committer.snapshot(user_id,now_s=now,context_group_id=context_group_id)
            if (now < admitted['expires_at_time_s'] and stable_snapshot(admitted['snapshot'])==stable_snapshot(current.to_dict())
                and admitted['context']['protocol']==context['protocol']
                and admitted['context'].get('caller_protocol')==context.get('caller_protocol')
                and admitted['context'].get('knowledge_hash')==context.get('knowledge_hash')):
                hint=json.dumps(admitted['planning'],sort_keys=True)
                metadata={**planning_freshness(scene.frame_index,admitted['source_frame'],int(2*(clock['frame_rate_hz'] or 5))),
                          'hint_admitted':True}
                plan_status='admitted'
            else:
                plan_status='stale_suppressed'
        # Reject a state change during any inline slow/retrieval work instead of
        # allowing a stale output to become the current decision's evidence.
        fresh=self.committer.snapshot(user_id,now_s=now,context_group_id=context_group_id)
        if fresh.effective_hash!=snapshot.effective_hash:
            snapshot=fresh;context=self._context(snapshot);memory=self.feedback_memory.query(snapshot)
            if risk['validity']=='valid':risk=controller(longitudinal_observation,snapshot.values,bias=controller_bias)['risk']
            hint='';metadata=None;plan_status='state_changed_planning_suppressed'
        prepared=dict(schema_version='prepared_decision_v1',user_id=user_id,decision_id=decision_id,
            snapshot=snapshot.to_dict(),scene=asdict(scene),clock=clock,context=context,numerical_risk=risk,
            private_memory=memory,planning=planning,planning_input_hash=planning_input_hash,
            planning_hint=hint,planning_metadata=metadata,planning_hint_status=plan_status,
            planning_advisory_origin_hash=admitted['snapshot']['effective_hash'] if hint else None,
            slow_status=slow_status,longitudinal_observation=longitudinal_observation,
            controller_bias=controller_bias,control_output=control_output)
        return self.infer_prepared(prepared,prepared_sink=prepared_sink)

    def infer_prepared(self, prepared, *, prepared_sink=None, known_response=None, known_response_digest=None):
        """Resume a frozen inference input without running slow state changes again."""
        from .effective_snapshot import EffectiveSnapshot
        from ..domain.models import SceneState
        from .control_proposal import control_context, control_decision
        prepared=json.loads(json.dumps(prepared,allow_nan=False,sort_keys=True))
        if prepared.get('schema_version')!='prepared_decision_v1':raise ValueError('Unknown prepared input schema')
        snapshot=EffectiveSnapshot.from_dict(prepared['snapshot']);user_id=prepared['user_id'];decision_id=prepared['decision_id']
        scene=SceneState(**prepared['scene']);now=prepared['clock']['source_time_s']
        if (snapshot.user_id!=user_id or snapshot.source_time_s!=now or scene.frame_index!=prepared['clock']['source_frame']
            or scene.source_time_s is not None and scene.source_time_s!=now
            or prepared['context']!=self._context(snapshot)):
            raise ValueError('Prepared inference identity/clock changed')
        fresh=self.committer.snapshot(user_id,now_s=now,context_group_id=snapshot.context_group_id)
        if fresh.effective_hash!=snapshot.effective_hash:raise ValueError('Prepared preference state changed; do not rebuild/reissue paid request')
        sink=prepared_sink or (lambda phase,body:None)
        if 'rag' not in prepared:
            sink('before_retrieval',prepared)
            embedder=getattr(getattr(self.rag,'retriever',None),'embedder',None)
            scope=getattr(embedder,'set_request_scope',None)
            if callable(scope):scope(run_id=self.committer.store.run_id,user_id=user_id,decision_id=decision_id,kind='retrieval')
            prepared['rag']=self.rag.run(dataset=scene.scene_type,scene=scene,driver_type='typed_preference',feedback='',
                cache_context=prepared['context'],effective_snapshot=snapshot)
        fresh=self.committer.snapshot(user_id,now_s=now,context_group_id=snapshot.context_group_id)
        if fresh.effective_hash!=snapshot.effective_hash:
            if prepared_sink is not None:raise ValueError('Preference changed after persisted retrieval input')
            snapshot=fresh;prepared['snapshot']=snapshot.to_dict();prepared['context']=self._context(snapshot)
            prepared['private_memory']=self.feedback_memory.query(snapshot)
            if prepared['numerical_risk']['validity']=='valid':
                prepared['numerical_risk']=controller(prepared['longitudinal_observation'],snapshot.values,bias=prepared['controller_bias'])['risk']
            prepared.update(planning_hint='',planning_metadata=None,planning_hint_status='state_changed_planning_suppressed',planning_advisory_origin_hash=None)
            prepared['rag']=self.rag.run(dataset=scene.scene_type,scene=scene,driver_type='typed_preference',feedback='',cache_context=prepared['context'],effective_snapshot=snapshot)
        # SQLite/JSON recovery sorts dictionaries. Canonicalize before the first
        # dispatch too, so recovery never changes the actual prompt bytes.
        prepared=json.loads(json.dumps(prepared,allow_nan=False,sort_keys=True))
        sink('before_reactive',prepared)
        model=self.reactive.llm;scope=getattr(model,'set_request_scope',None)
        if callable(scope):scope(run_id=self.committer.store.run_id,user_id=user_id,decision_id=decision_id,kind='reactive')
        usage=getattr(model,'usage_context',None)
        expected=control_context(snapshot,decision_id) if prepared['control_output'] else None
        if known_response is not None:
            if expected is None:raise ValueError('Only explicit control responses support this recovery port')
            decision=control_decision(known_response,expected,raw_digest=known_response_digest)
        else:
            with usage('reactive') if callable(usage) else nullcontext():
                kwargs={} if expected is None else {'control_context':expected}
                reactive=self.reactive.step(scene,'typed_preference','',evidence_pack=prepared['rag']['evidence_pack'],
                    allow_profile_update=False,cache_context=prepared['context'],effective_snapshot=snapshot,
                    planning_hint=prepared['planning_hint'],planning_metadata=prepared['planning_metadata'],
                    numerical_risk=prepared['numerical_risk'],feedback_memory=prepared['private_memory'],**kwargs)
            decision=reactive.decision
        fresh=self.committer.snapshot(user_id,now_s=now,context_group_id=snapshot.context_group_id)
        if fresh.effective_hash!=snapshot.effective_hash:return self._state_changed(user_id,decision_id,snapshot,fresh)
        bias=decision['control_proposal']['longitudinal_bias_mps2'] if expected is not None else prepared['controller_bias']
        risk=prepared['numerical_risk'];check=None
        if risk['validity']=='valid':check=controller(prepared['longitudinal_observation'],snapshot.values,bias=bias)
        result={'snapshot':snapshot.to_dict(),'decision':decision,'planning':prepared['planning'],'numerical_risk':risk,
                'private_memory':prepared['private_memory'],'controller_check':check,'slow_status':prepared['slow_status'],
                'planning_hint_status':prepared['planning_hint_status'],'rag':prepared['rag'],
                'consumer_identity':{name:(prepared['planning_input_hash'] if name=='planning' else snapshot.effective_hash) for name in ('reactive','planning','rag','decision_record')},
                'planning_advisory_origin_hash':prepared['planning_advisory_origin_hash'],
                'execution_status':'not_executed_G5_pending','protocol':self.committer.protocol}
        if self.committer.token is not None:
            self.committer.record_decision(snapshot,decision_id=decision_id,window_end_time_s=(round(now*5)+15)/5 if prepared['control_output'] else now+3.,decision_output=decision,
                longitudinal_observation=prepared['longitudinal_observation'] if risk['validity']=='valid' else None,controller_bias=bias)
        history=self.history.setdefault(user_id,deque(maxlen=64))
        if not any(item['decision_id']==decision_id for item in history):
            history.append({'decision_id':decision_id,'snapshot_hash':snapshot.effective_hash,'source_time_s':now})
        sink('after_reactive',result)
        return result

    def runtime_state(self):
        return dict(schema_version='session_runtime_v1',clocks={k:asdict(v) for k,v in self.clocks.items()},
            last_planning=self.last_planning,plans=self.plans,history={k:list(v) for k,v in self.history.items()})

    def restore_runtime(self,state):
        if state['schema_version']!='session_runtime_v1':raise ValueError('Unknown session recovery schema')
        self.clocks={k:TaskClock(**v) for k,v in state['clocks'].items()}
        self.last_planning=state['last_planning'];self.plans=state['plans']
        self.history={k:deque(v,maxlen=64) for k,v in state['history'].items()}

    @staticmethod
    def _state_changed(user_id,decision_id,old,fresh):
        return {'status':'stale_decision','reason':'state_changed_during_processing','user_id':user_id,
                'decision_id':decision_id,'old_snapshot_hash':old.effective_hash,'current_snapshot_hash':fresh.effective_hash,
                'execution_status':'not_executed_G5_pending'}

    def submit_queued_feedback(self,user_id,event,*,now_s,context_group_id):
        if self.slow_tasks is None:
            raise ValueError('Durable slow inbox required for queued preference reasoning')
        received=self.committer.ingest(user_id,event,now_s=now_s)
        if received['status']!='pending':
            return received
        snapshot=self.committer.snapshot(user_id,now_s=now_s,context_group_id=context_group_id)
        self.slow_tasks.observe(snapshot)
        return self._queue_pending_feedback(snapshot)

    def _queue_pending_feedback(self,snapshot):
        from .preference_reasoning import build_task
        active=self.slow_tasks.active(snapshot.user_id)
        if active:
            return {'status':'busy','task_id':active['task_id']}
        with self.committer.store.connection() as db:
            rows=list(db.execute("SELECT body FROM feedback WHERE user_id=? AND status='pending' ORDER BY json_extract(body,'$.arrived_at_time_s'),feedback_id LIMIT 96",(snapshot.user_id,)))
        events=[json.loads(row['body']) for row in rows]
        checked=set()
        for event in events:
            ids=[event['feedback_id']]
            if event['kind']=='behavior_comparison' and event['scope']=='persistent' and self.committer.rule=='risk_conditioned':
                ids=[e['feedback_id'] for e in events if (e['dimension'],e['scope'],e['kind'])==(event['dimension'],'persistent','behavior_comparison')]
            task_id=content_hash({'feedback_ids':ids,'profile_hash':snapshot.profile_hash,'profile_version':snapshot.profile_version,
                'intent_version':snapshot.intent_version,'values':snapshot.values,'context':{k:v for k,v in self._context(snapshot).items()
                    if k not in ('effective_snapshot_hash',)}})
            if task_id in checked or self.slow_tasks.get(task_id) is not None:
                continue
            checked.add(task_id)
            try:
                payload=build_task(self.committer,snapshot,task_id=task_id,feedback_ids=ids)
            except ValueError:
                continue
            return self.slow_tasks.enqueue(task_id=task_id,kind='preference',snapshot=snapshot,payload=payload,cache_context=self._context(snapshot))
        return {'status':'held','reason':'no_new_eligible_evidence'}

    def submit_feedback(self, user_id, event, *, now_s, proposer=None):
        # Explicit transparent baseline adapter retained with its original name;
        # production reasoning uses the same committer through the durable inbox.
        received=self.committer.ingest(user_id,event,now_s=now_s)
        if received['status']!='pending':
            return received
        proposal=self.committer.prepare(user_id,[event['feedback_id']],now_s=now_s,
                                        proposal_id='feedback:'+event['feedback_id'])
        if proposal.get('status')=='held':
            return proposal
        if proposer is None:
            return {'status':'proposal_ready','proposal':proposal,'reason':'proposer_approval_required'}
        approved=proposer(json.loads(json.dumps(proposal)))
        return self.committer.commit(user_id,approved,now_s=now_s)


def transparent_proposer(proposal):
    """Explicit transparent baseline approval; not LLM/structured-reasoning evidence."""
    return proposal
