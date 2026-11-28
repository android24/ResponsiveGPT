from copy import deepcopy
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from responsivegpt.domain.feedback import FeedbackEvent,legacy_feedback
from responsivegpt.application.preference_committer import PreferenceCommitter
from responsivegpt.infrastructure.state_store import StateStore
from tests.preference_fixture import create,target,event,apply,retain

class FeedbackLifecycleTests(unittest.TestCase):
    def test_schema_strict_types_scope_expiry_and_hidden_target_fields(self):
        valid=event()
        for change in ({'direction':True},{'direction':'1'},{'dimension':None},{'scope':None},
                       {'hidden_target':22},{'schema_version':'v99'},{'arrived_at_time_s':float('nan')},
                       {'expires_at_time_s':10},{'user_id':''},{'scope':'temporary','expires_at_time_s':None}):
            with self.subTest(change=change):
                with self.assertRaises((ValueError,TypeError)):FeedbackEvent.parse({**valid,**change})
        self.assertEqual(valid,FeedbackEvent.parse(valid).to_dict())

    def test_raw_negated_positive_negative_and_ambiguous_text_has_no_learning_authority(self):
        for text in ('unsafe','not unsafe','并不危险','too slow','不要快一点','maybe',''):
            self.assertEqual('uncertain',legacy_feedback(text)['scope'])
        with TemporaryDirectory() as tmp:
            store,w=create(tmp);target(w)
            # Coordinate direction is explicit; negation in provenance text is
            # never reparsed to silently reverse this simulated typed signal.
            self.assertEqual('committed',apply(w,event(direction=-1,text='not unsafe'))['status'])
            self.assertAlmostEqual(1.9,store.load('A').values['following_margin_s'])

    def test_wrong_owner_source_future_target_and_time_are_quarantined_with_reasons(self):
        with TemporaryDirectory() as tmp:
            store,w=create(tmp);target(w)
            cases=[(event('owner',user='B'),'wrong_user'),(event('source',source='model_inference'),'unsupported_source'),
                   (event('future',arrived=5),'invalid_or_future_time'),(event('missing',target_id='absent'),'target_unavailable'),
                   (event('time',observed=4,arrived=3.2),'invalid_or_future_time'),
                   (event('window',kind='behavior_comparison',observed=2),'behavior_window_not_ended')]
            for e,reason in cases:
                result=w.ingest('A',e,now_s=3.2);self.assertEqual('rejected',result['status']);self.assertEqual(reason,result['reason'])
            self.assertEqual(0,store.load('A').version);self.assertEqual(0,store.load('B').version)
            self.assertEqual([],store.records('feedback','B'));self.assertEqual(len(cases),len(store.records('feedback','A')))
            retain('rejections.json',store.records('feedback','A'))

    def test_same_id_replay_restart_and_changed_content_do_not_repeat_learning(self):
        with TemporaryDirectory() as tmp:
            store,w=create(tmp);target(w);e=event();first=apply(w,e)
            self.assertEqual('committed',first['status'])
            reopened=PreferenceCommitter(StateStore(store.path,run_id=store.run_id))
            for _ in range(5):self.assertTrue(reopened.ingest('A',e,now_s=4)['replayed'])
            self.assertEqual('feedback_identity_conflict',reopened.ingest('A',{**e,'direction':-1},now_s=4)['reason'])
            self.assertEqual(1,store.load('A').version);self.assertEqual(2,len(store.records('versions','A')))
            self.assertEqual(1,store.feedback('A','f0')['consumed_version'])

    def test_temporary_delta_exact_ttl_and_revoke_restore_persistent_hash(self):
        with TemporaryDirectory() as tmp:
            store,w=create(tmp);target(w);initial=store.load('A').to_dict()
            e=event('temp',scope='temporary',observed=1,arrived=1.2,expiry=2.2)
            self.assertEqual('committed',apply(w,e,now=1.2)['status'])
            values=[]
            for now in (1.199,1.2,2.199,2.2):values.append(w.snapshot('A',now_s=now,context_group_id='c').values['following_margin_s'])
            self.assertEqual([2.0,2.1,2.1,2.0],values)
            self.assertEqual(initial,store.load('A').to_dict());self.assertEqual(['temp'],w.expire('A',now_s=2.2))
            e=event('temp2',scope='temporary',observed=3,arrived=3.2,expiry=10)
            apply(w,e,now=3.2);w.expire('A',now_s=4,revoke_feedback_id='temp2')
            self.assertEqual(initial,store.load('A').to_dict())
            self.assertEqual(2,w.snapshot('A',now_s=4,context_group_id='c').values['following_margin_s'])
            retain('temporary.json',{'boundary_values':values,'state':initial,'feedback':store.records('feedback','A'),'audits':store.records('audits','A')})

    def test_temporary_conflict_uses_latest_arrival_then_id_and_never_sums(self):
        with TemporaryDirectory() as tmp:
            store,w=create(tmp);target(w)
            for fid,direction in (('b',1),('a',-1),('c',-1)):
                apply(w,event(fid,scope='temporary',direction=direction,observed=1,arrived=1.2,expiry=10),now=2)
            self.assertAlmostEqual(1.9,w.snapshot('A',now_s=2,context_group_id='c').values['following_margin_s'])
            self.assertEqual(1,len(store.records('intents','A')));self.assertEqual(0,store.load('A').version)

    def test_behavior_requires_two_decisions_and_two_contexts_and_consumes_all_signs(self):
        with TemporaryDirectory() as tmp:
            store,w=create(tmp)
            for i,sign in enumerate((1,1,1,-1)):
                target(w,decision_id='d'+str(i),group='g'+str(i))
                e=event('f'+str(i),target_id='d'+str(i),kind='behavior_comparison',direction=sign)
                self.assertEqual('pending',w.ingest('A',e,now_s=3.2)['status'])
            proposal=w.prepare('A',['f0'],now_s=3.2,proposal_id='partial')
            self.assertEqual('incomplete_pending_batch',proposal['reason'])
            proposal=w.prepare('A',['f0','f1','f2','f3'],now_s=3.2,proposal_id='all')
            self.assertAlmostEqual(.05,proposal['delta'])
            result=w.commit('A',proposal,now_s=3.2);self.assertEqual('committed',result['status'])
            self.assertAlmostEqual(2.05,store.load('A').values['following_margin_s'])
            self.assertTrue(all(r['consumed_version']==1 for r in store.records('feedback','A')))
            retain('consensus.json',{'proposal':proposal,'result':result,'feedback':store.records('feedback','A')})

    def test_conflict_same_context_and_unknown_contrast_hold_without_losing_evidence(self):
        for groups,signs,contrast,reason in ((['g','g'],[1,1],.1,'insufficient_independent_contexts'),
                                            (['g','h'],[1,-1],.1,'uncertain_consensus')):
            with TemporaryDirectory() as tmp:
                store,w=create(tmp)
                for i in range(2):
                    target(w,decision_id='d'+str(i),group=groups[i],contrast=contrast)
                    w.ingest('A',event('f'+str(i),target_id='d'+str(i),kind='behavior_comparison',direction=signs[i]),now_s=3.2)
                self.assertEqual(reason,w.prepare('A',['f0','f1'],now_s=3.2,proposal_id='p')['reason'])
                self.assertEqual(0,store.load('A').version);self.assertEqual(2,len(store.records('feedback','A')))
        with TemporaryDirectory() as tmp:
            store,w=create(tmp);target(w,contrast=None)
            self.assertEqual('held_uninformative',w.ingest('A',event(kind='behavior_comparison'),now_s=3.2)['reason'])
            self.assertEqual('committed',apply(w,event('explicit'))['status'])

    def test_pending_buffer_is_bounded_and_expulsion_is_recorded(self):
        with TemporaryDirectory() as tmp:
            store,w=create(tmp);target(w)
            for i in range(40):w.ingest('A',event(f'f{i:03}'),now_s=3.2)
            rows=store.records('feedback','A')
            self.assertEqual(32,sum(r['status']=='pending' for r in rows))
            self.assertEqual(8,sum(r['status']=='expired_not_learned' for r in rows))
            self.assertEqual(40,len(rows));self.assertEqual(0,store.load('A').version)

    def test_stale_snapshot_references_and_invented_deltas_cannot_overwrite(self):
        with TemporaryDirectory() as tmp:
            store,w=create(tmp);target(w)
            w.ingest('A',event(),now_s=3.2)
            good=w.prepare('A',['f0'],now_s=3.2,proposal_id='good')
            for change in ({'delta':.9},{'evidence_ids':['invented']},{'source_snapshot_hash':'0'*64},
                           {'dimension':'progress_speed_mps'},{'source_profile_version':True},
                           {'update_decision':'hold','delta':0,'feedback_ids':['invented']}):
                with self.subTest(change=change):
                    self.assertIn(w.commit('A',{**good,**change},now_s=3.2)['status'],('rejected','stale_proposal'))
                    self.assertEqual(0,store.load('A').version)
            self.assertEqual('committed',w.commit('A',good,now_s=3.2)['status'])
            self.assertTrue(w.commit('A',good,now_s=3.2)['replayed'])
            self.assertEqual('stale_proposal',w.commit('A',{**good,'proposal_id':'late'},now_s=4)['status'])

    def test_bound_no_change_consumes_once_without_fake_version(self):
        with TemporaryDirectory() as tmp:
            store,w=create(tmp,users=())
            w.initialize('A',values={'following_margin_s':3.5,'comfort_jerk_mps3':1.5,'progress_speed_mps':20})
            target(w);result=apply(w,event())
            self.assertEqual('no_change',result['status']);self.assertEqual(0,store.load('A').version)
            self.assertEqual(0,store.feedback('A','f0')['consumed_version'])
            self.assertEqual(1,len(store.records('versions','A')))

    def test_decision_snapshot_tampering_and_wrong_store_owner_reject(self):
        with TemporaryDirectory() as tmp:
            store,w=create(tmp);snapshot=target(w)
            changed=replace(snapshot,coordinates=(('following_margin_s',2.5),('comfort_jerk_mps3',1.5),('progress_speed_mps',20)))
            with self.assertRaises(ValueError):w.record_decision(changed,decision_id='bad',window_end_time_s=3)
            with self.assertRaises(ValueError):StateStore(store.path,run_id='different-run')

    def test_invalid_nonfinite_input_is_retained_as_quarantine_without_state_change(self):
        with TemporaryDirectory() as tmp:
            store,w=create(tmp);bad=event(arrived=float('nan'))
            self.assertEqual('rejected',w.ingest('A',bad,now_s=4)['status'])
            self.assertEqual(0,store.load('A').version)
            self.assertEqual('quarantined_feedback',store.records('audits','A')[-1]['action'])
