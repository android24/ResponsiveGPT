"""Offline checks for exact v9 inventory and retained cleanup diagnostics."""
import copy
import errno
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from responsivegpt.application import g6_cloud_contract as contract
from responsivegpt.infrastructure.atomic_io import atomic_json
from responsivegpt.infrastructure.request_ledger import RequestUnresolved
from responsivegpt.interface import g6_cloud_development as cli
from tests.preference_fixture import retain
from tests.test_g6_cloud_development import prepared


class ContinuationTests(unittest.TestCase):
    def test_v9_contains_only_the_28_unstarted_slots_and_original_cumulative_cost(self):
        with TemporaryDirectory() as temporary, patch.object(cli, 'gate'):
            output = Path(temporary)/'v9'
            cli.prepare_remaining(output, after_v8=True)
            plan = contract.validate_plan(output/'development-plan.json')
            self.assertEqual(28, len(plan['slots']))
            self.assertEqual('dev-cloud-v7-0002__transparent_update__v9', plan['slots'][0]['slot_id'])
            self.assertEqual('dev-cloud-v7-0007__full__v9', plan['slots'][-1]['slot_id'])
            origin = plan['continuation']
            self.assertEqual(2230, origin['spent_attempts'])
            self.assertEqual(6733946, origin['spent_tokens'])
            self.assertLessEqual(origin['spent_attempts']+plan['budgets']['max_attempts'], 21000)
            self.assertLessEqual(origin['spent_tokens']+plan['budgets']['max_tokens'], 70000000)
            self.assertLessEqual(origin['spent_wall_s']+plan['budgets']['max_wall_time_s'], 63000)
            self.assertFalse((output/'authorization.json').exists())
            retain('g6_v9_inventory.json', dict(slots=plan['slots'], origin=origin, budgets=plan['budgets'], real_model_calls=0))

    def test_v9_rejects_restarting_the_interrupted_v8_slot_and_reordering(self):
        with TemporaryDirectory() as temporary, patch.object(cli, 'gate'):
            output = Path(temporary)/'v9'
            cli.prepare_remaining(output, after_v8=True)
            path = output/'development-plan.json'
            plan = json.loads(path.read_text())
            _, source, _ = contract.v8_unstarted_continuation()
            bad = copy.deepcopy(plan)
            bad['slots'][0] = dict(source['slots'][0], slot_id='dev-cloud-v7-0002__full_history_direct__v9')
            reorder = copy.deepcopy(plan)
            reorder['slots'][0:2] = reorder['slots'][1::-1]
            for altered in (bad, reorder):
                path.chmod(0o644)
                atomic_json(path, altered)
                with self.assertRaises(PermissionError):
                    contract.validate_plan(path)

    def test_host_stop_records_owned_pid_and_cleanup_errno_and_leaves_remaining_unstarted(self):
        with TemporaryDirectory() as temporary:
            output, path, _, _ = prepared(temporary)
            plan = json.loads(path.read_text())
            process = SimpleNamespace(pid=991234, returncode=None)
            cost = dict(attempts=0,known_tokens=0,reserved_tokens=0,unresolved_requests=0,
                        unknown_usage_requests=0,local_embedding_reserved_tokens=0,local_embedding_unmetered=0)
            with patch.object(cli, 'verify_awake'), patch.object(contract, 'validate_authorization'), \
                    patch.object(cli, 'wall_seconds', return_value=100), \
                    patch.object(cli.subprocess, 'Popen', return_value=process), \
                    patch.object(cli, 'wait_for_slot', side_effect=RequestUnresolved('fixture power stop')), \
                    patch.object(cli, 'terminate_group', side_effect=PermissionError(errno.EPERM, 'fixture signal denied')), \
                    patch.object(cli, 'ledger_cost', return_value=cost):
                self.assertEqual(2, cli.execute_ready_batch(path, output/'authorization.json', plan, {}, {}))
            report = json.loads((output/'batch-status.json').read_text())
            first = report['runs'][0]
            self.assertEqual('fixture power stop', first['reason'])
            self.assertEqual(991234, first['process_pid'])
            self.assertEqual(991234, first['process_group_id'])
            self.assertEqual(errno.EPERM, first['cleanup_error_errno'])
            self.assertEqual('fixture signal denied', first['cleanup_error_message'])
            self.assertTrue(all(row['status']=='NOT_STARTED_BATCH_STOP' for row in report['runs'][1:]))
            retain('g6_v9_cleanup_diagnostics.json', dict(report=report, real_model_calls=0))


if __name__ == '__main__':
    unittest.main()
