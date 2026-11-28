from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from responsivegpt.infrastructure.state_store import StateStore
from responsivegpt.application.preference_committer import PreferenceCommitter
from tests.preference_fixture import create,target,event,apply,retain

class ProtocolIdentityTests(unittest.TestCase):
    def test_restart_inherits_online_protocol_and_cannot_bypass_unscored_feedback(self):
        with TemporaryDirectory() as tmp:
            store,w=create(tmp,protocol='online_predict_then_feedback');target(w)
            self.assertEqual('received',w.ingest('A',event(),now_s=3.2)['status'])
            reopened=PreferenceCommitter(StateStore(store.path,run_id=store.run_id))
            self.assertEqual('online_predict_then_feedback',reopened.protocol)
            self.assertEqual('received',reopened.ingest('A',event(),now_s=4)['status'])
            self.assertEqual(0,store.load('A').version)
            before=store.path.read_bytes()
            with self.assertRaises(ValueError):PreferenceCommitter(StateStore(store.path,run_id=store.run_id),protocol='adaptation')
            self.assertEqual(before,store.path.read_bytes())
            reopened.record_score('A','d0',scored_at_time_s=4)
            self.assertEqual('committed',apply(reopened,event(),now=4)['status'])
            retain('protocol_restart.json',{'protocol_after_restart':reopened.protocol,'state':store.load('A').to_dict(),
                   'audits':store.records('audits','A'),'explicit_protocol_drift_rejected':True})

    def test_transparent_rule_is_pinned_and_default_reopen_does_not_change_method(self):
        with TemporaryDirectory() as tmp:
            store,w=create(tmp,rule='transparent');target(w)
            reopened=PreferenceCommitter(StateStore(store.path,run_id=store.run_id))
            self.assertEqual('transparent',reopened.rule)
            before=store.path.read_bytes()
            with self.assertRaises(ValueError):PreferenceCommitter(StateStore(store.path,run_id=store.run_id),rule='risk_conditioned')
            self.assertEqual(before,store.path.read_bytes())
            for field in ('protocol','rule'):
                for invalid in ('',False,0):
                    with self.subTest(field=field,value=invalid),self.assertRaises(ValueError):
                        PreferenceCommitter(StateStore(store.path,run_id=store.run_id),**{field:invalid})
            self.assertEqual('committed',apply(reopened,event(kind='behavior_comparison'))['status'])

    def test_frozen_view_requires_readonly_capability_and_preserves_pinned_method(self):
        with TemporaryDirectory() as tmp:
            store,w=create(tmp,protocol='online_predict_then_feedback',rule='transparent');target(w)
            before=store.path.read_bytes()
            with self.assertRaises(PermissionError):PreferenceCommitter(store,protocol='frozen_evaluation')
            ro=StateStore(store.path,run_id=store.run_id,read_only=True)
            frozen=PreferenceCommitter(ro)
            self.assertEqual('frozen_evaluation',frozen.protocol);self.assertEqual('transparent',frozen.rule)
            with self.assertRaises(PermissionError):frozen.ingest('A',event(),now_s=4)
            self.assertEqual(before,store.path.read_bytes())
