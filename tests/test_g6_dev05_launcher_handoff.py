from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import replace
import json
import multiprocessing
import os
import sqlite3
import time
from unittest.mock import Mock

import pytest

from scripts import g6_dev05_launcher_handoff as launch, provision_g6_dev05_money as owner
from scripts import run_g6_cloud_development as entry
from tests.test_g6_dev05_owner_setup import batch, checked, template


@pytest.fixture
def kit(batch):
    path, grant, key, signer = batch
    setup = checked(batch)
    trust = setup.provision()
    raw = owner.encode(grant)
    body = dict(purpose="verify_two_roles_without_dispatch_v1", verifier_sha256=launch.verifier_hash(),
                scope=owner.routing.SCOPE,
                plan_sha256=grant["plan_sha256"], grant_sha256=owner.digest(raw), policy_sha256=trust.policy_sha256)
    release = owner.encode(body)
    path.with_name("authorization.json").write_bytes(release)
    anchors = launch.Anchors(path, key.public_key().public_bytes_raw(), raw, key.sign(owner.GRANT_DOMAIN+raw),
                             owner.digest(raw), trust.policy_sha256, owner.digest(release), key.sign(launch.DOMAIN+release))
    return setup, signer, anchors


def enroll(kit, sid):
    setup, key, a = kit
    msg = setup.enrollment(sid, a.policy_sha256, authorization_sha256=a.release_sha256)
    setup.enrollment(sid, a.policy_sha256, authorization_sha256=a.release_sha256, signature=key.sign(msg))


def test_real_entry_stages_then_binds_fast_and_spawned_slow(kit, tmp_path, monkeypatch, capsys):
    setup, _, a = kit
    def operator():
        for sid in setup.roster:
            ready = tmp_path/"runs"/sid/"ready-to-enroll.json"
            end = time.monotonic()+15
            while not ready.exists():
                if time.monotonic() >= end:
                    raise TimeoutError("no owner staged for external enrollment: "+sid)
                time.sleep(.02)
            marker = json.loads(ready.read_bytes())
            assert marker["policy_sha256"] == a.policy_sha256
            with closing(sqlite3.connect(ready.with_name("requests.sqlite"))) as db:
                assert db.execute("SELECT COUNT(*) FROM attempts").fetchone() == (0,)
            enroll(kit, sid)

    for name, data in (("grant", a.grant), ("grant.sig", a.grant_signature), ("release.sig", a.release_signature)):
        (tmp_path/name).write_bytes(data)
    monkeypatch.setattr(entry, "cloud_main", Mock(side_effect=AssertionError("paid path reached")))
    with ThreadPoolExecutor(1) as pool:
        signing = pool.submit(operator)
        rc = entry.main(["check-dev05-handoff", "--plan", str(a.plan), "--grant", str(tmp_path/"grant"),
                         "--grant-signature", str(tmp_path/"grant.sig"), "--release-signature", str(tmp_path/"release.sig"),
                         "--authority-public-key", a.authority_key.hex(), "--grant-sha256", a.grant_sha256,
                         "--release-sha256", a.release_sha256, "--policy-sha256", a.policy_sha256])
        signing.result()
    report = json.loads(capsys.readouterr().out)
    assert rc == 0 and report == json.loads((tmp_path/launch.STATUS).read_bytes())
    assert report["model_calls"] == report["research_slots"] == 0
    assert [r["slot"] for r in report["runs"]] == list(setup.roster)
    for row in report["runs"]:
        f, s = row["roles"]
        assert row["status"] == "HANDOFF_VERIFIED" and f["pid"] == os.getpid() != s["pid"]
        assert f["role"] == "fast" and s == dict(f, role="slow", pid=s["pid"])
        root = tmp_path/"runs"/row["slot"]
        assert not (root/"evaluation").exists() and not (root/"private_cache").exists()
    with closing(sqlite3.connect(tmp_path/owner.money.BOOK)) as db:
        assert db.execute("SELECT COUNT(DISTINCT run_id) FROM enrollments").fetchone() == (10,)
        assert db.execute("SELECT COUNT(*) FROM charges").fetchone() == (0,)
    with pytest.raises(owner.MoneyHold, match="single-use"):
        launch.rehearse(a)


@pytest.mark.parametrize("fault", ["wrong_release_key", "wrong_policy", "modified_release", "grant_pin"])
def test_mismatch_precedes_claim_and_run_directory(kit, tmp_path, fault):
    _, key, a = kit
    if fault == "wrong_release_key": a = replace(a, release_signature=key.sign(b"wrong"))
    if fault == "wrong_policy": a = replace(a, policy_sha256="1"*64)
    if fault == "modified_release": a.plan.with_name("authorization.json").write_bytes(b"{}")
    if fault == "grant_pin": a = replace(a, grant_sha256="0"*64)
    with pytest.raises(owner.MoneyHold):
        launch.rehearse(a)
    assert not (tmp_path/launch.CLAIM).exists() and not (tmp_path/"runs").exists()


