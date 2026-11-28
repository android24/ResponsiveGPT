"""The only preference writer: source validation, bounded proposals and one transaction."""
import json
import math
from pathlib import Path
from ..domain.feedback import FeedbackEvent
from ..domain.preference_state import (
    SCHEMA_VERSION, PARAMETERS, PreferenceState, canonical, content_hash, number, identifier,
)
from ..infrastructure.atomic_io import atomic_json
from .effective_snapshot import materialize

PROPOSAL_FIELDS = {'schema_version','proposal_id','user_id','source_profile_version','source_snapshot_hash',
                   'feedback_ids','evidence_ids','update_decision','dimension','delta','expires_at_time_s','summary'}

def audit(db, user_id, action, body):
    db.execute('INSERT INTO audits(user_id,action,body) VALUES (?,?,?)',(user_id,action,canonical(body)))

class PreferenceCommitter:
    def __init__(self, store, *, protocol=None, rule=None, fault=None):
        with store.connection() as db:
            meta=dict(db.execute('SELECT key,value FROM meta'))
        stored_protocol=meta.get('learning_protocol')
        stored_rule=meta.get('update_rule')
        protocol=protocol if protocol is not None else ('frozen_evaluation' if store.read_only else stored_protocol or 'adaptation')
        rule=rule if rule is not None else stored_rule or 'risk_conditioned'
        if protocol not in ('adaptation','frozen_evaluation','online_predict_then_feedback'):
            raise ValueError('Unknown preference protocol')
        if rule not in ('transparent','risk_conditioned'):
            raise ValueError('Unknown update rule')
        self.store = store
        self.protocol = protocol
        self.rule = rule
        self.fault = fault or (lambda stage: None)
        if protocol=='frozen_evaluation':
            if not store.read_only:
                raise PermissionError('Frozen evaluation requires a read-only store')
            if stored_rule is not None and stored_rule!=rule:
                raise ValueError('Frozen view cannot change the stored update rule')
            self.token=None
        else:
            self.token=store._writer_capability()
            with store._transaction(self.token) as db:
                # Recheck under the same writer lock used by all state commits;
                # two initializers cannot pin contradictory protocols/rules.
                bound=dict(db.execute('SELECT key,value FROM meta'))
                if (bound.get('learning_protocol') not in (None,protocol)
                    or bound.get('update_rule') not in (None,rule)):
                    raise ValueError('State protocol/rule mismatch; use a new owned run')
                db.execute("INSERT OR IGNORE INTO meta VALUES ('learning_protocol',?)",(protocol,))
                db.execute("INSERT OR IGNORE INTO meta VALUES ('update_rule',?)",(rule,))

    def _write(self):
        if self.token is None:
            raise PermissionError('Frozen evaluation has no preference or user-memory write capability')
        return self.store._transaction(self.token)

    def initialize(self, user_id, *, values=None, migration=None):
        state = PreferenceState.create(user_id, values)
        with self._write() as db:
            if db.execute('SELECT 1 FROM profiles WHERE user_id=?',(user_id,)).fetchone():
                raise FileExistsError('Preference user already initialized; initialization never resets state')
            db.execute('INSERT INTO profiles(user_id,version,body,content_hash) VALUES (?,?,?,?)',
                       (user_id,0,canonical(state.values),state.content_hash))
            db.execute('INSERT INTO versions VALUES (?,?,?,?)',(user_id,0,canonical(state.values),state.content_hash))
            audit(db,user_id,'initialized',{'state':state.to_dict(),'migration':migration})
        return state

    def migrate_legacy(self, source, *, user_id):
        from ..infrastructure.profile_repo import validate_profile
        source = Path(source)
        raw = source.read_bytes()
        legacy = validate_profile(json.loads(raw))
        if legacy.get('user_id') not in (None,user_id):
            raise ValueError('Legacy profile belongs to another user')
        values = {k:v[2] for k,v in PARAMETERS.items()}
        following = legacy.get('longitudinal',{}).get('preferred_time_headway')
        if following is None:
            following = legacy.get('preferred_time_headway')
        defaulted = list(values)
        if following is not None:
            values['following_margin_s'] = following
            defaulted.remove('following_margin_s')
        import hashlib
        migration = {'adapter':'legacy_profile_import_v1','source_path':str(source.resolve()),
                     'source_sha256':hashlib.sha256(raw).hexdigest(),'defaulted_dimensions':defaulted,
                     'legacy_context':legacy,'absolute_overlays':'archived_only_not_applied'}
        return self.initialize(user_id,values=values,migration=migration)

    def record_decision(self, snapshot, *, decision_id, window_end_time_s, local_contrast_mps2=None, decision_output=None,
                        longitudinal_observation=None, controller_bias=0.):
        if not identifier(decision_id) or not number(window_end_time_s) or window_end_time_s < snapshot.source_time_s:
            raise ValueError('Invalid decision identity/window')
        if local_contrast_mps2 is not None and (not number(local_contrast_mps2) or local_contrast_mps2 < 0):
            raise ValueError('Invalid observed controller contrast')
        if decision_output is not None and not isinstance(decision_output,dict):
            raise ValueError('Decision output must be an object')
        body = {'run_id':self.store.run_id,'user_id':snapshot.user_id,'decision_id':decision_id,
                'snapshot':snapshot.to_dict(),'window_end_time_s':window_end_time_s,
                'local_contrast_mps2':local_contrast_mps2,'score_recorded_at_s':None,'decision_output':decision_output}
        if longitudinal_observation is not None:
            from .longitudinal_risk import risk_context, local_contrasts, controller
            risk=risk_context(longitudinal_observation,user_id=snapshot.user_id,
                              source_frame=longitudinal_observation.get('source_frame'),now_s=snapshot.source_time_s)
            if risk['validity'] != 'valid':
                raise ValueError('Invalid original controller observation')
            risk=controller(longitudinal_observation,snapshot.values,bias=controller_bias)['risk']
            body.update(longitudinal_observation=longitudinal_observation,controller_bias=controller_bias,
                        risk_context=risk,local_contrasts_mps2=local_contrasts(longitudinal_observation,snapshot.values,bias=controller_bias))
        with self._write() as db:
            current = self.store.load(snapshot.user_id,db)
            if current.version != snapshot.profile_version or current.content_hash != snapshot.profile_hash:
                raise ValueError('Decision snapshot no longer current')
            row=db.execute('SELECT intent_version FROM profiles WHERE user_id=?',(snapshot.user_id,)).fetchone()
            intents=[json.loads(r[0]) for r in db.execute('SELECT body FROM intents WHERE user_id=?',(snapshot.user_id,))]
            expected=materialize(current,intents,intent_version=row[0],source_time_s=snapshot.source_time_s,context_group_id=snapshot.context_group_id)
            if snapshot.effective_hash!=expected.effective_hash:
                raise ValueError('Decision snapshot composition was modified')
            previous = db.execute('SELECT body FROM decisions WHERE user_id=? AND decision_id=?',(snapshot.user_id,decision_id)).fetchone()
            if previous:
                old = json.loads(previous['body']);old['score_recorded_at_s']=None
                if old != body:
                    raise ValueError('Decision identity conflict')
                return
            db.execute('INSERT INTO decisions VALUES (?,?,?,?)',(snapshot.user_id,decision_id,canonical(body),content_hash(body)))
            audit(db,snapshot.user_id,'decision_recorded',{'decision_id':decision_id,'effective_hash':snapshot.effective_hash})

    def record_score(self, user_id, decision_id, *, scored_at_time_s):
        with self._write() as db:
            row = db.execute('SELECT body FROM decisions WHERE user_id=? AND decision_id=?',(user_id,decision_id)).fetchone()
            if row is None:
                raise ValueError('Unknown score target')
            body = json.loads(row['body'])
            if not number(scored_at_time_s) or scored_at_time_s < body['window_end_time_s']:
                raise ValueError('Score cannot precede the closed behavior window')
            if body['score_recorded_at_s'] is not None:
                return
            # This marks ordering only. External score/hidden target values are
            # never accepted by this method or exposed to the learning input.
            body['score_recorded_at_s'] = scored_at_time_s
            db.execute('UPDATE decisions SET body=?,body_hash=? WHERE user_id=? AND decision_id=?',
                       (canonical(body),content_hash(body),user_id,decision_id))
            audit(db,user_id,'score_recorded',{'decision_id':decision_id,'scored_at_time_s':scored_at_time_s})

    def _eligibility(self, db, event, user_id, now_s):
        if event.user_id != user_id:
            return 'rejected','wrong_user',None
        if event.source != 'controlled_simulation':
            return 'rejected','unsupported_source',None
        if not number(now_s) or now_s < 0 or not event.observed_at_time_s <= event.arrived_at_time_s <= now_s:
            return 'rejected','invalid_or_future_time',None
        row = db.execute('SELECT body FROM decisions WHERE user_id=? AND decision_id=?',(user_id,event.target_decision_id)).fetchone()
        if row is None:
            return 'rejected','target_unavailable',None
        target = json.loads(row['body'])
        if target['run_id'] != self.store.run_id or target['user_id'] != user_id:
            return 'rejected','wrong_target_owner',target
        if target['snapshot']['source_time_s'] > event.observed_at_time_s:
            return 'rejected','feedback_precedes_decision',target
        if event.kind == 'behavior_comparison' and target['window_end_time_s'] > event.observed_at_time_s:
            return 'rejected','behavior_window_not_ended',target
        if self.protocol == 'online_predict_then_feedback' and (
            target['score_recorded_at_s'] is None or target['score_recorded_at_s'] > now_s
        ):
            return 'received','waiting_for_score',target
        current = self.store.load(user_id,db)
        if target['snapshot']['profile_version'] != current.version:
            return 'held','held_stale_evidence',target
        if event.scope in ('environment','uncertain') or event.kind == 'environment_notice':
            return 'held','non_preference_scope',target
        if event.direction == 0:
            return 'no_change','zero_direction',target
        if event.scope == 'temporary' and now_s >= event.expires_at_time_s:
            return 'expired_not_learned','ttl_boundary',target
        if event.kind == 'behavior_comparison' and self.rule == 'risk_conditioned':
            contrast = target.get('local_contrasts_mps2',{}).get(event.dimension, target['local_contrast_mps2'])
            if contrast is None or contrast < 0.01:
                return 'held','held_uninformative',target
        return 'pending','validated',target

    def ingest(self, user_id, raw_event, *, now_s):
        # Rejecting frozen writes occurs before parsing, audit, or memory append.
        with self._write() as db:
            self.store.load(user_id,db)
            try:
                event = FeedbackEvent.parse(raw_event)
            except (ValueError,TypeError) as exc:
                # Keep the full submitted bytes/structure for diagnosis.
                audit(db,user_id,'quarantined_feedback',{'raw_json':json.dumps(raw_event,ensure_ascii=False,default=repr),'reason':str(exc)})
                return {'status':'rejected','reason':str(exc)}
            previous = db.execute('SELECT * FROM feedback WHERE user_id=? AND feedback_id=?',(user_id,event.feedback_id)).fetchone()
            if previous and previous['body_hash'] != event.content_hash:
                audit(db,user_id,'feedback_conflict',{'feedback_id':event.feedback_id,'submitted':event.to_dict()})
                return {'status':'rejected','reason':'feedback_identity_conflict'}
            if previous and previous['status'] != 'received':
                return {'status':previous['status'],'reason':previous['reason'],'consumed_version':previous['consumed_version'],'replayed':True}
            status,reason,target = self._eligibility(db,event,user_id,now_s)
            version = self.store.load(user_id,db).version
            if previous:
                db.execute('UPDATE feedback SET status=?,reason=?,validated_version=? WHERE user_id=? AND feedback_id=?',
                           (status,reason,version,user_id,event.feedback_id))
            else:
                db.execute('INSERT INTO feedback VALUES (?,?,?,?,?,?,?,?)',
                           (user_id,event.feedback_id,event.content_hash,canonical(event.to_dict()),status,reason,None,version))
            audit(db,user_id,'feedback_'+status,{'feedback_id':event.feedback_id,'reason':reason,'profile_version':version})
            if status == 'pending':
                rows = self._pending(db,user_id,event.dimension)
                for old in rows[:-32]:
                    db.execute("UPDATE feedback SET status='expired_not_learned',reason='buffer_bound' WHERE user_id=? AND feedback_id=?",(user_id,old['feedback_id']))
                    audit(db,user_id,'expired_not_learned',{'feedback_id':old['feedback_id'],'reason':'buffer_bound'})
            return {'status':status,'reason':reason,'profile_version':version}

    def _pending(self, db, user_id, dimension):
        rows = [dict(row) for row in db.execute("SELECT * FROM feedback WHERE user_id=? AND status='pending'",(user_id,))]
        rows = [r for r in rows if json.loads(r['body'])['dimension'] == dimension]
        return sorted(rows,key=lambda r:(json.loads(r['body'])['arrived_at_time_s'],r['feedback_id']))

    def _allowed(self, db, user_id, ids, now_s):
        state = self.store.load(user_id,db)
        if not ids or len(ids) != len(set(ids)):
            return None,'missing_or_repeated_evidence'
        events=[];targets=[]
        for fid in ids:
            row=db.execute('SELECT * FROM feedback WHERE user_id=? AND feedback_id=?',(user_id,fid)).fetchone()
            if row is None or row['status'] != 'pending':
                return None,'evidence_not_pending'
            event=FeedbackEvent.parse(json.loads(row['body']))
            status,reason,target=self._eligibility(db,event,user_id,now_s)
            if status != 'pending':
                return None,reason
            events.append(event);targets.append(target)
        first=events[0]
        if any((e.dimension,e.scope,e.kind)!=(first.dimension,first.scope,first.kind) for e in events):
            return None,'mixed_evidence_batch'
        if first.kind == 'explicit_preference' or self.rule == 'transparent' or first.scope == 'temporary':
            if len(events) != 1:
                return None,'single_explicit_or_transparent_evidence_required'
            g=first.direction
        else:
            pending=self._pending(db,user_id,first.dimension)
            eligible=[r for r in pending if json.loads(r['body'])['scope']=='persistent' and json.loads(r['body'])['kind']=='behavior_comparison']
            if set(ids) != {r['feedback_id'] for r in eligible}:
                return None,'incomplete_pending_batch'
            if len({e.target_decision_id for e in events})<2 or len({t['snapshot']['context_group_id'] for t in targets})<2:
                return None,'insufficient_independent_contexts'
            g=sum(e.direction for e in events)/len(events)
            if abs(g)<0.5:
                return None,'uncertain_consensus'
        delta=PARAMETERS[first.dimension][3]*g
        return {'dimension':first.dimension,'delta':delta,'scope':first.scope,
                'expires_at_time_s':first.expires_at_time_s,'source_snapshot_hash':targets[0]['snapshot']['effective_hash'],
                'source_profile_version':state.version},''

    def prepare(self, user_id, feedback_ids, *, now_s, proposal_id):
        with self.store.connection() as db:
            allowed,reason=self._allowed(db,user_id,feedback_ids,now_s)
            if allowed is None:
                return {'status':'held','reason':reason}
            if not identifier(proposal_id):
                raise ValueError('Invalid proposal identity')
            return {'schema_version':SCHEMA_VERSION,'proposal_id':proposal_id,'user_id':user_id,
                    'source_profile_version':allowed['source_profile_version'],'source_snapshot_hash':allowed['source_snapshot_hash'],
                    'feedback_ids':list(feedback_ids),'evidence_ids':list(feedback_ids),
                    'update_decision':'temporary_override' if allowed['scope']=='temporary' else 'propose_persistent_update',
                    'dimension':allowed['dimension'],'delta':allowed['delta'],'expires_at_time_s':allowed['expires_at_time_s'],
                    'summary':'Rule-derived allowable proposal; proposer approval still required.'}

    def commit(self, user_id, proposal, *, now_s, expected_snapshot=None):
        with self._write() as db:
            state=self.store.load(user_id,db)
            if not isinstance(proposal,dict) or set(proposal)!=PROPOSAL_FIELDS:
                return {'status':'rejected','reason':'invalid_proposal_fields'}
            if (proposal['schema_version']!=SCHEMA_VERSION or proposal['user_id']!=user_id
                or not identifier(proposal['proposal_id']) or type(proposal['source_profile_version']) is not int
                or not isinstance(proposal['summary'],str) or len(proposal['summary'])>600
                or not number(proposal['delta']) or not isinstance(proposal['feedback_ids'],list)
                or not isinstance(proposal['evidence_ids'],list)
                or any(not identifier(x) for x in proposal['feedback_ids']+proposal['evidence_ids'])):
                return {'status':'rejected','reason':'invalid_proposal_identity_or_types'}
            body_hash=content_hash(proposal)
            previous=db.execute('SELECT * FROM proposals WHERE user_id=? AND proposal_id=?',(user_id,proposal['proposal_id'])).fetchone()
            if previous:
                if previous['body_hash']!=body_hash:
                    return {'status':'rejected','reason':'proposal_identity_conflict'}
                return {**json.loads(previous['result']),'replayed':True}
            if expected_snapshot is not None:
                row=db.execute('SELECT intent_version FROM profiles WHERE user_id=?',(user_id,)).fetchone()
                intents=[json.loads(r[0]) for r in db.execute('SELECT body FROM intents WHERE user_id=?',(user_id,))]
                actual=materialize(state,intents,intent_version=row[0],source_time_s=now_s,
                                   context_group_id=expected_snapshot.context_group_id)
                if actual.effective_hash!=expected_snapshot.effective_hash:
                    return {'status':'stale_proposal','reason':'effective_state_changed_before_commit'}
            if proposal['source_profile_version']!=state.version:
                audit(db,user_id,'stale_proposal',{'proposal':proposal,'current_version':state.version})
                return {'status':'stale_proposal','reason':'expected_version_mismatch'}
            if proposal['update_decision'] in ('hold','uncertain'):
                if proposal['delta']!=0:
                    return {'status':'rejected','reason':'hold_must_have_zero_delta'}
                allowed,reason=self._allowed(db,user_id,proposal['feedback_ids'],now_s)
                if allowed is None or proposal['source_snapshot_hash']!=allowed['source_snapshot_hash'] or set(proposal['feedback_ids'])!=set(proposal['evidence_ids']):
                    return {'status':'rejected','reason':reason or 'invented_hold_reference'}
                audit(db,user_id,'proposal_held',proposal)
                return {'status':'held','reason':proposal['update_decision']}
            allowed,reason=self._allowed(db,user_id,proposal['feedback_ids'],now_s)
            if allowed is None:
                audit(db,user_id,'proposal_rejected',{'proposal':proposal,'reason':reason})
                return {'status':'rejected','reason':reason}
            expected_action='temporary_override' if allowed['scope']=='temporary' else 'propose_persistent_update'
            if (set(proposal['evidence_ids'])!=set(proposal['feedback_ids'])
                or len(proposal['evidence_ids'])!=len(set(proposal['evidence_ids']))
                or proposal['update_decision']!=expected_action
                or proposal['dimension']!=allowed['dimension']
                or proposal['source_snapshot_hash']!=allowed['source_snapshot_hash']
                or not math.isclose(proposal['delta'],allowed['delta'],rel_tol=0,abs_tol=1e-12)
                or proposal['expires_at_time_s']!=allowed['expires_at_time_s']):
                audit(db,user_id,'proposal_rejected',{'proposal':proposal,'reason':'proposal_disagrees_with_evidence'})
                return {'status':'rejected','reason':'proposal_disagrees_with_evidence'}
            self.fault('before_update')
            version=state.version;changed=False
            if allowed['scope']=='temporary':
                event=FeedbackEvent.parse(json.loads(db.execute('SELECT body FROM feedback WHERE user_id=? AND feedback_id=?',(user_id,proposal['feedback_ids'][0])).fetchone()['body']))
                old=db.execute('SELECT body FROM intents WHERE user_id=? AND dimension=?',(user_id,allowed['dimension'])).fetchone()
                previous_intent=json.loads(old['body']) if old else None
                if previous_intent is None or (event.arrived_at_time_s,event.feedback_id)>(previous_intent['start_time_s'],previous_intent['feedback_id']):
                    intent={'user_id':user_id,'dimension':event.dimension,'feedback_id':event.feedback_id,'delta':allowed['delta'],
                            'start_time_s':event.arrived_at_time_s,'expires_at_time_s':event.expires_at_time_s}
                    db.execute('INSERT OR REPLACE INTO intents VALUES (?,?,?)',(user_id,event.dimension,canonical(intent)))
                    db.execute('UPDATE profiles SET intent_version=intent_version+1 WHERE user_id=?',(user_id,));changed=True
            else:
                values=state.values;key=allowed['dimension'];low,high,_,_=PARAMETERS[key]
                values[key]=min(high,max(low,values[key]+allowed['delta']))
                changed=values!=state.values
                if changed:
                    version+=1;new=PreferenceState.create(user_id,values,version)
                    db.execute('UPDATE profiles SET version=?,body=?,content_hash=? WHERE user_id=? AND version=?',
                               (version,canonical(new.values),new.content_hash,user_id,state.version))
                    db.execute('INSERT INTO versions VALUES (?,?,?,?)',(user_id,version,canonical(new.values),new.content_hash))
            self.fault('after_profile')
            for fid in proposal['feedback_ids']:
                db.execute("UPDATE feedback SET status='committed',reason=?,consumed_version=? WHERE user_id=? AND feedback_id=?",
                           ('applied' if changed else 'bounded_no_change',version,user_id,fid))
            if allowed['scope']=='persistent' and changed:
                db.execute("UPDATE feedback SET status='held',reason='held_stale_evidence' WHERE user_id=? AND status='pending'",(user_id,))
            self.fault('after_feedback')
            result={'status':'committed' if changed else 'no_change','profile_version':version,'feedback_ids':proposal['feedback_ids'],
                    'persistent_changed':changed and allowed['scope']=='persistent','scope':allowed['scope']}
            audit(db,user_id,'proposal_committed',{'proposal':proposal,'result':result})
            db.execute('INSERT INTO proposals VALUES (?,?,?,?)',(user_id,proposal['proposal_id'],body_hash,canonical(result)))
            self.fault('after_audit');self.fault('before_commit')
        self.fault('after_commit')
        return result

    def snapshot(self, user_id, *, now_s, context_group_id, scene_defaults=None):
        with self.store.connection() as db:
            state=self.store.load(user_id,db)
            version=db.execute('SELECT intent_version FROM profiles WHERE user_id=?',(user_id,)).fetchone()[0]
            intents=[json.loads(r[0]) for r in db.execute('SELECT body FROM intents WHERE user_id=?',(user_id,))]
            return materialize(state,intents,intent_version=version,source_time_s=now_s,
                               context_group_id=context_group_id,scene_defaults=scene_defaults)

    def expire(self, user_id, *, now_s, revoke_feedback_id=None):
        if not number(now_s) or now_s<0:
            raise ValueError('Invalid intent clock')
        with self._write() as db:
            self.store.load(user_id,db)
            removed=[]
            for row in db.execute('SELECT dimension,body FROM intents WHERE user_id=?',(user_id,)).fetchall():
                intent=json.loads(row['body'])
                if now_s>=intent['expires_at_time_s'] or revoke_feedback_id==intent['feedback_id']:
                    db.execute('DELETE FROM intents WHERE user_id=? AND dimension=?',(user_id,row['dimension']))
                    reason='revoked' if revoke_feedback_id==intent['feedback_id'] else 'expired'
                    db.execute('UPDATE feedback SET status=?,reason=? WHERE user_id=? AND feedback_id=?',
                               (reason,reason,user_id,intent['feedback_id']))
                    audit(db,user_id,'intent_'+reason,intent);removed.append(intent['feedback_id'])
            if removed:
                db.execute('UPDATE profiles SET intent_version=intent_version+1 WHERE user_id=?',(user_id,))
            return removed

    def export_json(self, user_id, target):
        state=self.store.load(user_id)
        try:
            target=Path(target)
            if target.exists():
                raise FileExistsError('Export requires a new path; original imports remain read-only')
            atomic_json(target,state.to_dict())
            return {'status':'exported','profile_version':state.version}
        except (OSError,ValueError) as exc:
            return {'status':'export_failed','profile_version':state.version,'reason':str(exc)}
