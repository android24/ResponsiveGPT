"""Cloud counterpart of the sealed 600→300 study, using the same frame loop."""
from copy import deepcopy
from functools import partial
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

def public_study(cfg, slot):
    ev=deepcopy(slot['evaluation_initial'])
    return dict(version=VERSION,arm=slot['arm'],protocol='online_adaptation_then_frozen_evaluation',
            phases=[dict(name='adaptation',source_frames=[0,ADAPT_FRAMES],episode_ids=['episode:0','episode:1'],learning=True,
                         context_groups=[context_group_id(p,cfg['initial']) for p in cfg['programs'][:2]]),
                    dict(name='frozen_evaluation',source_frames=[ADAPT_FRAMES,TOTAL_FRAMES],episode_ids=['episode:2'],learning=False,
                         context_groups=[context_group_id('pulse',ev)])],evaluation_initial=ev,
            feedback_query_indices=list(FEEDBACK_QUERY_INDICES),adaptation_feedback_limit=8,
            evaluation_feedback='four opportunities scored then withheld, never ingested',
            collision_rule='stop at first collision; never advance/reset to manufacture complete phases',
            budget='one owned request ledger and immutable total limit across both phases',resume=False)


def study_identity(cfg, study):
    return dict(config=cfg,study=study,source=source_identity(),
                knowledge='default_public_kb_v1',metric='controlled_feedback_and_behavior_v1')


def new_study_owner(root, cfg, study):
    return RunDirectory(root, mode='create', identity=study_identity(cfg, study))


class CloudDevelopmentRunner(StagedDevelopmentRunner):
    session_builder=staticmethod(build_session)
    worker_type=G6SlowProcess

    @staticmethod
    def _open_evaluation(owned, program, targets):
        evaluator = ControlledEvaluator(targets, program=program)
        identity = content_hash(dict(targets=targets, program=program))
        scores = EvaluationStore(owned.path/'evaluation/scores.sqlite', run_id=owned.run_id,
                                 target_identity=identity, create=True)
        return evaluator, scores

    @classmethod
    def open_disclosed_evaluation(cls, owned, config, targets, receipt, *, probe=None):
        """Evaluator-only entry; it cannot create a session, worker or dispatch permit."""
        from scripts.g6_dev05_evaluator_owner import consume
        cfg, goals = deepcopy(config), deepcopy(targets)
        consume(cls, owned, cfg, goals, receipt, probe=probe)
        return cls._open_evaluation(owned, cfg['feedback_program'], goals)

    def validated_slot(self,root,cfg,targets):
        plan,slot=validate_config(cfg,root)
        # Separate evaluation input is hash-bound before clients or owned files.
        target_path=Path(cfg['g6_binding']['plan_path']).parent/plan['targets']
        declared=__import__('json').loads(target_path.read_text())['targets_by_unit'][slot['unit_id']]
        if targets!=declared:raise PermissionError('Hidden development evaluation inputs drift')
        return slot

    def __init__(self,root,config,targets,*,resume=False,fault=None,worker_fault=None,staged_probe=None):
        if resume:raise PermissionError('G6 cloud study is single use, including known/unknown interrupted responses')
        cfg=deepcopy(config)
        self._borrowed=staged_probe is not None
        if staged_probe is None:
            slot=self.validated_slot(root,cfg,targets)
        else:
            from scripts.g6_dev05_sdk_supervisor import DisclosedStage
            if type(staged_probe) is not DisclosedStage:
                raise PermissionError('Expected a signed disconnected full-arm stage')
            slot,worker,opened=staged_probe.bind(type(self),Path(root),cfg,targets)
            self.session_builder=partial(build_session,sdk_release=staged_probe.access)
            self.worker_type=partial(worker,sdk_release=staged_probe.access)
        arm=slot['arm']
        self.root=Path(root);self.config=cfg;self.arm=arm
        self.study=public_study(cfg,slot)
        self._study_body_hash=content_hash(self.study);self._config_body_hash=content_hash(cfg)
        self.fault=fault or (lambda _:None);self.worker=None;self.ledger=None
        self.phase='adaptation';self.freeze_capsule=None;self.frozen_checks=0
        self.owned=staged_probe.owned if self._borrowed else new_study_owner(root,cfg,self.study)
        try:
            self.evaluator,self.evaluations=(opened if self._borrowed else
                    self._open_evaluation(self.owned,cfg['feedback_program'],targets))
            identity=self.evaluations.owner['target_identity']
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
        if self._borrowed:
            result.update(formal_result_eligibility='ENGINEERING_ONLY',research_units=0,external_model_requests=0,
                          scope='Disclosed synthetic study arm, disconnected SDK peers')
        return result

    def close(self):
        # The staging process keeps the lock through score export and verification.
        if getattr(self,'_borrowed',False):
            self.owned=None
        super().close()
