"""Persist an external evaluation before enabling online feedback learning.

Evaluation receives the original completed decision, without feedback text or
new state. Only the ordering mark enters the preference database. The score
journal is an evaluation artifact, never a learner/retriever input.
"""
import json
import fcntl
from pathlib import Path
from ..domain.preference_state import canonical, content_hash, number, identifier
from ..infrastructure.atomic_io import append_json_record, atomic_json

class OnlineFeedbackProtocol:
    def __init__(self, session, evaluator, *, score_log):
        if session.committer.protocol != 'online_predict_then_feedback' or session.committer.token is None:
            raise PermissionError('Online scoring requires the explicitly named online protocol')
        self.session=session
        self.evaluator=evaluator
        self.score_log=Path(score_log)
        self.score_log.parent.mkdir(parents=True,exist_ok=True)
        owner=self.score_log.with_suffix(self.score_log.suffix+'.owner.json')
        identity={'schema_version':'online_score_journal_v1','run_id':session.committer.store.run_id}
        if owner.exists():
            if json.loads(owner.read_text())!=identity:
                raise ValueError('Evaluation journal owner mismatch')
        else:
            if self.score_log.exists():
                raise ValueError('Existing score log has no verified owner')
            atomic_json(owner,identity)

    def score_then_submit(self, user_id, decision_id, event, *, now_s, proposer=None):
        with self.score_log.with_suffix(self.score_log.suffix+'.lock').open('a') as lock:
            fcntl.flock(lock.fileno(),fcntl.LOCK_EX)
            try:
                return self._score_then_submit(user_id,decision_id,event,now_s=now_s,proposer=proposer)
            finally:
                fcntl.flock(lock.fileno(),fcntl.LOCK_UN)

    def _score_then_submit(self, user_id, decision_id, event, *, now_s, proposer=None):
        store=self.session.committer.store
        with store.connection() as db:
            row=db.execute('SELECT body,body_hash FROM decisions WHERE user_id=? AND decision_id=?',(user_id,decision_id)).fetchone()
            if row is None:
                raise ValueError('Unknown evaluation decision')
            target=json.loads(row['body'])
            if content_hash(target)!=row['body_hash']:
                raise ValueError('Corrupt evaluation decision')
        if not number(now_s) or now_s < target['window_end_time_s']:
            raise ValueError('Evaluation window is not complete')
        if not isinstance(event,dict) or event.get('target_decision_id')!=decision_id or event.get('user_id')!=user_id:
            raise ValueError('Feedback does not match the scored target')
        receipt=None
        if self.score_log.exists():
            with self.score_log.open() as stream:
                for line in stream:
                    saved=json.loads(line)
                    digest=saved.pop('receipt_sha256')
                    if content_hash(saved)!=digest:
                        raise ValueError('Corrupt score receipt')
                    if (saved['user_id'],saved['decision_id'])==(user_id,decision_id):
                        if receipt is not None or saved['source_snapshot_hash']!=target['snapshot']['effective_hash']:
                            raise ValueError('Conflicting score receipts')
                        if (saved['run_id']!=store.run_id or not number(saved['scored_at_time_s'])
                            or not target['window_end_time_s']<=saved['scored_at_time_s']<=now_s):
                            raise ValueError('Score receipt run/time mismatch')
                        if (set(saved['score'])!={'metric_version','value'} or not identifier(saved['score']['metric_version'])
                            or not number(saved['score']['value'])):
                            raise ValueError('Invalid saved score')
                        receipt=saved
        if receipt is None:
            # Copy only original visible output/snapshot. The external callback
            # owns its independent target; that target is not an argument here.
            public={'decision_id':decision_id,'user_id':user_id,'snapshot':target['snapshot'],
                    'decision':target['decision_output']}
            try:
                score=self.evaluator(json.loads(canonical(public)))
                if (not isinstance(score,dict) or set(score)!={'metric_version','value'}
                    or not identifier(score['metric_version']) or not number(score['value'])):
                    raise ValueError('Invalid external score')
            except Exception as exc:
                append_json_record(self.score_log.with_suffix('.failures.jsonl'),
                                   {'user_id':user_id,'decision_id':decision_id,'error_type':type(exc).__name__,'reason':str(exc)})
                raise
            receipt={'user_id':user_id,'decision_id':decision_id,'run_id':store.run_id,
                     'source_snapshot_hash':target['snapshot']['effective_hash'],
                     'scored_at_time_s':now_s,'score':score}
            append_json_record(self.score_log,{**receipt,'receipt_sha256':content_hash(receipt)})
        # A crash after journal append can reuse that immutable score. No second
        # evaluation or preference update is required on replay.
        self.session.committer.record_score(user_id,decision_id,scored_at_time_s=receipt['scored_at_time_s'])
        return self.session.submit_feedback(user_id,event,now_s=now_s,proposer=proposer)
