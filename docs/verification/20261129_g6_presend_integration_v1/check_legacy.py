"""Retest the two missing-fixture cases, with a temporary read-only source overlay."""
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[3]
sys.path[:0]=[str(ROOT),str(ROOT/"src")]
from responsivegpt.application import g6_cloud_contract as contract
from tests.g6_presend_wire import deny_network

if __name__=="__main__":
    deny_network()
    rel=Path("docs/verification/20261111_g6_cloud_live_v5")
    archive=Path(sys.argv[1])/rel
    digest=contract.sha(archive/"manifest.json")
    assert digest==contract.sha(ROOT/rel/"manifest.json")=="fbf482687f6fc200b07f127d32e3de0434a0b33f54a6e29ac5e6f34d369f01a2"
    members=json.loads((archive/"manifest.json").read_bytes())["files"]
    for name in ("raw/development-plan.json","raw/batch-status.json","raw/development-split.json",
                 "raw/evaluation-inputs.json","raw/exposure-index.json","cumulative-accounting.json",
                 *("raw/runs/dev-cloud-v1-0002__"+arm+"/requests.sqlite" for arm in contract.CONTROL_OUTPUT_ARMS)):
        assert contract.sha(archive/name)==members[name],name
    with TemporaryDirectory() as tmp:
        view=Path(tmp)
        (view/rel).parent.mkdir(parents=True)
        for part in ("src","scripts","docs/plans","docs/verification/20261109_g6_cloud_entry_v1"):
            (view/part).symlink_to(ROOT/part,target_is_directory=True)
        (view/rel).symlink_to(archive,target_is_directory=True)
        tests=["tests.test_g6_cloud_development.AuthorizationTests."+name for name in (
            "test_continuation_binds_missing_controls_new_ids_inputs_and_caps",
            "test_replay_sealed_contract_failures_and_preserve_raw_responses")]
        with patch.object(contract,"ROOT",view):
            ok=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromNames(tests)).wasSuccessful()
    raise SystemExit(0 if ok else 1)
