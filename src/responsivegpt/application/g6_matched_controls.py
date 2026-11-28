"""G6-only matched controls over the accepted, unmodified execution route.

These are development adapters, not an alternative production runner. The full
arm uses the original session. All arms retain the same fast/risk-planning/RAG
ports, bounded controller, feedback source and source-clock ordering. Synthetic
transport runs establish engineering feasibility only.
"""
import json
from functools import wraps
from pathlib import Path

from ..domain.feedback import FeedbackEvent
from ..domain.preference_state import content_hash
from ..infrastructure.atomic_io import atomic_json
from .execution_runner import ExecutionRunner
from .execution_config import execution_config
from .preference_session import transparent_proposer

VERSION = 'g6_matched_controls_development_v1'
ARMS = ('fixed_profile', 'full_history_direct', 'transparent_update', 'full')
# Four predeclared opportunities per complete 60-second episode. Query 0 closes
# at 3 seconds; the others at 15, 27 and 39 seconds. Never resample a failed slot.
FEEDBACK_QUERY_INDICES = (0, 12, 24, 36)


def full_feedback_history(store, snapshot):
    """All arrived, provenance-checked feedback; no evaluator/database capability.

    Retain stale/consumed/expired historical records as history, with their status
    and applicability explicitly marked. Re-reading them grants no update vote.
    Do not truncate to the production four-item memory. A context/budget failure
    must stop a run rather than silently shortening this comparator's input.
    """
    items = []
    with store.connection() as db:
        state = store.load(snapshot.user_id, db)
        if state.version != snapshot.profile_version or state.content_hash != snapshot.profile_hash:
            raise ValueError('History requires the current owned snapshot')
        rows = db.execute('''SELECT f.*, d.body AS target_body, d.body_hash AS target_hash
            FROM feedback f JOIN decisions d ON f.user_id=d.user_id
            AND json_extract(f.body,'$.target_decision_id')=d.decision_id
            WHERE f.user_id=? ORDER BY json_extract(f.body,'$.arrived_at_time_s'), f.feedback_id''',
            (snapshot.user_id,))
        for row in rows:
            event = FeedbackEvent.parse(json.loads(row['body']))
            target = json.loads(row['target_body'])
            if (event.content_hash != row['body_hash'] or content_hash(target) != row['target_hash']
                    or event.user_id != snapshot.user_id or target['user_id'] != snapshot.user_id
                    or target['run_id'] != store.run_id):
                raise ValueError('History provenance mismatch')
            if not (target['snapshot']['source_time_s'] <= event.observed_at_time_s
                    <= event.arrived_at_time_s <= snapshot.source_time_s):
                continue
            # A quarantined/rejected/unsupported event is not preference evidence.
            if (row['status'] not in ('pending', 'committed', 'expired_not_learned', 'no_change')
                    and not (row['status'] == 'held' and row['reason'] in
                             ('held_stale_evidence', 'held_uninformative', 'non_preference_scope'))):
                continue
            expired = event.expires_at_time_s is not None and snapshot.source_time_s >= event.expires_at_time_s
            items.append(dict(feedback={k: v for k, v in event.to_dict().items() if k != 'raw_text'},
                event_sha256=event.content_hash, status=row['status'], reason=row['reason'],
                currently_pending=row['status'] == 'pending' and not expired
                    and target['snapshot']['profile_version'] == snapshot.profile_version,
                historical_only=True, original_snapshot=target['snapshot'],
                original_observation=target.get('longitudinal_observation'),
                original_risk=target.get('risk_context')))
    return dict(schema_version=VERSION + ':complete_history', user_id=snapshot.user_id,
                snapshot_hash=snapshot.effective_hash, source_time_s=snapshot.source_time_s,
                items=items, item_count=len(items), truncated=False,
                instruction='Historical evidence is read only, never a new vote or a current temporary intent. '
                    'Only the current evidence-bound proposal can be committed; safety limits remain fixed.')


