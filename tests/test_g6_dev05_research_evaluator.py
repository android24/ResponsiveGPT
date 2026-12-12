from contextlib import closing
from dataclasses import replace
import json
import multiprocessing
import os
import pickle
import sys
from unittest.mock import patch

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from responsivegpt.application import g6_cloud_runtime as runtime
from responsivegpt.application.control_proposal import control_context, control_prompt
from responsivegpt.application.planning_service import PlanningService
from responsivegpt.application.preference_reasoning import PreferenceReasoner, build_task
from responsivegpt.domain.feedback import FeedbackEvent
from responsivegpt.domain.logic import make_evidence_prompts
from scripts import g6_dev05_evaluator_owner as disclosed, g6_dev05_research_evaluator as ev
from scripts.audit_g6_dev05_evaluator_handoff import guard
from tests.preference_fixture import create, scene, target
from tests.response_fixtures import planning_fixture
from tests.test_g6_dev05_launcher_handoff import batch, kit, template
from tests.test_w5_reasoning_integration import permitted

owner = ev.owner
real_units = ev.sealed_units
CANARIES = ((3.123456, 1.234567, 20.123456), (1.234568, 1.876543, 19.765432))
SUBSTITUTE_COMMITMENTS = {
    "dev05-offline-20261206-01": "bc0a843e17795061ea18478313ebe87aaa54f3276b598c4e8329179968b98b0b",
    "dev05-offline-20261206-02": "d0ac0fd24866d4074a6e97c68552081803de825c0e1231d53edfef85a10aa027",
}


def fixture_goal(unit):
    index = list(owner.routing.UNITS).index(unit)
    return dict(zip(("following_margin_s", "comfort_jerk_mps3", "progress_speed_mps"), CANARIES[index]))


def substitute_units():
    return {u: (public, replace(binding, target_fingerprint=SUBSTITUTE_COMMITMENTS[u]))
            for u, (public, binding) in real_units().items()}


def stage(kit, sid):
    setup, _, anchors = kit
    slot = setup.slots[sid]
    cfg = ev.handoff.config_for(setup, slot, anchors)
    study = ev.public_study(cfg, slot)
    return cfg, ev.handoff.new_study_owner(setup.batch / "runs" / sid, cfg, study)


def pub(key):
    return key.public_key().public_bytes_raw()


def attestor(inbox, outbox, anchors):
    # spawn: only public anchors and a pipe cross into this process. Test keys never leave it.
    sys.addaudithook(guard)
    with inbox, outbox, patch.object(ev, "sealed_units", substitute_units):
        key = Ed25519PrivateKey.generate()
        outbox.send_bytes(pub(key))
        delegation = ev.Delegation(pub(key), inbox.recv_bytes())
        for sid in ev.public_catalog():
            assert inbox.recv_bytes().decode() == sid
            user = "audit-placeholder"
            opened = ev.open_on_owner(anchors, anchors.plan.parent / "runs" / sid, delegation,
                                      lambda unit: {user: fixture_goal(unit)})
            with pytest.raises(TypeError):
                pickle.dumps(opened)
            outbox.send_bytes(key.sign(opened.attestation))
            assert inbox.recv_bytes() == b"verified"
            rows = [dict(risk={"validity": "valid"}, outcome=dict(user_id=user, actual_jerk_mps3=0.8,
                    outcome_time_s=(i+1)/5, after=dict(ego_speed_mps=20., lead_x_m=40., ego_x_m=0.)))
                    for i in range(15)]
            score = opened.evaluator.score(user, rows, required_frames=15)
            event = opened.evaluator.feedback(user_id=user, decision_id="episode:0:frame:0",
                    source_snapshot={}, window_score=score, observed_at_s=3., query_index=0)
            outbox.send_bytes(owner.encode(event))


