"""Joint no-send rehearsal. No provider configuration, ledger or research target is needed."""
from dataclasses import replace
import json
import os

import pytest

from scripts import g6_dev05_disconnected_ports as ports
from tests.test_g6_dev05_owner_setup import batch, template
from tests.test_g6_dev05_shared_identity import independent_evaluator, message, staged

owner = ports.owner


def permits(authority, msg):
    return {role: authority.sign(ports.permit_message(msg, role)) for role in ports.OPERATIONS}


def check(c, proof, rights, **kw):
    return ports.check_ports(c.anchors, c.run, c.refs, evaluator_key=c.pub, evaluator_signature=proof,
                             permissions=rights, **kw)


def outcome(c):
    return json.loads((c.run.path/"disclosed-ports"/"result.json").read_bytes())


def test_three_ports_one_real_lock(batch, independent_evaluator, tmp_path):
    tx, rx, signer_pid, key = independent_evaluator
    with staged(batch) as c:
        c.pub = key
        tx.send((c.anchors,c.run.path,c.refs))
        assert rx.poll(15)
        proof = rx.recv()
        msg = message(c)
        rights = permits(batch[2], msg)
        report = check(c, proof, rights)
        assert outcome(c) == report and report["status"] == "VERIFIED_NO_DISPATCH" and not report["dispatchable"]
        rows = report["ports"]
        assert rows["evaluator"]["observed"] == {"open_disclosed_p1": "P1"}
        assert rows["fast"]["pid"] == os.getpid() == report["supervisor_pid"]
        assert len({r["pid"] for r in rows.values()} | {signer_pid}) == 4
        assert {r["run"] for r in rows.values()} == {c.run.run_id}
        samples = json.loads(ports.SAMPLE.read_bytes())
        for role in ("fast","slow"):
            assert rows[role]["observed"] == {op:owner.digest(owner.encode(samples[ports.SAMPLES[op]]))
                                               for op in ports.OPERATIONS[role]}
        for token in (b"3.123456", b"1.234567", b"20.123456", b'"messages"', b'"losses"'):
            assert token not in owner.encode(report)
        assert {p.name for p in c.run.path.iterdir()} == {"run_identity.json", ".run.lock", "disclosed-ports"}
        assert {p.name for p in tmp_path.iterdir()} == {"development-plan.json", "runs"}
        with pytest.raises(FileExistsError):
            check(c, proof, rights)
        assert outcome(c) == report
        # Public evidence only. No signed SDK releases, enrollments, or operational permits.
        ports.staging.atomic_json(tmp_path/"witness.json", dict(body=json.loads(msg[len(ports.match.DOMAIN):]),
            signature=proof.hex(), evaluator_key=key.hex(), signer_pid=signer_pid))


@pytest.mark.parametrize("fault", ["receipt_only", "missing_slow", "swapped_model_roles", "model_as_evaluator",
                                   "wrong_authority", "another_run", "identity_as_permit"])
def test_no_consumer_on_bad_permissions(batch, fault, monkeypatch):
    with staged(batch) as c:
        msg = message(c)
        proof = c.key.sign(msg)
        rights = permits(batch[2], msg)
        if fault == "receipt_only":
            rights = ports.match.verify_shared_identity(c.anchors,c.run,c.refs,evaluator_key=c.pub,evaluator_signature=proof)
        elif fault == "missing_slow":
            rights.pop("slow")
        elif fault == "swapped_model_roles":
            rights["fast"],rights["slow"] = rights["slow"],rights["fast"]
        elif fault == "model_as_evaluator":
            rights["evaluator"] = rights["fast"]
        elif fault == "wrong_authority":
            rights = permits(c.key,msg)
        elif fault == "identity_as_permit":
            rights["slow"] = proof
        else:
            body = json.loads(msg[len(ports.match.DOMAIN):])
            rights = permits(batch[2], ports.match.DOMAIN+owner.encode(dict(body, run_id="f"*32)))
        monkeypatch.setattr(ports, "_in_process", lambda *a: pytest.fail("worker started before authorization"))
        monkeypatch.setattr(ports, "format_only", lambda *a: pytest.fail("model port opened before authorization"))
        with pytest.raises(PermissionError):
            check(c,proof,rights)
        result = outcome(c)
        assert (result["status"], result["failed_at"], result["ports"]) == ("STOP_NO_DISPATCH","permissions",{})
        with pytest.raises(FileExistsError):
            check(c,proof,permits(batch[2],msg))