@pytest.mark.parametrize("fault", ["bad_ticket", "slow_rechecks_signature", "slow_rechecks_release",
                                   "deadline_before_sign", "late_slow_completion", "missing_journal"])
def test_first_failure_preserves_all_ten_and_no_next_owner(kit, tmp_path, monkeypatch, fault):
    setup, _, a = kit
    def signing(root, deadline):
        if fault == "deadline_before_sign":
            monkeypatch.setattr(launch, "wall_seconds", lambda: deadline)
            return
        enroll(kit, root.name)
        if fault == "bad_ticket": (root/owner.receipt.SIGNATURE).write_bytes(b"no")
        if fault == "missing_journal": (root/"requests.sqlite").unlink()
    monkeypatch.setattr(launch, "wait_for_signature", signing)
    slow = launch.verify_slow
    seen = []
    def after_fast(*args):
        anchor, folder, _, _, _, deadline = args
        seen.append(folder.name)
        if fault == "slow_rechecks_release": anchor.plan.with_name("authorization.json").write_bytes(b"{}")
        if fault == "slow_rechecks_signature":
            (folder/owner.receipt.SIGNATURE).write_bytes(b"no")
        result = slow(*args)
        if fault == "late_slow_completion":
            monkeypatch.setattr(launch, "wall_seconds", lambda: deadline)
        return result
    monkeypatch.setattr(launch, "verify_slow", after_fast)
    with pytest.raises((owner.MoneyHold, TimeoutError)):
        launch.rehearse(a)
    if fault.startswith("slow_rechecks") or fault == "late_slow_completion":
        assert seen == [next(iter(setup.roster))]
    state = json.loads((tmp_path/launch.STATUS).read_bytes())
    assert [r["status"] for r in state["runs"]] == ["HANDOFF_STOPPED"] + ["NOT_STARTED_BATCH_STOP"]*9
    assert list((tmp_path/"runs").iterdir()) == [tmp_path/"runs"/next(iter(setup.roster))]
    with closing(sqlite3.connect(tmp_path/owner.money.BOOK)) as db:
        assert db.execute("SELECT COUNT(*) FROM charges").fetchone() == (0,)
    with pytest.raises(owner.MoneyHold):
        launch.rehearse(a)


def blocked_child(*args):
    time.sleep(30)


def test_hung_slow_child_is_reaped_and_prefix_preserved(kit, tmp_path, monkeypatch):
    setup, _, a = kit
    first, second, *_ = setup.roster
    original = launch.verify_slow
    initial = {p.pid for p in multiprocessing.active_children()}
    monkeypatch.setattr(launch, "wait_for_signature", lambda root, _: enroll(kit, root.name))
    def verify(anchors, root, run_id, identity_hash, config, deadline):
        if root.name == second:
            monkeypatch.setattr(launch, "slow_check", blocked_child)
            deadline = min(deadline, launch.wall_seconds()+.2)
        return original(anchors, root, run_id, identity_hash, config, deadline)
    monkeypatch.setattr(launch, "verify_slow", verify)
    with pytest.raises(TimeoutError, match="slow verifier"):
        launch.rehearse(a)
    assert {p.pid for p in multiprocessing.active_children()} <= initial
    rows = json.loads((tmp_path/launch.STATUS).read_bytes())["runs"]
    assert [r["status"] for r in rows] == ["HANDOFF_VERIFIED", "HANDOFF_STOPPED"] + ["NOT_STARTED_BATCH_STOP"]*8
    assert rows[1]["failure_stage"] == "verify_slow"
    assert {p.name for p in (tmp_path/"runs").iterdir()} == {first, second}


@pytest.mark.parametrize("change", [{"purpose":"authorize_cloud_execution"}, {"verifier_sha256":"0"*64}])
def test_even_signed_live_or_foreign_code_release_is_refused(batch, kit, change):
    _, _, a = kit
    path = a.plan.with_name("authorization.json")
    raw = owner.encode(dict(json.loads(path.read_bytes()), **change))
    path.write_bytes(raw)
    a = replace(a, release_sha256=owner.digest(raw), release_signature=batch[2].sign(launch.DOMAIN+raw))
    with pytest.raises(owner.MoneyHold, match="exact no-send"):
        launch.rehearse(a)
    assert not path.with_name(launch.CLAIM).exists()


def test_ordinary_launcher_still_denies_registered_slot_before_files(template):
    with pytest.raises(PermissionError, match="offline only"):
        entry.main(["run-slot", "--plan", "NO_PLAN", "--authorization", "NO_AUTH",
                    "--slot", template["slots"][0]["slot_id"]])
