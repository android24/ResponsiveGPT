"""Read-only, private state-store retrieval; never indexes the public KB.

IDs prove provenance/existence only, not semantic relevance or a legal citation.
Raw text and evaluator targets are deliberately absent from model memory views.
"""
import json
from ..domain.feedback import FeedbackEvent
from ..domain.preference_state import content_hash, number

VERSION = 'private_feedback_memory_v1'


def validate_memory_view(view, snapshot):
    if (not isinstance(view, dict) or set(view) != {'schema_version','user_id','snapshot_hash','learnable','items'}
            or view['schema_version'] != VERSION or view['user_id'] != snapshot.user_id
            or view['snapshot_hash'] != snapshot.effective_hash or view['learnable'] is not False
            or not isinstance(view['items'], list) or len(view['items']) > 4):
        raise ValueError('Invalid or foreign private memory view')
    seen = set()
    for item in view['items']:
        if (set(item) != {'memory_id','feedback_id','source_event_hash','target_decision_id','target_snapshot_hash',
                         'arrived_at_time_s','scope','dimension','direction','status','expires_at_time_s'}
                or item['memory_id'] != 'private:'+item['feedback_id'] or item['memory_id'] in seen
                or not number(item['arrived_at_time_s']) or not 0 <= item['arrived_at_time_s'] <= snapshot.source_time_s
                or item['status'] not in ('pending','committed')
                or (item['expires_at_time_s'] is not None and snapshot.source_time_s >= item['expires_at_time_s'])):
            raise ValueError('Invalid, future, expired or repeated private memory')
        seen.add(item['memory_id'])


class FeedbackMemory:
    def __init__(self, store):
        # No capability is acquired, even in adaptation sessions.
        self.store = store

    def query(self, snapshot):
        view = dict(schema_version=VERSION, user_id=snapshot.user_id,
                    snapshot_hash=snapshot.effective_hash, learnable=False, items=[])
        with self.store.connection() as db:
            state = self.store.load(snapshot.user_id, db)
            if state.version != snapshot.profile_version or state.content_hash != snapshot.profile_hash:
                raise ValueError('Stale memory snapshot')
            rows = db.execute('''SELECT f.*, d.body AS target_body, d.body_hash AS target_hash
                FROM feedback f JOIN decisions d ON f.user_id=d.user_id
                AND json_extract(f.body,'$.target_decision_id')=d.decision_id
                WHERE f.user_id=? AND f.status IN ('pending','committed')
                AND (f.validated_version=? OR f.consumed_version=?)
                ORDER BY json_extract(f.body,'$.arrived_at_time_s') DESC, f.feedback_id LIMIT 64''',
                (snapshot.user_id, snapshot.profile_version, snapshot.profile_version))
            for row in rows:
                event = FeedbackEvent.parse(json.loads(row['body']))
                target = json.loads(row['target_body'])
                if (event.content_hash != row['body_hash'] or content_hash(target) != row['target_hash']
                        or event.user_id != snapshot.user_id or target['user_id'] != snapshot.user_id
                        or target['run_id'] != self.store.run_id
                        or not target['snapshot']['source_time_s'] <= event.observed_at_time_s <= event.arrived_at_time_s <= snapshot.source_time_s
                        or event.scope not in ('persistent','temporary')
                        or event.expires_at_time_s is not None and snapshot.source_time_s >= event.expires_at_time_s
                        or row['status'] == 'pending' and target['snapshot']['profile_version'] != snapshot.profile_version
                        or row['status'] == 'committed' and row['consumed_version'] != snapshot.profile_version):
                    continue
                view['items'].append(dict(memory_id='private:'+event.feedback_id, feedback_id=event.feedback_id,
                    source_event_hash=event.content_hash, target_decision_id=event.target_decision_id,
                    target_snapshot_hash=target['snapshot']['effective_hash'], arrived_at_time_s=event.arrived_at_time_s,
                    scope=event.scope, dimension=event.dimension, direction=event.direction, status=row['status'],
                    expires_at_time_s=event.expires_at_time_s))
                if len(view['items']) == 4:
                    break
        validate_memory_view(view, snapshot)
        return view
