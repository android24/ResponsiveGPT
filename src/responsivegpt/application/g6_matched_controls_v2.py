"""G6 v2 controls: identical slow collection boundary, disclosed strong neighbor."""
import json
from pathlib import Path
from .execution_config import execution_config
from .execution_runner import ExecutionRunner
from .g6_matched_controls import install_control, FEEDBACK_QUERY_INDICES
from .pattern_preference_baseline import install_pattern_policy
from ..domain.preference_state import content_hash
from ..infrastructure.atomic_io import atomic_json, append_json_record
from ..infrastructure.request_ledger import RequestUnresolved

VERSION = 'g6_matched_clock_controls_v2'
ARMS = ('fixed_profile','full_history_direct','transparent_update','respond_pattern_plus_transparent','full')


class MatchedDevelopmentRunnerV2(ExecutionRunner):
    def __init__(self,root,config,targets,*,arm,resume=False):
        if resume:
            # A policy selecting a memory candidate after native inference needs
            # its own paid-response-to-candidate recovery proof. Do not inherit
            # the production native-response replay claim for this new adapter.
            raise PermissionError('G6 v2 has no validated candidate-selection resume; preserve the owned run without opening it')
        if arm not in ARMS:
            raise ValueError('Unknown v2 matched control')
        self.arm=arm
        cfg=execution_config(**config)
        if (cfg['inference_mode'] != 'offline_contract' or cfg['protocol'] != 'online_predict_then_feedback'
                or cfg['update_rule'] != ('risk_conditioned' if arm=='full' else 'transparent')
                or cfg['reasoning_mode'] != ('structured' if arm=='full' else 'direct')):
            raise PermissionError('Explicit zero-API matched v2 config required')
        if cfg['max_frames']!=600 or len(cfg['users'])!=1 or cfg['programs']!=['constant','brake_recover']:
            raise ValueError('Version v2 binds one subject, two complete contexts and eight opportunities')
        binding=dict(version=VERSION,arm=arm,config_sha256=content_hash(cfg),
            feedback_query_indices=list(FEEDBACK_QUERY_INDICES),max_feedback_opportunities=8,
            collection_clock='original next fast decision boundary for all adaptive arms')
        path=Path(root)/'g6-study-binding.json'
        if resume and (not path.is_file() or json.loads(path.read_text())!=binding):
            raise PermissionError('G6 v2 study identity changed before resume')
        super().__init__(root,cfg,targets,resume=resume)
        try:
            if not resume:atomic_json(path,binding)
            if arm in ('fixed_profile','full_history_direct'):
                install_control(self.session,arm)
            # Transparent and augmented-neighbor arms keep the original inbox
            # enqueue/observe/collect path. Only pure deterministic approval is
            # substituted for a model call; risk planning still uses the worker.
            if arm=='respond_pattern_plus_transparent':
                install_pattern_policy(self.session,lambda:self.env.observation())
            original=self.evaluator.feedback
            def feedback(**kwargs):
                episode=int(kwargs['decision_id'].split(':')[1])
                return original(**kwargs) if episode<2 and kwargs['query_index'] in FEEDBACK_QUERY_INDICES else None
            self.evaluator.feedback=feedback
        except BaseException:
            self.close();raise

    def _postwork(self,task_id):
        if task_id and self.arm in ('transparent_update','respond_pattern_plus_transparent'):
            row=self.session.slow_tasks.get(task_id)
            if row['kind']=='preference':
                if row['status'] in ('dispatched','unresolved'):
                    raise RequestUnresolved('Local approval outcome needs explicit reconciliation; no redispatch')
                def approve(body):
                    task=body['payload']
                    response=dict(schema_version='preference_reasoning_v1',task_id=task['task_id'],
                        input_sha256=content_hash(task),conclusions=task['required_conclusions'],proposal=task['permitted_proposal'])
                    append_json_record(self.root/'g6-local-approvals.jsonl',dict(task_id=task_id,
                        source='deterministic_transparent_approval_not_LLM',input_sha256=content_hash(task),
                        response_sha256=content_hash(response),source_time_s=task['snapshot']['source_time_s']))
                    return response
                result=self.session.slow_tasks.execute(task_id,approve)
                if result['status']=='failed':
                    raise RuntimeError('Pure transparent approval failed; preserve task, do not fall back to a model')
                self.fault('after_slow_response');return
        return super()._postwork(task_id)
