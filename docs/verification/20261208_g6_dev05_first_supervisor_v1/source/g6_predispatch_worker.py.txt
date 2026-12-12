"""Disconnected subprocess wrapper: use only the parent's ephemeral test public key."""
import json
from pathlib import Path
import sys
from unittest.mock import patch

from scripts import g6_dev05_predispatch_supervisor as supervisor
from scripts.audit_g6_dev05_evaluator_handoff import guard


if __name__=="__main__":
    sys.addaudithook(guard)
    fault,key,bundle,*pins = sys.argv[1:]
    with patch.object(supervisor.prod,"deployment_key",return_value=bytes.fromhex(key)):
        got = supervisor.slot_check(Path(bundle),*pins)
    if fault=="damaged_receipt":
        got["slow"]["run_id"]="different"
    print(json.dumps(got))
