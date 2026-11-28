import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
import os
from unittest.mock import Mock
from responsivegpt.application.service import ResponsiveGPTService
from responsivegpt.application.trigger_manager import TriggerManager
from responsivegpt.application.layered_profile_learner import LayeredProfileLearner
from responsivegpt.infrastructure.profile_repo import JsonProfileRepository,default_profile
from responsivegpt.infrastructure.state_store import StateStore
from responsivegpt.application.preference_committer import PreferenceCommitter
from responsivegpt.application.case_memory import CausalCaseMemory
from tests.preference_fixture import create,target,event,apply,scene,retain

class PreferenceStateTests(unittest.TestCase):
    def test_original_frozen_aggressive_driver_cannot_write_or_reset_balanced_profile(self):
        with TemporaryDirectory() as tmp:
            path=Path(tmp)/'profile.json';path.write_text(json.dumps(default_profile()))
            before=path.read_bytes();repo=JsonProfileRepository(str(path),read_only=True)
            repo.save=Mock(side_effect=AssertionError('inference attempted state write'))
            chat=SimpleNamespace(complete_json=lambda *a:{'risk_level':'high','is_potential_violation':True,
                'recommended_action':'decelerate','confidence':.8,'tuning_suggestion':{'risk_sensitivity':1.0}})
            service=ResponsiveGPTService(None,chat,repo,TriggerManager(),LayeredProfileLearner())
            for text in ('unsafe','not unsafe','并不危险','too slow',''):
                service.step(scene(headway=1),driver_type='aggressive',feedback=text,allow_profile_update=False)
            self.assertEqual(before,path.read_bytes());repo.save.assert_not_called()
            retain('legacy_frozen.json',{'stored_bytes_unchanged':before==path.read_bytes(),'save_calls':repo.save.call_count,'inputs':5})

    def test_risk_and_model_tuning_have_no_write_authority_even_with_legacy_learner_enabled(self):
        with TemporaryDirectory() as tmp:
            path=Path(tmp)/'profile.json';path.write_text(json.dumps(default_profile()))
            repo=JsonProfileRepository(str(path));before=path.read_bytes()
            repo.save=Mock(side_effect=AssertionError('untyped preference write'))
            chat=SimpleNamespace(complete_json=lambda *a:{'risk_level':'high','is_potential_violation':True,
                'recommended_action':'decelerate','confidence':.8,'tuning_suggestion':{'risk_sensitivity':1}})
            learner=LayeredProfileLearner();learner.apply=Mock(side_effect=AssertionError('legacy risk learning'))
            service=ResponsiveGPTService(None,chat,repo,TriggerManager(),learner)
            for _ in range(40):service.step(scene(headway=1),'aggressive','unsafe',allow_profile_update=True)
            self.assertEqual(before,path.read_bytes());learner.apply.assert_not_called();repo.save.assert_not_called()

    def test_valid_opposite_feedback_changes_only_its_dimension_and_is_bounded(self):
        results=[]
        for sign in (-1,1):
            with TemporaryDirectory() as tmp:
                store,writer=create(tmp);target(writer)
                before=store.load('A');result=apply(writer,event(direction=sign));after=store.load('A')
                self.assertEqual('committed',result['status']);self.assertEqual(1,after.version)
                self.assertAlmostEqual(2+sign*.1,after.values['following_margin_s'])
                for dim in ('comfort_jerk_mps3','progress_speed_mps'):self.assertEqual(before.values[dim],after.values[dim])
                self.assertEqual(0,store.load('B').version)
                results.append({'direction':sign,'state':after.to_dict(),'result':result})
        retain('bidirectional.json',results)

    def test_environment_uncertain_model_and_zero_sign_never_create_learning_versions(self):
        with TemporaryDirectory() as tmp:
            store,w=create(tmp);target(w);initial=store.load('A').to_dict()
            cases=[event('env',scope='environment',kind='environment_notice',direction=0),event('ambiguous',scope='uncertain'),
                   event('model',source='model_inference'),event('zero',direction=0)]
            for e in cases:apply(w,e)
            self.assertEqual(initial,store.load('A').to_dict());self.assertEqual(1,len(store.records('versions','A')))

    def test_readonly_database_and_json_and_user_memory_reject_every_mutation(self):
        with TemporaryDirectory() as tmp:
            store,w=create(tmp);target(w);before=store.path.read_bytes()
            ro=StateStore(store.path,run_id=store.run_id,read_only=True)
            frozen=PreferenceCommitter(ro,protocol='frozen_evaluation')
            snapshot=frozen.snapshot('A',now_s=4,context_group_id='eval')
            for operation in (lambda:frozen.initialize('C'),lambda:frozen.ingest('A',event(),now_s=4),
                              lambda:frozen.record_decision(snapshot,decision_id='eval',window_end_time_s=7),
                              lambda:frozen.expire('A',now_s=4),lambda:frozen.commit('A',{},now_s=4),
                              lambda:frozen.record_score('A','d0',scored_at_time_s=4)):
                with self.assertRaises(PermissionError):operation()
            with ro.connection() as db:
                with self.assertRaises(Exception):db.execute('DELETE FROM profiles')
            self.assertEqual(before,store.path.read_bytes())
            memory=CausalCaseMemory(enabled=True,read_only=True)
            with self.assertRaises(PermissionError):memory.add_episode(event_index=0,dataset='highD',metadata={},profile_name='A',frame_safety_metrics=[],decisions=[],planning_records=[],risk_phase_counts={})
            self.assertEqual([],memory.records)

    def test_online_requires_score_before_enabling_feedback_and_retry_does_not_duplicate(self):
        with TemporaryDirectory() as tmp:
            store,w=create(tmp,protocol='online_predict_then_feedback');target(w)
            e=event();first=w.ingest('A',e,now_s=3.2)
            self.assertEqual('received',first['status']);self.assertEqual(0,store.load('A').version)
            with self.assertRaises(ValueError):w.record_score('A','d0',scored_at_time_s=2)
            w.record_score('A','d0',scored_at_time_s=3.1)
            self.assertEqual('committed',apply(w,e)['status']);self.assertEqual(1,store.load('A').version)
            apply(w,e);self.assertEqual(1,store.load('A').version)
            actions=[r['action'] for r in store.records('audits','A')]
            self.assertLess(actions.index('score_recorded'),actions.index('proposal_committed'))
            retain('online_order.json',{'audits':store.records('audits','A'),'final_state':store.load('A').to_dict()})

    def test_actual_legacy_cli_frozen_protocol_keeps_profile_and_case_memory_readonly(self):
        import csv
        from tests.remediation_runtime_fixture import make_inputs,run_runtime
        with TemporaryDirectory() as tmp:
            root=Path(os.environ.get('RESPONSIVEGPT_TEST_EVIDENCE',tmp))/'frozen_cli'
            make_inputs(root,frames=20)
            with (root/'events.csv').open() as stream:rows=list(csv.DictReader(stream))
            census=[{**row,'row_index':i,'risk_stratum':'controlled','event_type':'following'} for i,row in enumerate(rows)]
            with (root/'highd_cumulative_census.csv').open('w',newline='') as stream:
                writer=csv.DictWriter(stream,fieldnames=list(census[0]));writer.writeheader();writer.writerows(census)
            ctx=run_runtime(root,stride=5,planning_interval=10,extra=[
                '--profile_protocol_enabled','1','--profile_adaptation_episodes','0',
                '--use_profile_learner','1','--use_trigger','1','--use_case_memory','1'])
            self.assertTrue(ctx['service'].repo.read_only)
            self.assertEqual(json.loads((root/'profiles/balanced.json').read_text()),ctx['service'].repo.load())
            with self.assertRaises(PermissionError):ctx['service'].repo.save(default_profile())
            summary=json.loads((root/'run/summary.json').read_text())
            self.assertEqual(0,summary['case_memory']['records'])
            self.assertTrue(summary['profile_protocol']['profile_frozen_during_evaluation'])