def prompt_probe(folder, cfg, event):
    """Capture serialized native fast-control and slow-preference request examples before any SDK."""
    user, = cfg["users"]
    folder.mkdir()
    _, writer = create(folder, protocol=cfg["protocol"], rule=cfg["update_rule"], users=[user])
    target(writer, user=user, decision_id=event.target_decision_id)
    writer.record_score(user, event.target_decision_id, scored_at_time_s=3.)
    assert writer.ingest(user, event.to_dict(), now_s=3.2)["status"] == "pending"
    snap = writer.snapshot(user, now_s=3.2, context_group_id="context-1")
    task = build_task(writer, snap, task_id="example", feedback_ids=[event.feedback_id])
    payloads = {}

    def capture(role, system, text):
        messages = [dict(role="system", content=system), dict(role="user", content=text)]
        payloads[role] = runtime.DevelopmentChatModel._request_kwargs(None, "gpt-5.2", messages, 2048, None)

    system, text = make_evidence_prompts({}, scene(), json.dumps(event.to_dict()))
    def fast(self, system, text):
        capture("fast", system, text)
        return {"longitudinal_bias_mps2": 0.}
    with patch.object(runtime.CloudChatModel, "complete_json", fast):
        formatter = object.__new__(runtime.DevelopmentChatModel)  # No client, transport or ledger.
        formatter.complete_bound_control(system, text + control_prompt(control_context(snap, "next")))

    class Slow:
        def complete_json(self, system, text):
            capture("slow", system, text)
            return permitted(json.loads(text)["task"])
    PreferenceReasoner(Slow(), mode=cfg["reasoning_mode"]).run(task, cache_context=snap.cache_context())
    assert event.feedback_id in payloads["slow"]["messages"][1]["content"]
    class Planner:
        def complete_json(self, system, text):
            capture("planning", system, text)
            return planning_fixture()
    plan = PlanningService(Planner(), cache_enabled=False)
    plan.plan(dataset="custom", driver_type="balanced", feedback=json.dumps(event.to_dict()), planning_interval=5,
              current_frame=16, time_horizon_s=3., recent_scene_summaries="", recent_safety_summaries="",
              recent_decision_summaries="", current_safety_snapshot="low", effective_snapshot=snap,
              cache_context=snap.cache_context())
    assert plan.last_error is None and event.feedback_id in payloads["planning"]["messages"][1]["content"]
    return payloads


def assert_private_absent(raw):
    assert not any(str(v).encode() in raw for group in CANARIES for v in group)
    assert not any(k in raw for k in (b'"losses"', b'"simulated_target"', b'"targets_by_unit"', b'hidden-targets.json'))


def receive(pipe):
    assert pipe.poll(15), "evaluator verification timed out"
    return pipe.recv_bytes()


def test_two_units_ten_owner_openings(kit, batch, monkeypatch, tmp_path):
    true_roster = ev.public_catalog()
    monkeypatch.setattr(ev, "sealed_units", substitute_units)
    setup, _, a = kit
    roster = ev.public_catalog()
    assert list(true_roster) == list(setup.roster) == list(roster)
    assert all(true_roster[s]["commitment"] != roster[s]["commitment"] for s in roster)
    ctx = multiprocessing.get_context("spawn")
    rx, child_out = ctx.Pipe(duplex=False)
    child_in, tx = ctx.Pipe(duplex=False)
    proc = ctx.Process(target=attestor, args=(child_in, child_out, a))
    proc.start()
    child_in.close()
    child_out.close()
    results = []
    raw = tmp_path / "verification-evidence"
    raw.mkdir()
    try:
        key = receive(rx)
        delegated = ev.delegation_message(a, key)
        delegation = ev.Delegation(key, batch[2].sign(delegated))
        tx.send_bytes(delegation.signature)
        for sid in roster:
            cfg, run = stage(kit, sid)
            with closing(run):
                tx.send_bytes(sid.encode())
                result = ev.verify_once(a, run, delegation, receive(rx))
                assert result == dict(status="VERIFIED_NO_DISPATCH", run_id=run.run_id, slot=sid)
                tx.send_bytes(b"verified")
                event = FeedbackEvent.parse(json.loads(receive(rx)))
                assert (event.user_id, event.dimension, event.direction, event.raw_text) == (
                    cfg["users"][0], "following_margin_s", 1 if sid in list(roster)[:5] else -1,
                    "controlled P1 signed feedback")
                assert_private_absent(owner.encode(event.to_dict()))
                payloads = prompt_probe(tmp_path / ("example-" + sid), cfg, event)
                assert_private_absent(owner.encode(payloads))
                assert all(roster[sid]["commitment"] not in json.dumps(p) for p in payloads.values())
                (raw / (sid + ".json")).write_bytes(owner.encode(payloads))
                assert set(p.name for p in run.path.iterdir()) == {".run.lock", "run_identity.json", ev.CLAIM}
                for p in run.path.iterdir():
                    assert_private_absent(p.read_bytes())
                record = json.loads((run.path / ev.CLAIM).read_bytes())
                results.append(dict(slot=sid, record=record, feedback_direction=event.direction,
                                    prompt_sha256={r:owner.digest(owner.encode(p)) for r,p in payloads.items()}))
        proc.join(10)
        assert proc.exitcode == 0
    finally:
        tx.close()
        rx.close()
        if proc.is_alive():
            proc.terminate()
        proc.join()
    assert proc.pid != os.getpid() and len({r["record"]["body"]["run_id"] for r in results}) == 10
    (raw / "receipts.json").write_bytes(owner.encode(dict(authority_key=a.authority_key.hex(),
          delegate_message=delegated.hex(), evaluator_pid=proc.pid, verifier_pid=os.getpid(), rows=results)))


