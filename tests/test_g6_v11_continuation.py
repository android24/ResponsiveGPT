"""Finite seven-slot continuation and durable account-wide rejection boundaries."""
import copy
import json
import sqlite3
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from responsivegpt.application import g6_cloud_contract as contract
from responsivegpt.infrastructure.atomic_io import atomic_json
from responsivegpt.interface import g6_cloud_development as cli
from tests.preference_fixture import retain
from tests.test_g6_cloud_development import prepared


def rejection_ledger(path, status, model='gpt-5.2'):
    path.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(path) as db:
        db.executescript('CREATE TABLE attempts(attempt_id TEXT,model TEXT);'
                         'CREATE TABLE events(seq INTEGER,attempt_id TEXT,state TEXT,detail TEXT);')
        db.execute('INSERT INTO attempts VALUES(?,?)', ('attempt-1', model))
        db.execute('INSERT INTO events VALUES(1,?,?,?)',
                   ('attempt-1', 'unknown', json.dumps(dict(status_code=status))))


class AccountStopTests(unittest.TestCase):
    def test_cloud_401_and_403_are_account_wide_without_ledger_mutation(self):
        with TemporaryDirectory() as temporary:
            for status in (401, 403):
                path = Path(temporary)/str(status)/'requests.sqlite'
                rejection_ledger(path, status)
                before = path.read_bytes()
                result = cli.provider_account_rejection(path, chat_model='gpt-5.2')
                self.assertEqual(status, result['http_status'])
                self.assertTrue(result['unresolved_reservation_retained'])
                self.assertEqual(before, path.read_bytes())

    def test_local_403_and_cloud_transport_errors_do_not_become_account_rejections(self):
        with TemporaryDirectory() as temporary:
            for i, (status, model) in enumerate(((403, 'nomic-embed-text'), (None, 'gpt-5.2'), (504, 'gpt-5.2'))):
                path = Path(temporary)/str(i)/'requests.sqlite'
                rejection_ledger(path, status, model)
                self.assertIsNone(cli.provider_account_rejection(path, chat_model='gpt-5.2'))

    def test_exit_two_account_failure_stops_before_next_slot_but_transport_can_continue(self):
        for status in (401, 403, 504):
            with self.subTest(status=status), TemporaryDirectory() as temporary:
                output, path, _, _ = prepared(temporary)
                plan = json.loads(path.read_text())
                plan['stop_policy'] = contract.CONTINUATION_STOP_POLICY
                for slot in plan['slots']:
                    rejection_ledger(output/'runs'/slot['slot_id']/'requests.sqlite', status)
                cost = dict(attempts=1, known_tokens=0, reserved_tokens=123,
                            unresolved_requests=1, unknown_usage_requests=1,
                            local_embedding_reserved_tokens=0, local_embedding_unmetered=0)
                process = SimpleNamespace(pid=991235, returncode=2)
                with patch.object(cli, 'verify_awake'), patch.object(contract, 'validate_authorization'), \
                        patch.object(cli, 'wall_seconds', return_value=100), \
                        patch.object(cli.subprocess, 'Popen', return_value=process) as launch, \
                        patch.object(cli, 'wait_for_slot', return_value=2), \
                        patch.object(cli, 'require_group_exit'), patch.object(cli, 'ledger_cost', return_value=cost):
                    self.assertEqual(2, cli.execute_ready_batch(path, output/'authorization.json', plan, {}, {}))
                report = json.loads((output/'batch-status.json').read_text())
                self.assertEqual(1 if status in (401, 403) else 5, launch.call_count)
                self.assertEqual('FAILED', report['runs'][0]['status'])
                self.assertEqual(123, report['runs'][0]['cost']['reserved_tokens'])
                if status in (401, 403):
                    self.assertEqual(status, report['runs'][0]['batch_stop']['http_status'])
                    self.assertTrue(all(r['status']=='NOT_STARTED_BATCH_STOP' for r in report['runs'][1:]))
                retain(f'g6_v11_account_stop_{status}.json', dict(report=report, real_model_calls=0))


class V11ScopeTests(unittest.TestCase):
    def test_exact_seven_unstarted_slots_and_cumulative_caps(self):
        with TemporaryDirectory() as temporary, patch.object(cli, 'gate'):
            output = Path(temporary)/'v11'
            cli.prepare_remaining(output, after_v10=True)
            plan = contract.validate_plan(output/'development-plan.json')
            origin = plan['continuation']
            self.assertEqual(7, len(plan['slots']))
            self.assertEqual('dev-cloud-v7-0006__respond_pattern_plus_transparent__v11', plan['slots'][0]['slot_id'])
            self.assertEqual(9919, origin['spent_attempts'])
            self.assertEqual(28927055, origin['spent_tokens'])
            self.assertEqual((4200,14000000,12600), tuple(plan['budgets'][k] for k in ('max_attempts','max_tokens','max_wall_time_s')))
            self.assertLessEqual(origin['spent_wall_s']+12600,63000)
            self.assertFalse((output/'authorization.json').exists())
            retain('g6_v11_inventory.json', dict(origin=origin,slots=plan['slots'],budgets=plan['budgets'],real_model_calls=0))

    def test_failed_slot_cannot_be_reissued_as_never_started(self):
        with TemporaryDirectory() as temporary, patch.object(cli, 'gate'):
            output = Path(temporary)/'v11'
            cli.prepare_remaining(output, after_v10=True)
            path = output/'development-plan.json'
            plan = json.loads(path.read_text())
            _, source, _ = contract.v10_unstarted_continuation()
            bad = copy.deepcopy(plan)
            bad['slots'][0] = dict(source['slots'][-8],slot_id=source['slots'][-8]['slot_id'][:-5]+'__v11')
            path.chmod(0o644)
            atomic_json(path,bad)
            with self.assertRaises(PermissionError):
                contract.validate_plan(path)


if __name__=='__main__':
    unittest.main()
