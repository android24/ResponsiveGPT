"""One owned G6 study: 600 adaptation frames, then 300 frozen evaluation frames.

No state cloning, run-ID rewriting, clock reset, budget reset or hidden-target
transfer. The study graph is part of the owned identity. Existing production and
v2 runners stay unchanged. This fresh engineering entry cannot call cloud APIs
or resume partially reconciled work.
"""
import hashlib
import json
from pathlib import Path
from ..domain.preference_state import content_hash, canonical
from ..infrastructure.atomic_io import atomic_json
from ..infrastructure.evaluation_store import EvaluationStore
from ..infrastructure.execution_store import ExecutionStore
from ..infrastructure.request_ledger import RequestUnresolved
from ..infrastructure.state_store import StateStore
from ..simulation.feedback_evaluator import ControlledEvaluator
from ..simulation.longitudinal_env import LongitudinalEnv
from .execution_components import build_execution_session
from .execution_config import execution_config
from .execution_runner import ExecutionRunner, InvalidExecution, source_identity
from .execution_service import ExecutionService
from .execution_worker import SlowProcess
from .feedback_memory import FeedbackMemory
from .g6_matched_controls import install_control, full_feedback_history, FEEDBACK_QUERY_INDICES
from .g6_matched_controls_v2 import MatchedDevelopmentRunnerV2, ARMS
from .longitudinal_risk import context_group_id
from .pattern_preference_baseline import install_pattern_policy
from .preference_committer import PreferenceCommitter
from .run_identity import RunDirectory

VERSION='g6_adapt_then_frozen_study_v3'
ADAPT_FRAMES=600
TOTAL_FRAMES=900


def sha(path):
    h=hashlib.sha256()
    with Path(path).open('rb') as handle:
        for block in iter(lambda:handle.read(1024*1024),b''):h.update(block)
    return h.hexdigest()


def freeze_learning(session, *, now_s, context_group_id):
    """Revoke application write authority; keep original immutable provenance.

    Known pending outputs are withheld without an extra model or learning step.
    An unknown/dispatched task must stop; it is never reclaimed or resent.
    """
    if session.committer.token is None:
        raise PermissionError('An already frozen session is not a new handoff')
    writer=session.committer;store=writer.store
    snapshot=writer.snapshot(next_user(session),now_s=now_s,context_group_id=context_group_id)
    history=full_feedback_history(store,snapshot)
    private=session.feedback_memory.query(snapshot)
    old_context=session._context(snapshot)
    withheld=[]
    with session.slow_tasks.transaction() as db:
        rows=list(db.execute("SELECT task_id,status,body_hash,response_hash FROM tasks WHERE status IN ('queued','dispatched','responded','unresolved')"))
        if any(row['status'] in ('dispatched','unresolved') for row in rows):
            raise RequestUnresolved('Do not freeze or redispatch a study with unresolved slow work')
        for row in rows:
            result=dict(status='stale',reason='withheld_at_frozen_phase_boundary',persistent_changed=False)
            db.execute("UPDATE tasks SET status='stale',result=? WHERE task_id=?",(canonical(result),row['task_id']))
            withheld.append(dict(row))
    with store.connection() as db:
        state=store.load(snapshot.user_id,db).to_dict()
        counts={name:db.execute('SELECT count(*) FROM '+name).fetchone()[0]
                for name in ('profiles','versions','feedback','decisions','intents','audits','proposals')}
        feedback_ids=[r[0] for r in db.execute('SELECT feedback_id FROM feedback ORDER BY feedback_id')]
    digest=sha(store.path)
    readonly=StateStore(store.path,run_id=store.run_id,read_only=True)
    session.committer=PreferenceCommitter(readonly,protocol='frozen_evaluation',rule=writer.rule)
    session.feedback_memory=FeedbackMemory(readonly)
    # Stale risk advice is not the user's feedback memory. Start the evaluation
    # risk planner from its current observation; preserve past decision history.
    session.plans={};session.last_planning={}
    after=session.committer.snapshot(snapshot.user_id,now_s=now_s,context_group_id=context_group_id)
    after_history=full_feedback_history(readonly,after)
    assert after.to_dict()==snapshot.to_dict()
    assert after_history==history and session.feedback_memory.query(after)==private
    new_context=session._context(after)
    assert old_context['protocol']!=new_context['protocol'] and sha(store.path)==digest
    store.path.chmod(0o444)
    return dict(version=VERSION+':freeze_capsule',run_id=store.run_id,source_time_s=now_s,
        preference_store_sha256=digest,state=state,table_counts=counts,feedback_ids=feedback_ids,
        complete_feedback_history=history,production_private_memory=private,
        old_cache_context=old_context,new_cache_context=new_context,
        known_pending_tasks_withheld=withheld,writer_token_revoked=True,
        semantics='Same owned DB/version/history; no extra learning, copied labels or reset source clock')