def install_control(session, arm):
    """Install study-local adapters without changing accepted production methods."""
    if arm not in ARMS:
        raise ValueError('Unknown G6 arm')
    if arm == 'full':
        return
    if session.committer.rule != 'transparent':
        raise ValueError('Control arms require the declared transparent writer')
    if arm in ('fixed_profile', 'transparent_update'):
        session._queue_pending_feedback = lambda snapshot: dict(status='held', reason=arm)

        def submit(user_id, event, *, now_s, context_group_id):
            if arm == 'fixed_profile':
                return session.committer.ingest(user_id, event, now_s=now_s)
            return session.submit_feedback(user_id, event, now_s=now_s, proposer=transparent_proposer)

        session.submit_queued_feedback = submit
    if arm == 'full_history_direct':
        # Strong task adaptation: this comparator also has the transparent
        # three-parameter writer, not just the residual [-1,1] action bias.
        # It receives complete history in BOTH direct update and fast prompts.
        original_enqueue = session.slow_tasks.enqueue

        @wraps(original_enqueue)
        def enqueue(*, task_id, kind, snapshot, payload, cache_context):
            if kind == 'preference':
                payload = dict(payload, complete_feedback_history=full_feedback_history(session.committer.store, snapshot))
            return original_enqueue(task_id=task_id, kind=kind, snapshot=snapshot,
                                    payload=payload, cache_context=cache_context)

        session.slow_tasks.enqueue = enqueue
        original_step = session.reactive.step

        @wraps(original_step)
        def step(scene, driver_type, feedback, **kwargs):
            snapshot = kwargs['effective_snapshot']
            history = full_feedback_history(session.committer.store, snapshot)
            extra = '\n[Complete Controlled Feedback History; no truncation]\n' + json.dumps(history, sort_keys=True)
            # The ordinary feedback-string port is deliberately capped at 500
            # characters. Inject AFTER that formatter, at the actual model port,
            # and before the final output contract. Do not call a truncated
            # prompt "full history". The model belongs to this fast process only.
            model = session.reactive.llm
            complete = model.complete_json

            def with_history(system, user):
                marker = '\n[Control Output Contract]\n'
                if user.count(marker) != 1:
                    raise ValueError('Full-history comparator requires the explicit final control contract')
                prefix, contract = user.split(marker)
                return complete(system, prefix + extra + marker + contract)

            model.complete_json = with_history
            try:
                return original_step(scene, driver_type, feedback, **kwargs)
            finally:
                model.complete_json = complete

        session.reactive.step = step


class MatchedDevelopmentRunner(ExecutionRunner):
    """Finite zero-API feasibility route; deliberately cannot launch paid runs.

    Paid matched runs need a separately reviewed authorization that covers more
    than one context. The existing <=300-frame pilot scope is not expanded here.
    """
    def __init__(self, root, config, targets, *, arm, resume=False):
        if arm not in ARMS:
            raise ValueError('Unknown G6 arm')
        expected_rule = 'risk_conditioned' if arm == 'full' else 'transparent'
        expected_mode = 'structured' if arm == 'full' else 'direct'
        cfg = execution_config(**config)
        if (cfg['inference_mode'] != 'offline_contract' or cfg['protocol'] != 'online_predict_then_feedback'
                or cfg['update_rule'] != expected_rule or cfg['reasoning_mode'] != expected_mode):
            raise PermissionError('G6 feasibility config/arm mismatch; no cloud inference is authorized')
        if len(cfg['users']) != 1 or cfg['max_frames'] != 600 or cfg['programs'] != ['constant', 'brake_recover']:
            raise ValueError('This feasibility version binds one subject and two complete contexts')
        binding = dict(version=VERSION, arm=arm, feedback_query_indices=list(FEEDBACK_QUERY_INDICES),
                       max_feedback_opportunities=8, execution_config_sha256=content_hash(cfg))
        path = Path(root) / 'g6-study-binding.json'
        # Check before opening any run-owned writable handles on resume.
        if resume and (not path.is_file() or json.loads(path.read_text()) != binding):
            raise PermissionError('G6 study/arm identity changed; do not resume')
        super().__init__(root, cfg, targets, resume=resume)
        try:
            if not resume:
                atomic_json(path, binding)
            install_control(self.session, arm)
            original_feedback = self.evaluator.feedback

            def feedback(**kwargs):
                episode = int(kwargs['decision_id'].split(':')[1])
                if episode >= 2 or kwargs['query_index'] not in FEEDBACK_QUERY_INDICES:
                    return None
                return original_feedback(**kwargs)

            self.evaluator.feedback = feedback
        except BaseException:
            self.close()
            raise