@pytest.mark.parametrize("fault", ["alias","coordinate","resolver_error","disclosed_delegation","disclosed_signature",
    "authority_key","money_key","slot","unit","run_id","run_identity","context","commitment","plan","purpose",
    "draw","grant_binding","expired","modified_marker","started_sdk","closed","duplicate","unchanged_real_commitment"])
def test_refuse_before_clients(kit, batch, monkeypatch, fault):
    setup, _, a = kit
    if fault != "unchanged_real_commitment":
        monkeypatch.setattr(ev, "sealed_units", substitute_units)
    sid = next(iter(setup.roster))
    user = "audit-placeholder"
    _, run = stage(kit, sid)
    with closing(run):
        key = Ed25519PrivateKey.generate()
        public = pub(key)
        if fault in ("authority_key","money_key"):
            with pytest.raises(PermissionError):
                ev.delegation_message(a, pub(batch[2 if fault == "authority_key" else 3]))
            return
        delegated = ev.delegation_message(a, public)
        if fault == "disclosed_delegation":
            delegated = disclosed.delegation(a, public)
        delegation = ev.Delegation(public, batch[2].sign(delegated))
        def resolve(unit):
            if fault == "resolver_error":
                raise ValueError(str(fixture_goal(unit)))
            values = fixture_goal(unit)
            if fault == "coordinate":
                values["following_margin_s"] += .2
            return {"wrong" if fault == "alias" else user: values}
        if fault in ("resolver_error","alias","coordinate","unchanged_real_commitment","disclosed_delegation"):
            with pytest.raises(PermissionError) as exc:
                ev.open_on_owner(a, run.path, delegation, resolve)
            assert_private_absent(str(exc.value).encode())
        else:
            opened = ev.open_on_owner(a, run.path, delegation, resolve)
            body = json.loads(opened.attestation.split(b"attest\x00", 1)[1])
            if fault in body:
                body[fault] = "wrong"
            if fault == "grant_binding":
                body["delegation"] = "wrong"
            message = disclosed.message(body) if fault == "disclosed_signature" else ev._message(body)
            sig = key.sign(message)
            if fault == "started_sdk":
                (run.path / "requests.sqlite").touch()
            if fault == "closed":
                run.close()
            if fault == "expired":
                monkeypatch.setattr(owner.time, "time", lambda: batch[1]["expires_at"])
            if fault == "modified_marker":
                path = run.path / "run_identity.json"
                path.write_bytes(path.read_bytes() + b" ")
            if fault == "duplicate":
                ev.verify_once(a, run, delegation, sig)
            with pytest.raises((PermissionError, FileExistsError)):
                ev.verify_once(a, run, delegation, sig)
        assert (run.path / ev.CLAIM).exists() == (fault == "duplicate")
        assert (run.path / "requests.sqlite").exists() == (fault == "started_sdk")
        assert not (run.path / "evaluation").exists()


@pytest.mark.parametrize("other_index", [1, 5])
def test_genuine_signature_cannot_move_across_arm_or_unit(kit, batch, monkeypatch, other_index):
    monkeypatch.setattr(ev, "sealed_units", substitute_units)
    setup, _, anchors = kit
    key = Ed25519PrivateKey.generate()
    delegation = ev.Delegation(pub(key), batch[2].sign(ev.delegation_message(anchors, pub(key))))
    ids = list(setup.roster)
    with closing(stage(kit, ids[0])[1]) as first, closing(stage(kit, ids[other_index])[1]) as other:
        opened = ev.open_on_owner(anchors, first.path, delegation, lambda u: {"audit-placeholder": fixture_goal(u)})
        with pytest.raises(PermissionError):
            ev.verify_once(anchors, other, delegation, key.sign(opened.attestation))
        assert not (other.path / ev.CLAIM).exists()
