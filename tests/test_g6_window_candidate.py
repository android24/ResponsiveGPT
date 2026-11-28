"""R4 dispatch and authorization regression tests. No real transport is initialized."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from responsivegpt.application import g6_cloud_contract as contract, g6_window_candidate as candidate
from responsivegpt.application.g6_cloud_runner import CloudDevelopmentRunner
from responsivegpt.interface import g6_cloud_development as cli
from tests.test_g6_cloud_development import environment


class WindowCloudDispatchTests(TestCase):
    def setUp(self):
        temp=TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.out=Path(temp.name)/"draft"
        source=contract.ROOT/"docs/verification/20261109_g6_cloud_entry_v1/offline-final/fixtures/g6_cloud_raw/full_history_direct/declared-inputs/exposure-index.json"
        inputs=(json.loads(source.read_bytes()),json.loads((cli.POOL/"pool.json").read_bytes()))
        with patch.object(cli,"collect_exposure",return_value=inputs),patch.object(contract,"load_private_env",return_value=environment()):
            cli.prepare(self.out,units=1,window_candidate=True)
        self.path=self.out/"development-plan.json"
        self.plan=contract.validate_plan(self.path)

    def test_legacy_constructor_refuses_a_candidate_slot_before_creating_owned_state(self):
        self.assertEqual(candidate.method_contract(),self.plan["candidate"])
        cli.authorize(self.path,approved_sha256=contract.sha(self.path),approval_text="synthetic test only")
        slot=self.plan["slots"][-1]
        config=cli.slot_config(self.path,self.out/"authorization.json",slot["slot_id"])
        root=self.out/"runs"/slot["slot_id"]
        with self.assertRaisesRegex(PermissionError,"candidate cloud entry"):
            CloudDevelopmentRunner(root,config,{})
        self.assertFalse(root.exists())

    def test_relabeling_as_legacy_cannot_strip_the_method_from_candidate_slots(self):
        self.plan.pop("candidate")
        self.plan["scope"]="PUBLIC_SIMULATED_G6_DEVELOPMENT_NOT_G7"
        from responsivegpt.infrastructure.atomic_io import atomic_json
        atomic_json(self.path,self.plan)
        with self.assertRaisesRegex(PermissionError,"candidate plan"):
            contract.validate_plan(self.path)
