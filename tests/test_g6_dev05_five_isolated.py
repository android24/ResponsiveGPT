from dataclasses import replace

import pytest

from scripts.report_g6_dev05_five_isolated import report
from tests.test_g6_dev05_adaptive_entry import run_first_unit, sup, probe_inputs, execute
from tests.test_g6_dev05_owner_setup import batch, template
from tests.test_g6_dev05_research_evaluator import assert_private_absent


def test_two_study_signature_does_not_authorize_five(batch):
    setup,a = probe_inputs(batch)
    old = sup.SDKProbe(a,batch[2].sign(sup.message(a,sup.ADAPTIVE_ENTRY)),sup.ADAPTIVE_ENTRY)
    with pytest.raises(PermissionError):
        execute(replace(old,workload=sup.FIVE_ISOLATED))
    assert not (setup.batch/"runs").exists()


def test_all_five_are_isolated_studies(batch,monkeypatch):
    setup,ids,status = run_first_unit(batch,monkeypatch,sup.FIVE_ISOLATED)
    assert [r["local_workload"] for r in status["runs"][:5]]==["isolated_study"]*5
    for sid in ids[:5]:
        root = setup.batch/"runs"/sid
        assert not (root/"evaluation").exists()
        assert_private_absent((root/"provider_calls.jsonl").read_bytes())
    assert set(p.name for p in (setup.batch/"runs").iterdir())==set(ids[:5])
    results = report(setup.batch)["rows"]
    assert [r["arm"] for r in results]==list(sup.owner.routing.ARMS)
    assert all(len(r["signals"])==12 and len(r["window_losses"])==2 for r in results)
    direct = setup.batch/"runs"/ids[1]/"disclosed-fast-port.jsonl"
    original = direct.read_bytes()
    import json
    port = [json.loads(s) for s in original.splitlines()]
    port[0]["ids"]=port[-1]["ids"]
    try:
        direct.write_text("".join(json.dumps(p)+"\n" for p in port))
        with pytest.raises(PermissionError,match="history missing or from the future"):
            report(setup.batch)
    finally:
        direct.write_bytes(original)
    from tests.g6_disclosed_five_arm import policy_evidence
    root = setup.batch/"runs"/ids[0]
    cap = json.loads((root/"freeze-capsule.json").read_bytes())
    other = setup.batch/"evaluator-private"/results[1]["run_id"]/"scores.sqlite"
    with pytest.raises(PermissionError,match="foreign feedback store"):
        policy_evidence(root,"fixed_profile",cap,owner_scores=other)
