"""Cloud counterpart of the sealed 600→300 study, using the same frame loop."""
from copy import deepcopy
from pathlib import Path
from .g6_cloud_contract import VERSION,validate_config,sha
from .g6_cloud_runtime import build_session,G6SlowProcess
from .g6_staged import StagedDevelopmentRunner,ADAPT_FRAMES,TOTAL_FRAMES
from .g6_matched_controls import install_control,FEEDBACK_QUERY_INDICES
from .pattern_preference_baseline import install_pattern_policy
from .execution_runner import source_identity
from .execution_service import ExecutionService
from .longitudinal_risk import context_group_id
from .run_identity import RunDirectory
from ..domain.preference_state import content_hash
from ..infrastructure.atomic_io import atomic_json
from ..infrastructure.evaluation_store import EvaluationStore
from ..infrastructure.execution_store import ExecutionStore
from ..simulation.feedback_evaluator import ControlledEvaluator

class CloudDevelopmentRunner(StagedDevelopmentRunner):
    session_builder=staticmethod(build_session)
    worker_type=G6SlowProcess
    def __init__(self,root,config,targets,*,resume=False,fault=None,worker_fault=None):
        if resume:raise PermissionError('G6 cloud study is single use, including known/unknown interrupted responses')
        plan,slot=validate_config(config,root);cfg=deepcopy(config);arm=slot['arm']
        # Separate evaluation input is hash-bound before clients or owned files.
        target_path=Path(cfg['g6_binding']['plan_path']).parent/plan['targets']
        declared=__import__('json').loads(target_path.read_text())['targets_by_unit'][slot['unit_id']]
        if targets!=declared:raise PermissionError('Hidden development evaluation inputs drift')
        ev=deepcopy(slot['evaluation_initial'])
        self.root=Path(root);self.config=cfg;self.arm=arm
        self.study=dict(version=VERSION,arm=arm,protocol='online_adaptation_then_frozen_evaluation',
            phases=[dict(name='adaptation',source_frames=[0,ADAPT_FRAMES],episode_ids=['episode:0','episode:1'],learning=True,
                         context_groups=[context_group_id(p,cfg['initial']) for p in cfg['programs'][:2]]),
                    dict(name='frozen_evaluation',source_frames=[ADAPT_FRAMES,TOTAL_FRAMES],episode_ids=['episode:2'],learning=False,
                         context_groups=[context_group_id('pulse',ev)])],evaluation_initial=ev,
            feedback_query_indices=list(FEEDBACK_QUERY_INDICES),adaptation_feedback_limit=8,
            evaluation_feedback='four opportunities scored then withheld, never ingested',
            collision_rule='stop at first collision; never advance/reset to manufacture complete phases',
            budget='one owned request ledger and immutable total limit across both phases',resume=False)
        self._study_body_hash=content_hash(self.study);self._config_body_hash=content_hash(cfg)
        self.fault=fault or (lambda _:None);self.worker=None;self.ledger=None
        self.phase='adaptation';self.freeze_capsule=None;self.frozen_checks=0
        self.owned=RunDirectory(root,mode='create',identity=dict(config=cfg,study=self.study,source=source_identity(),
            knowledge='default_public_kb_v1',metric='controlled_feedback_and_behavior_v1'))
        try:
            self.evaluator=ControlledEvaluator(targets,program=cfg['feedback_program'])
            identity=content_hash(dict(targets=targets,program=cfg['feedback_program']))
            self.evaluations=EvaluationStore(self.root/'evaluation/scores.sqlite',run_id=self.owned.run_id,target_identity=identity,create=True)
            atomic_json(self.root/'config.json',cfg);atomic_json(self.root/'study.json',self.study)
            self.study_sha256=sha(self.root/'study.json');(self.root/'study.json').chmod(0o444)
            atomic_json(self.root/'evaluation/targets.json',dict(source='independent_controlled_simulation',targets=targets,program=cfg['feedback_program'],identity=identity))
            (self.root/'evaluation/targets.json').chmod(0o444)
            self.session,self.ledger,self.cache=self.session_builder(self.root,self.owned,cfg,create=True,fault=self.fault)
            self.store=ExecutionStore(self.root/'execution.sqlite',run_id=self.owned.run_id,identity_hash=self.owned.identity_hash,create=True)
            self.executor=ExecutionService();self.frame=0;self.episode=0;self.offset=0;self.held=None
            self.env=self._environment();self.worker=self.worker_type(self.root,self.owned,cfg,fault_spec=worker_fault)
            if arm in ('fixed_profile','full_history_direct'):install_control(self.session,arm)
            if arm=='respond_pattern_plus_transparent':install_pattern_policy(self.session,lambda:self.env.observation())
            original=self.evaluator.feedback
            def feedback(**kwargs):
                episode=int(kwargs['decision_id'].split(':')[1])
                return original(**kwargs) if episode<3 and kwargs['query_index'] in FEEDBACK_QUERY_INDICES else None
            self.evaluator.feedback=feedback
        except BaseException:self.close();raise

    def summary(self,status):
        result=super().summary(status)
        result.update(schema_version=VERSION+':summary',formal_result_eligibility='DEVELOPMENT_ONLY',
            scope='Actual SDK G6 development path; controlled simulation, not G7, human feedback or scientific support')
        return result
