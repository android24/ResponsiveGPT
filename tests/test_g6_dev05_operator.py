"""Run the local console with disposable keys, simulated targets and no paid traffic."""
from functools import partial
import json
import os
import sys

from cryptography.hazmat.primitives import serialization as ser
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
import pytest

from responsivegpt.interface import g6_dev05_operator as op
from tests import test_g6_dev05_batch as harness
from tests.test_g6_dev05_batch_stop import fault_supervisor


NAME = "g6_dev05_fixture"


@pytest.fixture
def console(tmp_path, monkeypatch, capsys):
    tmp_path = tmp_path.resolve()
    pub = {}
    for role in op.PINS:
        folder = tmp_path/role
        folder.mkdir(mode=0o700)
        signer = Ed25519PrivateKey.generate()
        pub[role] = signer.public_key().public_bytes_raw()
        (folder/(role+".pub")).write_bytes(pub[role])
        pem = folder/(role+".encrypted.pem")
        pem.write_bytes(signer.private_bytes(ser.Encoding.PEM,ser.PrivateFormat.PKCS8,
                                            ser.BestAvailableEncryption(b"fixture-only")))
        pem.chmod(0o600)
    monkeypatch.setattr(op,"PINS",{k:op.owner.digest(v) for k,v in pub.items()})
    monkeypatch.setattr(op,"role_dir",lambda role:tmp_path/role)
    monkeypatch.setattr(op,"RUNS",tmp_path)
    monkeypatch.setattr(op.production,"deployment_key",lambda:pub["authority"])
    monkeypatch.setattr(op.native,"gate",lambda:None)
    monkeypatch.setattr(op.native,"require_external_power",lambda:None)
    monkeypatch.setattr(op.native.contract,"bound_settings",lambda binding:({},{}))
    monkeypatch.setattr(op.native,"embedding_inventory",lambda *args:None)
    monkeypatch.setattr(op.native,"cloud_gateway_preflight",lambda *args:None)
    monkeypatch.setattr(op.os,"geteuid",lambda:501)
    monkeypatch.setattr("builtins.input",lambda:pytest.fail("unexpected confirmation prompt"))
    monkeypatch.setattr(op,"saved_password",lambda role,expected:None)
    prompts = []
    monkeypatch.setattr(op.keys,"prompt",lambda message:prompts.append(message) or "fixture-only")

    def invoke(*args,code=0,tty=True):
        # pytest replaces the capture streams between fixture setup and call.
        with monkeypatch.context() as terminal:
            for stream in (sys.stdin,sys.stderr):
                terminal.setattr(stream,"isatty",lambda:tty)
            result = op.main(list(args))
        out,err = capsys.readouterr()
        assert "fixture-only" not in out+err
        assert result == code, (out,err)
        payload = json.loads(out if code != 1 else err.strip().splitlines()[-1])
        if code == 1 and args[0] != "run":
            assert (payload["reason"] == "local owner terminal required") == (not tty)
        return payload

    return invoke,tmp_path/NAME,prompts


@pytest.fixture
def issued(console):
    invoke,root,prompts = console
    preview = invoke("check")
    assert preview["status"] == "PUBLIC_PLAN_ONLY" and not prompts and not root.exists()
    result = invoke("issue",NAME,"--plan-sha256",preview["plan_sha256"],"--start","now")
    assert result["status"] == "ISSUED_NOT_STARTED" and not result["started"]
    assert len(prompts) == 1 and "authority" in prompts.pop()
    assert not (root/"batch-started.json").exists()
    return result


def test_check_only(console,monkeypatch):
    invoke,root,prompts = console
    visits = []
    monkeypatch.setattr(op.native,"cloud_gateway_preflight",lambda url:visits.append(url))
    monkeypatch.setattr(op.native,"embedding_inventory",lambda *args:visits.append("tags"))
    assert invoke("check")["public_keys"] == "MATCH" and not visits
    assert invoke("check","--probe")["status"] == "PUBLIC_PLAN_ONLY"
    assert visits == ["tags",op.native.contract.G6_BASE_URL]
    monkeypatch.setitem(op.PINS,"evaluator","0"*64)
    assert invoke("check",code=2)["public_keys"] == "UNVERIFIED"
    assert not root.exists() and not prompts


