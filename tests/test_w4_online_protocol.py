import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock
from responsivegpt.application.online_feedback import OnlineFeedbackProtocol
from responsivegpt.application.preference_session import transparent_proposer
from tests.preference_fixture import create,event,scene,retain
from tests.test_remediation_snapshot_integration import pipeline

class OnlineProtocolTests(unittest.TestCase):
    def test_actual_external_score_is_durable_before_learning_and_hidden_target_never_enters_prompt(self):
        with TemporaryDirectory() as tmp:
            root=Path(tmp);store,w=create(tmp,protocol='online_predict_then_feedback')
            session,requests,_=pipeline(tmp,w)
            first=session.decide(scene(),user_id='A',context_group_id='g',decision_id='d0')
            calls=[]
            hidden_target=2.731927
            def evaluator(original):
                self.assertEqual(0,store.load('A').version)
                self.assertIsNone(store.feedback('A','f0'))
                self.assertEqual(first['decision'],original['decision'])
                calls.append(original)
                return {'metric_version':'independent_snapshot_loss_ordering_fixture_v1',
                        'value':abs(original['snapshot']['values']['following_margin_s']-hidden_target)}
            protocol=OnlineFeedbackProtocol(session,evaluator,score_log=root/'evaluation/scores.jsonl')
            result=protocol.score_then_submit('A','d0',event(),now_s=4,proposer=transparent_proposer)
            self.assertEqual('committed',result['status']);self.assertEqual(1,store.load('A').version)
            self.assertTrue(protocol.score_log.exists());self.assertEqual(1,len(calls))
            protocol.score_then_submit('A','d0',event(),now_s=5,proposer=transparent_proposer)
            self.assertEqual(1,len(calls));self.assertEqual(1,store.load('A').version)
            self.assertNotIn(str(hidden_target),json.dumps(requests))
            records=store.records('audits','A');actions=[r['action'] for r in records]
            self.assertLess(actions.index('score_recorded'),actions.index('feedback_pending'))
            self.assertNotIn('score',json.loads(store.feedback('A','f0')['body']))
            retain('external_online_scoring.json',{'original_decision':first,'score_receipts':protocol.score_log.read_text(),
                'audit':records,'requests':requests,'scorer_calls':len(calls),'purpose':'ordering fixture only, not a formal behavior endpoint'})

    def test_external_score_failure_or_incomplete_window_cannot_enable_feedback(self):
        with TemporaryDirectory() as tmp:
            store,w=create(tmp,protocol='online_predict_then_feedback');session,requests,_=pipeline(tmp,w)
            session.decide(scene(),user_id='A',context_group_id='g',decision_id='d0')
            evaluator=Mock(side_effect=ValueError('injected evaluator failure'))
            protocol=OnlineFeedbackProtocol(session,evaluator,score_log=Path(tmp)/'evaluation/scores.jsonl')
            with self.assertRaises(ValueError):protocol.score_then_submit('A','d0',event(),now_s=2)
            evaluator.assert_not_called()
            with self.assertRaises(ValueError):protocol.score_then_submit('A','d0',event(),now_s=4)
            self.assertEqual(0,store.load('A').version);self.assertIsNone(store.feedback('A','f0'))
            self.assertFalse(protocol.score_log.exists())
            self.assertTrue(protocol.score_log.with_suffix('.failures.jsonl').exists())

    def test_score_journal_tampering_is_rejected_without_a_second_update(self):
        with TemporaryDirectory() as tmp:
            store,w=create(tmp,protocol='online_predict_then_feedback');session,requests,_=pipeline(tmp,w)
            session.decide(scene(),user_id='A',context_group_id='g',decision_id='d0')
            protocol=OnlineFeedbackProtocol(session,lambda _: {'metric_version':'ordering_fixture_v1','value':1.0},score_log=Path(tmp)/'scores.jsonl')
            protocol.score_then_submit('A','d0',event(),now_s=4,proposer=transparent_proposer)
            row=json.loads(protocol.score_log.read_text());row['score']['value']=0
            protocol.score_log.write_text(json.dumps(row)+'\n')
            with self.assertRaises(ValueError):protocol.score_then_submit('A','d0',event(),now_s=5,proposer=transparent_proposer)
            self.assertEqual(1,store.load('A').version)

    def test_valid_hash_cannot_authorize_cross_run_or_future_score_replay(self):
        from responsivegpt.domain.preference_state import content_hash
        with TemporaryDirectory() as tmp:
            store,w=create(tmp,protocol='online_predict_then_feedback');session,requests,_=pipeline(tmp,w)
            session.decide(scene(),user_id='A',context_group_id='g',decision_id='d0')
            protocol=OnlineFeedbackProtocol(session,lambda _: {'metric_version':'ordering_fixture_v1','value':1.0},score_log=Path(tmp)/'scores.jsonl')
            protocol.score_then_submit('A','d0',event(),now_s=4,proposer=transparent_proposer)
            original=json.loads(protocol.score_log.read_text());original.pop('receipt_sha256')
            for change in ({'run_id':'another-run'},{'scored_at_time_s':99}):
                row={**original,**change};row['receipt_sha256']=content_hash(row)
                protocol.score_log.write_text(json.dumps(row)+'\n')
                with self.assertRaises(ValueError):protocol.score_then_submit('A','d0',event(),now_s=5,proposer=transparent_proposer)
                self.assertEqual(1,store.load('A').version)
