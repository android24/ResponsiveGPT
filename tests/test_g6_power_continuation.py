"""Offline counterexamples for the actual v7 low-power failure and v8 scope."""
import copy
import json
import subprocess
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from responsivegpt.application import g6_cloud_contract as contract
from responsivegpt.application import g6_host_runtime as host
from responsivegpt.infrastructure.atomic_io import atomic_json
from responsivegpt.infrastructure.request_ledger import RequestUnresolved
from responsivegpt.interface import g6_cloud_development as cli
from tests.preference_fixture import retain


def power(source='AC Power', percent=80):
    return SimpleNamespace(stdout=f"Now drawing from '{source}'\n"
        f" -InternalBattery-0 (id=25559139)\t{percent}%; charging; present: true\n")


class PowerProtectionTests(unittest.TestCase):
    def test_external_power_and_declared_reserve_are_both_required(self):
        for source, percent, accepted in [('AC Power', 20, True), ('AC Power', 100, True),
                                          ('AC Power', 19, False), ('Battery Power', 80, False),
                                          ('Battery Power', 1, False)]:
            with self.subTest(source=source, percent=percent), \
                    patch.object(host.subprocess, 'run', return_value=power(source, percent)):
                if accepted:
                    self.assertEqual(percent, host.require_external_power()['battery_percent'])
                else:
                    with self.assertRaises(RequestUnresolved):
                        host.require_external_power()

    def test_unknown_inventory_or_power_query_failure_stops_closed(self):
        for reply in [SimpleNamespace(stdout='unknown'), power(percent=101)]:
            with patch.object(host.subprocess, 'run', return_value=reply):
                with self.assertRaisesRegex(RequestUnresolved, 'Cannot verify'):
                    host.require_external_power()
        with patch.object(host.subprocess, 'run', side_effect=subprocess.TimeoutExpired('pmset', 3)):
            with self.assertRaisesRegex(RequestUnresolved, 'Cannot verify'):
                host.require_external_power()

    def test_power_loss_is_detected_even_when_assertion_owner_remains_alive(self):
        with patch.object(host, 'sleep_offset', return_value=0), patch.object(host.os, 'kill'), \
                patch.object(host.subprocess, 'run', return_value=power('Battery Power', 80)):
            with self.assertRaisesRegex(RequestUnresolved, 'requires AC Power'):
                host.verify_awake(dict(initial_sleep_offset_s=0, caffeinate_pid=123))

    def test_insufficient_reserve_precedes_guard_launch_and_network_preflight(self):
        with patch.object(host.subprocess, 'run', return_value=power(percent=1)), \
                patch.object(host.subprocess, 'Popen') as launch:
            with self.assertRaises(RequestUnresolved):
                with host.hold_awake():
                    self.fail('Unsafe power must not acquire a live execution guard')
            launch.assert_not_called()
        with patch.object(cli, 'require_external_power', side_effect=RequestUnresolved('unsafe power')), \
                patch.object(cli, 'cloud_gateway_preflight') as cloud, \
                patch.object(cli, 'embedding_inventory') as embedding:
            with self.assertRaises(RequestUnresolved):
                cli.check_readiness({})
            cloud.assert_not_called()
            embedding.assert_not_called()


class SealedContinuationTests(unittest.TestCase):
    def test_exact_unstarted_inventory_and_cumulative_budget(self):
        with TemporaryDirectory() as temporary, patch.object(cli, 'gate'):
            out = Path(temporary)/'remaining'
            cli.prepare_remaining(out)
            path = out/'development-plan.json'
            plan = contract.validate_plan(path)
            origin, old, slots = contract.v7_unstarted_continuation()
            self.assertEqual(29, len(slots))
            self.assertEqual(slots, plan['slots'])
            self.assertEqual('dev-cloud-v7-0002__full_history_direct__v8', slots[0]['slot_id'])
            self.assertEqual('dev-cloud-v7-0007__full__v8', slots[-1]['slot_id'])
            self.assertFalse((out/'authorization.json').exists())
            self.assertFalse((out/'batch-started.json').exists())
            for name in ('split', 'targets', 'exposure_index'):
                self.assertEqual(old[name+'_sha256'], contract.sha(out/plan[name]))
            self.assertLessEqual(origin['spent_attempts'] + plan['budgets']['max_attempts'], 21000)
            self.assertLessEqual(origin['spent_tokens'] + plan['budgets']['max_tokens'], 70000000)
            self.assertLessEqual(origin['spent_wall_s'] + plan['budgets']['max_wall_time_s'], 63000)
            retain('g6_v8_unstarted_inventory.json', dict(slots=slots, origin=origin,
                   budgets=plan['budgets'], real_model_calls=0))

    def test_no_started_slot_substitution_omission_reorder_or_budget_extension(self):
        with TemporaryDirectory() as temporary, patch.object(cli, 'gate'):
            out = Path(temporary)/'remaining'
            cli.prepare_remaining(out)
            path = out/'development-plan.json'
            plan = json.loads(path.read_text())
            _, old, _ = contract.v7_unstarted_continuation()
            substitute = copy.deepcopy(plan)
            substitute['slots'][0] = dict(old['slots'][5], slot_id=old['slots'][5]['slot_id']+'__v8')
            omitted = copy.deepcopy(plan)
            omitted['slots'].pop()
            reordered = copy.deepcopy(plan)
            reordered['slots'][0:2] = reordered['slots'][1::-1]
            extended = copy.deepcopy(plan)
            extended['budgets']['max_tokens'] += 1
            for changed in (substitute, omitted, reordered, extended):
                path.chmod(0o644)
                atomic_json(path, changed)
                with self.assertRaises(PermissionError):
                    contract.validate_plan(path)
            retain('g6_v8_scope_rejections.json', dict(counterexamples=4, rejected=4, real_model_calls=0))


if __name__ == '__main__':
    unittest.main()