def test_external_env_is_scoped(tmp_path,monkeypatch):
    path = tmp_path/".env"
    path.write_text("JIEKOU_API_KEY=fixture-only\nPRIMARY_MODEL=ignored\nUNRELATED_KEY=no\n")
    monkeypatch.delenv("JIEKOU_API_KEY",raising=False)
    monkeypatch.delenv("UNRELATED_KEY",raising=False)
    monkeypatch.setenv("PRIMARY_MODEL","from_process")
    with pytest.raises(RuntimeError), op.configuration(path):
        assert os.environ["JIEKOU_API_KEY"] == "fixture-only"
        assert os.environ["PRIMARY_MODEL"] == "from_process"
        assert "UNRELATED_KEY" not in os.environ
        raise RuntimeError
    assert "JIEKOU_API_KEY" not in os.environ
    path.chmod(0o666)
    with pytest.raises(op.Refused), op.configuration(path):
        pytest.fail("unsafe env file accepted")


@pytest.mark.parametrize("fault",["digest","expired","redirect","notty","host","pin"])
def test_refuse_before_issuing(console,monkeypatch,fault):
    invoke,root,prompts = console
    digest = invoke("check")["plan_sha256"]
    start = "now"
    if fault == "digest":
        digest = "0"*64
    elif fault == "expired":
        start = "2000-01-01T00:00:00+08:00"
    elif fault == "redirect":
        root.symlink_to(root.parent/"other-batch")
    elif fault == "host":
        def blocked(*_):
            raise ValueError("fixture-only")
        monkeypatch.setattr(op.native.contract,"bound_settings",blocked)
        assert invoke("check","--probe",code=2)["host"]["embedding_inventory"] == "NOT_CHECKED"
    elif fault == "pin":
        monkeypatch.setitem(op.PINS,"authority","0"*64)
    result = invoke("issue",NAME,"--plan-sha256",digest,"--start",start,code=1,tty=fault!="notty")
    assert result["status"] == "STOPPED"
    assert not prompts and not root.exists()


def test_one_command_unattended(console,monkeypatch):
    invoke,_,prompts = console
    monkeypatch.setattr(op,"saved_password",lambda role,expected:b"fixture-only")
    for role in ("enrollment","evaluator"):
        folder = op.role_dir(role)
        (folder/(role+".encrypted.pem")).rename(folder/"key.encrypted.pem")
    calls = []
    def run(a,enrollment,evaluator):
        _,setup = op.read_batch(a.plan.parent,op.owner.digest(op.owner.encode(op.public_plan())),
                                op.public_keys(),a.release_sha256)
        assert setup.key == enrollment.public_key().public_bytes_raw()
        assert op.public_keys()["evaluator"] == evaluator.public_key().public_bytes_raw()
        calls.append(a.release_sha256)
        return dict(status="COMPLETED",runs=[{}]*10)
    monkeypatch.setattr(op.batch,"run_with_owner",run)
    assert invoke("run",tty=False)["status"] == "COMPLETED"
    assert len(calls)==1 and not prompts
    assert invoke("run",code=1)["reason"] == "batch already exists; no reuse"
    assert len(calls)==1


def test_consumed_units_cannot_be_renamed(console,monkeypatch):
    invoke,root,prompts = console
    root.mkdir()
    (root/"batch-started.json").write_text("{}")
    (root/"development-plan.json").write_bytes(op.owner.encode(op.public_plan()))
    monkeypatch.setattr(op,"public_keys",lambda:pytest.fail("keys accessed before consumed-unit check"))
    monkeypatch.setattr(op,"host_checks",lambda *_:pytest.fail("network probe before consumed-unit check"))
    before=list(root.parent.iterdir())
    for cmd in (["run"],["issue","g6_dev05_different","--plan-sha256","0"*64,"--start","now"]):
        assert "already started" in invoke(*cmd,code=1)["reason"]
    assert not prompts and list(root.parent.iterdir())==before


def test_run_requires_signers_before_issuance(console):
    invoke,root,_=console
    before=list(root.parent.iterdir())
    result=invoke("run",code=1,tty=False)
    assert "requires local unlock" in result["reason"]
    assert list(root.parent.iterdir())==before


