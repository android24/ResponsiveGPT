"""Regression of transient Darwin EPERM, genuine denial and exact v10 scope."""
import copy
import errno
import json
import signal
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from responsivegpt.application import g6_cloud_contract as contract
from responsivegpt.infrastructure.atomic_io import atomic_json
from responsivegpt.interface import g6_cloud_development as cli
from tests.test_g6_cloud_development import prepared
from tests.preference_fixture import retain


class GroupExitTests(unittest.TestCase):
    def test_transient_permission_error_requires_later_missing_group_without_signals(self):
        with patch.object(cli.os,'killpg',side_effect=[PermissionError(errno.EPERM,'zombie'),ProcessLookupError()]) as probe:
            cli.require_group_exit(SimpleNamespace(pid=991234))
        self.assertTrue(all(call.args==(991234,0) for call in probe.call_args_list))

    def test_persistent_permission_and_live_group_are_never_accepted_as_exit(self):
        for effect in [PermissionError(errno.EPERM,'real denial'),None]:
            with self.subTest(effect=effect), patch.object(cli.os,'killpg',side_effect=effect):
                self.assertFalse(cli.wait_group_exit(991234,timeout_s=.01))

    def test_persistent_signal_denial_propagates_after_bounded_probe(self):
        with patch.object(cli.os,'killpg',side_effect=PermissionError(errno.EPERM,'real denial')), \
                patch.object(cli,'wait_group_exit',return_value=False):
            with self.assertRaises(PermissionError):
                cli.terminate_group(SimpleNamespace(pid=991234))

    def test_sigkill_zombie_race_waits_for_verified_disappearance(self):
        process=SimpleNamespace(pid=991234,wait=lambda **kwargs:0)
        with patch.object(cli.os,'killpg',side_effect=[None,PermissionError(errno.EPERM,'zombie')]) as send, \
                patch.object(cli,'wait_group_exit',return_value=True) as exited:
            cli.terminate_group(process)
        self.assertEqual([signal.SIGTERM,signal.SIGKILL],[call.args[1] for call in send.call_args_list])
        exited.assert_called_once_with(991234)

    def test_supervisor_failure_preserves_completed_child_exit_code(self):
        with TemporaryDirectory() as temporary:
            output,path,_,_=prepared(temporary)
            plan=json.loads(path.read_text())
            plan['stop_policy']=contract.CONTINUATION_STOP_POLICY
            process=SimpleNamespace(pid=991234,returncode=0)
            cost=dict(attempts=0,known_tokens=0,reserved_tokens=0,unresolved_requests=0,
                      unknown_usage_requests=0,local_embedding_reserved_tokens=0,local_embedding_unmetered=0)
            with patch.object(cli,'verify_awake'),patch.object(contract,'validate_authorization'), \
                    patch.object(cli,'wall_seconds',return_value=100), \
                    patch.object(cli.subprocess,'Popen',return_value=process), \
                    patch.object(cli,'wait_for_slot',return_value=0), \
                    patch.object(cli,'require_group_exit',side_effect=PermissionError(errno.EPERM,'real denial')), \
                    patch.object(cli,'terminate_group',side_effect=PermissionError(errno.EPERM,'real denial')), \
                    patch.object(cli,'ledger_cost',return_value=cost):
                self.assertEqual(2,cli.execute_ready_batch(path,output/'authorization.json',plan,{},{}))
            report=json.loads((output/'batch-status.json').read_text())
            self.assertEqual(0,report['runs'][0]['exit_code'])
            self.assertEqual('verify_process_group_exit',report['runs'][0]['failure_stage'])
            self.assertTrue(all(row['status']=='NOT_STARTED_BATCH_STOP' for row in report['runs'][1:]))
            retain('g6_group_failure_preserves_exit.json',dict(report=report,real_model_calls=0))


class V10ScopeTests(unittest.TestCase):
    def test_only_27_never_started_slots_and_cumulative_original_budget(self):
        with TemporaryDirectory() as temporary,patch.object(cli,'gate'):
            output=Path(temporary)/'v10';cli.prepare_remaining(output,after_v9=True)
            plan=contract.validate_plan(output/'development-plan.json');origin=plan['continuation']
            self.assertEqual(27,len(plan['slots']))
            self.assertEqual('dev-cloud-v7-0002__respond_pattern_plus_transparent__v10',plan['slots'][0]['slot_id'])
            self.assertEqual(2686,origin['spent_attempts']);self.assertEqual(7903717,origin['spent_tokens'])
            self.assertLessEqual(origin['spent_attempts']+plan['budgets']['max_attempts'],21000)
            self.assertLessEqual(origin['spent_tokens']+plan['budgets']['max_tokens'],70000000)
            self.assertLessEqual(origin['spent_wall_s']+plan['budgets']['max_wall_time_s'],63000)
            self.assertFalse((output/'authorization.json').exists())
            retain('g6_v10_inventory.json',dict(origin=origin,slots=plan['slots'],budgets=plan['budgets'],real_model_calls=0))

    def test_completed_runner_with_failed_supervisor_cannot_be_reissued(self):
        with TemporaryDirectory() as temporary,patch.object(cli,'gate'):
            output=Path(temporary)/'v10';cli.prepare_remaining(output,after_v9=True)
            path=output/'development-plan.json';plan=json.loads(path.read_text())
            _,source,_=contract.v9_unstarted_continuation()
            bad=copy.deepcopy(plan);bad['slots'][0]=dict(source['slots'][0],slot_id='dev-cloud-v7-0002__transparent_update__v10')
            path.chmod(0o644);atomic_json(path,bad)
            with self.assertRaises(PermissionError):contract.validate_plan(path)


if __name__=='__main__':unittest.main()