def test_consumers_check_again_before_open_or_format(batch, monkeypatch):
    with staged(batch) as c:
        msg = message(c)
        rights = permits(batch[2], msg)
        peer = ports.Peer(c.run.path,msg,c.anchors.authority_key,rights["evaluator"],ports.staging.handoff.wall_seconds()+20)
        monkeypatch.setattr(ports.match.ev, "evaluator_identity", lambda *a,**k: pytest.fail("opened target"))
        monkeypatch.setattr(ports.owner.routing,"select",lambda *a: pytest.fail("model selected"))
        for role in ("fast","slow"):
            with pytest.raises(PermissionError):
                ports.format_only(peer, role)
            with pytest.raises(PermissionError):
                ports.open_substitute(replace(peer,signature=rights[role]))
        with pytest.raises(TimeoutError):
            ports.open_substitute(replace(peer,deadline=0))
        marker = c.run.path/"run_identity.json"
        marker.write_bytes(marker.read_bytes()+b" ")
        with pytest.raises(PermissionError, match="current run"):
            ports.open_substitute(peer)


@pytest.mark.parametrize("fault", ["closed", "wrong_slot", "used", "wrong_proof"])
def test_native_preconditions(batch,fault):
    with staged(batch,index=int(fault=="wrong_slot")) as c:
        msg = message(c)
        proof = c.key.sign(msg)
        if fault == "closed":
            c.run.close()
        if fault == "used":
            (c.run.path/"existing-result.json").touch()
        if fault == "wrong_proof":
            proof = c.key.sign(ports.DOMAIN+msg)
        with pytest.raises(PermissionError):
            check(c, proof, {})
        assert not (c.run.path/"disclosed-ports").exists()


def test_stale_worker_refuses_intact_marker_after_unlock(batch):
    with staged(batch) as c:
        msg = message(c)
        peer = ports.Peer(c.run.path,msg,c.anchors.authority_key,permits(batch[2],msg)["evaluator"],
                          ports.staging.handoff.wall_seconds()+20)
        c.run.close()
        with pytest.raises(PermissionError, match="no active native writer"):
            ports.open_substitute(peer)


@pytest.mark.parametrize("fault", ["unexpected_evaluator_value", "fast_error"])
def test_no_leak_or_later_role_on_partial_failure(batch, monkeypatch, fault):
    seen = []
    original = ports._in_process
    def worker(peer, role):
        seen.append(role)
        if fault == "unexpected_evaluator_value":
            return dict(run=c.run.run_id, pid=123, observed={"open_disclosed_p1":"private diagnostic"})
        return original(peer,role)
    def fail_fast(peer, role):
        raise RuntimeError("private diagnostic")
    with staged(batch) as c:
        msg = message(c)
        monkeypatch.setattr(ports,"_in_process",worker)
        monkeypatch.setattr(ports,"format_only",fail_fast)
        with pytest.raises(PermissionError if fault=="unexpected_evaluator_value" else RuntimeError):
            check(c,c.key.sign(msg),permits(batch[2],msg))
        report = outcome(c)
        assert report["status"]=="STOP_NO_DISPATCH" and seen==["evaluator"]
        assert report["failed_at"]==("evaluator" if fault=="unexpected_evaluator_value" else "fast")
        assert list(report["ports"])==([] if fault=="unexpected_evaluator_value" else ["evaluator"])
        assert "private diagnostic" not in json.dumps(report)