def test_read_signed_and_forward(console,issued,monkeypatch):
    invoke,root,prompts = console
    result = invoke("check",NAME,"--probe")
    assert result["status"] == "SIGNED_BATCH_VERIFIED"
    assert result["release_sha256"] == issued["release_sha256"]
    invoke("issue",NAME,"--plan-sha256",issued["plan_sha256"],"--start","now",code=1)
    assert not prompts
    def record(a,enrollment,evaluator):
        assert a.release_sha256 == issued["release_sha256"]
        for signer,role in ((enrollment,"enrollment"),(evaluator,"evaluator")):
            assert signer.public_key().public_bytes_raw() == op.public_keys()[role]
        return dict(status="COMPLETED",runs=[{}]*10)
    monkeypatch.setattr(op.batch,"run_with_owner",record)
    assert invoke("start",NAME,"--release-sha256",issued["release_sha256"])["slots"] == 10
    assert len(prompts) == 2


@pytest.mark.parametrize("fault",["grant.json","authorization.sig","authorization.json",
                                  "development-plan.json",op.owner.money.POLICY,"expired","digest",
                                  "permissions","wrong_signer","mid_unlock"])
def test_no_start_on_drift(console,issued,monkeypatch,fault):
    invoke,root,prompts = console
    monkeypatch.setattr(op.batch,"run_with_owner",lambda *_:pytest.fail("dispatch crossed"))
    digest = issued["release_sha256"]
    pem = op.role_dir("enrollment")/"enrollment.encrypted.pem"
    if fault == "digest":
        digest = "0"*64
    elif fault == "expired":
        monkeypatch.setattr(op.time,"time",lambda:json.loads((root/"grant.json").read_bytes())["expires_at"])
    elif fault == "permissions":
        pem.chmod(0o644)
    elif fault == "wrong_signer":
        pem.write_bytes((op.role_dir("evaluator")/"evaluator.encrypted.pem").read_bytes())
    elif fault == "mid_unlock":
        def prompt(_):
            (root/"authorization.sig").write_bytes(b"changed")
            return "fixture-only"
        monkeypatch.setattr(op.keys,"prompt",prompt)
    else:
        (root/fault).write_bytes(b"{}")
    invoke("start",NAME,"--release-sha256",digest,code=1)
    assert len(prompts) == int(fault=="wrong_signer")
    assert not (root/"batch-started.json").exists()


@pytest.mark.parametrize("lost",[True,False])
def test_operator_to_supervisor(console,issued,monkeypatch,lost,record_property):
    invoke,root,prompts = console
    a,_ = op.read_batch(root,issued["plan_sha256"],op.public_keys())
    folder = root/"test-only"
    (folder/"owner").mkdir(parents=True)
    raw = op.owner.encode(harness.GOALS)
    (folder/"owner/hidden-targets.json").write_bytes(raw)
    (folder/"receipt.json").write_bytes(op.owner.encode(dict(
        package_sha256={"owner/hidden-targets.json":op.owner.digest(raw)})))
    supervisor = partial(fault_supervisor,fault="lost") if lost else harness.supervisor
    monkeypatch.setattr(op.batch,"_supervisor_entry",supervisor)
    cmd = ("start",NAME,"--release-sha256",issued["release_sha256"])
    with harness.boundary(a):
        result = invoke(*cmd,code=int(lost))
        assert len(prompts) == 2
        invoke(*cmd,code=1)
        assert len(prompts) == 2
    report = json.loads((root/"batch-status.json").read_bytes())
    assert report["status"] == result["status"] and not report["formal_result"]
    rows = report["runs"]
    assert [r["slot_id"] for r in rows] == list(op.live.public_catalog())
    if lost:
        assert not report["retry_allowed"] and rows[1]["unsettled"] == 1
        assert [r["status"] for r in rows] == ["COMPLETED","FAILED"] + ["NOT_STARTED_BATCH_STOP"]*8
    else:
        assert result["slots"] == 10 and report["status"] == "COMPLETED"
        assert all(r["technical_review"]["technical_pass"] and r["source_frames"] == 900
                   and r["frozen_checks"] == 300 and not r["unsettled"] for r in rows)
    record_property("synthetic_batch",json.dumps(report,sort_keys=True))