def next_user(session):
    with session.committer.store.connection() as db:
        rows=list(db.execute('SELECT user_id FROM profiles'))
    if len(rows)!=1:raise ValueError('The staged study binds exactly one controlled subject')
    return rows[0][0]


class StagedDevelopmentRunner(MatchedDevelopmentRunnerV2):
    def __init__(self,root,config,targets,*,arm,evaluation_initial,resume=False,fault=None,worker_fault=None):
        if resume:raise PermissionError('Staged G6 is fresh only; preserve partial state and unknown requests')
        if arm not in ARMS:raise ValueError('Unknown staged control')
        cfg=execution_config(**config)
        if (cfg['inference_mode']!='offline_contract' or cfg['protocol']!='online_predict_then_feedback'
                or cfg['max_frames']!=TOTAL_FRAMES or len(cfg['users'])!=1
                or cfg['programs']!=['constant','brake_recover','pulse']
                or cfg['update_rule']!=('risk_conditioned' if arm=='full' else 'transparent')
                or cfg['reasoning_mode']!=('structured' if arm=='full' else 'direct')):
            raise PermissionError('Explicit finite zero-API staged config required')
        evaluation_initial=dict(evaluation_initial)
        evaluation_group=context_group_id('pulse',evaluation_initial)
        if evaluation_initial['gap_m']<=0:raise ValueError('Declared evaluation gap must be positive')
        adaptation_groups=[context_group_id(p,cfg['initial']) for p in cfg['programs'][:2]]
        if evaluation_group in adaptation_groups:raise ValueError('Adaptation/evaluation context overlap')
        study=dict(version=VERSION,arm=arm,protocol='online_adaptation_then_frozen_evaluation',
            phases=[dict(name='adaptation',source_frames=[0,ADAPT_FRAMES],episode_ids=['episode:0','episode:1'],
                         learning=True,context_groups=adaptation_groups),
                    dict(name='frozen_evaluation',source_frames=[ADAPT_FRAMES,TOTAL_FRAMES],episode_ids=['episode:2'],
                         learning=False,context_groups=[evaluation_group])],
            evaluation_initial=evaluation_initial,feedback_query_indices=list(FEEDBACK_QUERY_INDICES),
            adaptation_feedback_limit=8,evaluation_feedback='four opportunities scored then withheld, never ingested',
            collision_rule='stop at first collision; never advance/reset to manufacture complete phases',
            budget='one owned request ledger and immutable total limit across both phases',resume=False)
        self.root=Path(root);self.config=cfg;self.arm=arm;self.study=study
        self._study_body_hash=content_hash(study);self._config_body_hash=content_hash(cfg)
        self.fault=fault or (lambda _:None);self.worker=None;self.ledger=None
        self.phase='adaptation';self.freeze_capsule=None;self.frozen_checks=0
        self.owned=RunDirectory(root,mode='create',identity=dict(config=cfg,study=study,source=source_identity(),
            knowledge='default_public_kb_v1',metric='controlled_feedback_and_behavior_v1'))
        try:
            self.evaluator=ControlledEvaluator(targets,program=cfg['feedback_program'])
            target_identity=content_hash(dict(targets=targets,program=cfg['feedback_program']))
            self.evaluations=EvaluationStore(self.root/'evaluation/scores.sqlite',run_id=self.owned.run_id,target_identity=target_identity,create=True)
            atomic_json(self.root/'config.json',cfg);atomic_json(self.root/'study.json',study)
            self.study_sha256=sha(self.root/'study.json');(self.root/'study.json').chmod(0o444)
            atomic_json(self.root/'evaluation/targets.json',dict(source='independent_controlled_simulation',targets=targets,program=cfg['feedback_program'],identity=target_identity))
            (self.root/'evaluation/targets.json').chmod(0o444)
            self.session,self.ledger,self.cache=build_execution_session(self.root,self.owned,cfg,create=True,fault=self.fault)
            self.store=ExecutionStore(self.root/'execution.sqlite',run_id=self.owned.run_id,identity_hash=self.owned.identity_hash,create=True)
            self.executor=ExecutionService();self.frame=0;self.episode=0;self.offset=0;self.held=None
            self.env=self._environment();self.worker=SlowProcess(self.root,self.owned,cfg,fault_spec=worker_fault)
            if arm in ('fixed_profile','full_history_direct'):install_control(self.session,arm)
            if arm=='respond_pattern_plus_transparent':install_pattern_policy(self.session,lambda:self.env.observation())
            original=self.evaluator.feedback
            def feedback(**kwargs):
                episode=int(kwargs['decision_id'].split(':')[1])
                return original(**kwargs) if episode<3 and kwargs['query_index'] in FEEDBACK_QUERY_INDICES else None
            self.evaluator.feedback=feedback
        except BaseException:
            self.close();raise

    def _environment(self,state=None):
        previous=getattr(self,'env',None)
        if previous is not None and previous.state.terminal=='collision':
            raise InvalidExecution('Study collision stop; preserve incomplete phases without replacement')
        if self.frame>=TOTAL_FRAMES:return previous
        if self.episode==2:
            if self.frame!=ADAPT_FRAMES or state is not None:raise InvalidExecution('Phase boundary is not the declared complete adaptation')
            self._check_study()
            if self.ledger.summary()['unresolved_requests']:
                raise RequestUnresolved('Unknown request at phase boundary; do not freeze/reissue')
            self.freeze_capsule=freeze_learning(self.session,now_s=ADAPT_FRAMES/5,context_group_id=previous.context_group_id)
            self.freeze_capsule.update(study_sha256=self.study_sha256,owned_identity_hash=self.owned.identity_hash,source_frame=ADAPT_FRAMES,
                request_ledger='requests.sqlite',cost_before_frozen=self.ledger.summary(),run_limits=self.ledger.run_limits)
            atomic_json(self.root/'freeze-capsule.json',self.freeze_capsule);(self.root/'freeze-capsule.json').chmod(0o444)
            self.phase='frozen_evaluation';self.fault('after_frozen_boundary')
        initial=self.study['evaluation_initial'] if self.episode==2 else self.config['initial']
        return LongitudinalEnv(user_id=self.config['users'][0],episode_id='episode:'+str(self.episode),
            program=self.config['programs'][self.episode],initial=initial,source_offset=self.offset,state=state)

    def _deliver(self,now):
        self._check_study()
        if self.phase=='frozen_evaluation':
            writer=self.session.committer
            if writer.token is not None or not writer.store.read_only:
                raise InvalidExecution('Frozen phase regained preference write authority')
        super()._deliver(now)
        if self.phase=='frozen_evaluation':
            if sha(self.session.committer.store.path)!=self.freeze_capsule['preference_store_sha256']:
                raise InvalidExecution('Frozen user state or feedback memory bytes changed')
            self.frozen_checks+=1

    def _check_study(self):
        if (sha(self.root/'study.json')!=self.study_sha256 or content_hash(self.study)!=self._study_body_hash
                or content_hash(self.config)!=self._config_body_hash):
            raise InvalidExecution('Study graph or execution config drift; do not reset/relabel the run')

    def summary(self,status):
        result=super().summary(status)
        result.update(schema_version=VERSION+':summary',protocol=self.study['protocol'],phase=self.phase,
            study_sha256=self.study_sha256,study_graph=self.study,freeze_capsule_present=self.freeze_capsule is not None,
            frozen_state_checks=self.frozen_checks,formal_protocol_frozen=False,
            scope='Fresh zero-API adaptation/frozen-evaluation engineering; not formal model-effect evidence')
        if self.freeze_capsule:
            result['frozen_store_unchanged']=sha(self.session.committer.store.path)==self.freeze_capsule['preference_store_sha256']
        return result
