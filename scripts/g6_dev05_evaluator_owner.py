"""One-use evaluator receipts for the disconnected, disclosed DEV-05 workload only."""
from dataclasses import dataclass
import json
import os
from pathlib import Path

from responsivegpt.application.call_identity import semantic_hash
from responsivegpt.application.g6_cloud_runner import study_identity
from responsivegpt.application.run_identity import RunDirectory
from scripts import g6_dev05_launcher_handoff as handoff, provision_g6_dev05_money as owner
from scripts.check_g6_dev05_matched_entry import evaluator_identity, review


DOMAIN = b"ResponsiveGPT/DEV05/disclosed-evaluator-only/v1\x00"
CLAIM = "disclosed-evaluator-consumed.json"
# Distinct, published fixtures, not the two prospective target commitments.
GOALS = {
    "dev05-offline-20261206-01": "2c4aede566808ca1993a41505b57cae2969ce3774d024b8c1fcd503b2395df69",
    "dev05-offline-20261206-02": "658659bbd194fe74961b417f3a161fc05245e6028eff81d4f22be972fc99403e",
}


@dataclass(frozen=True)
class Receipt:
    anchors: handoff.Anchors
    evaluator_key: bytes
    delegation_signature: bytes
    signature: bytes


def delegation(a, key):
    return DOMAIN + b"delegate\x00" + owner.encode(dict(
        draw=review.prepared.RECEIPT, release=a.release_sha256, grant=a.grant_sha256,
        verifier=owner.digest(Path(__file__).read_bytes()), goals=GOALS, evaluator_key=key.hex()))


def checked_setup(a, sid, probe):
    if probe is None:
        return a.checked()
    from scripts.g6_dev05_sdk_supervisor import SDKProbe, sdk
    owner.require(type(probe) is SDKProbe and probe.anchors == a and probe.study_slot(sid),
                  "not the signed disconnected study workload")
    probe.schedule(a.plan, a.plan.with_name("authorization.json"))
    return sdk.checked_manifest(a)[0]


def public_request(a, cfg, targets, root, *, probe=None):
    """Independently reconstruct the receipt from public plan, fixture and native marker."""
    owner.require(type(a) is handoff.Anchors, "unknown evaluator authority")
    sid = cfg["g6_binding"]["slot_id"]
    setup = checked_setup(a, sid, probe)
    slot = setup.slots.get(sid)
    owner.require(slot is not None and cfg == handoff.config_for(setup, slot, a)
                  and root == root.resolve() == setup.batch/"runs"/sid, "foreign evaluator slot or config")
    raw = owner.receipt.read(root/"run_identity.json")
    marker = json.loads(raw)
    study = handoff.public_study(cfg, slot)
    expected = study_identity(cfg, study)
    owner.require(marker["identity"] == expected and marker["identity_hash"] == semantic_hash(expected),
                  "foreign evaluator run or study")
    uid, user = slot["unit_id"], cfg["users"][0]
    units = review.sealed_units()
    public, unit = units[uid]
    frozen, = study["phases"][-1]["context_groups"]
    owner.require(user == "audit-placeholder" and
                  set(GOALS.values()).isdisjoint(u.target_fingerprint for _,u in units.values())
                  and unit.evaluation_context == frozen and public["evaluation_initial"] == slot["evaluation_initial"],
                  "not the reviewed disclosed draw/context")
    identity = evaluator_identity(uid, GOALS[uid], unit=slot["unit_id"], user=user, targets=targets)
    body = dict(purpose="disclosed_evaluator_only", draw=review.prepared.RECEIPT, unit=uid,
                slot=sid, arm=slot["arm"], user=user, program=cfg["feedback_program"], context=frozen,
                plan=setup.g["plan_sha256"], release=a.release_sha256, grant=a.grant_sha256,
                run_id=marker["run_id"], run_identity=marker["identity_hash"], marker_sha256=owner.digest(raw),
                fixture_commitment=GOALS[uid], target_identity=identity)
    return slot, body


def expectation(a, owned, cfg, targets, *, probe=None):
    owner.require(type(owned) is RunDirectory and owned._lock is not None and not owned._lock.closed and
                  os.path.samestat(os.fstat(owned._lock.fileno()), (owned.path/".run.lock").stat()),
                  "native owner lock required")
    slot, body = public_request(a, cfg, targets, owned.path, probe=probe)
    owner.require((body["run_id"], body["run_identity"]) == (owned.run_id, owned.identity_hash),
                  "foreign evaluator run")
    return slot, body


def message(body):
    return DOMAIN + b"run\x00" + owner.encode(body)


def verify_receipt(receipt, body):
    owner.require(type(receipt) is Receipt and type(receipt.anchors) is handoff.Anchors, "missing evaluator receipt")
    a, key = receipt.anchors, receipt.evaluator_key
    owner.require(key != a.authority_key and key.hex() != json.loads(a.grant)["enrollment_public_key"],
                  "evaluator must not be the release or money signer")
    owner.check_signature(a.authority_key, delegation(a, key), receipt.delegation_signature)
    owner.check_signature(key, message(body), receipt.signature)


def consume(runner, owned, cfg, targets, receipt, *, probe=None):
    owner.require(type(receipt) is Receipt, "missing evaluator receipt")
    slot, body = expectation(receipt.anchors, owned, cfg, targets, probe=probe)
    verify_receipt(receipt, body)
    owner.require(runner is owner.routing.select(owner.routing.SCOPE, slot).runner_type(),
                  "foreign evaluator runner")
    root = owned.path
    owner.require({p.name for p in root.iterdir()} <= {".run.lock", "run_identity.json", CLAIM},
                  "evaluation already opened or run is not fresh")
    owner.new_file(root/CLAIM, owner.encode(dict(body=body, evaluator_key=receipt.evaluator_key.hex(),
                   delegation_signature=receipt.delegation_signature.hex(), signature=receipt.signature.hex())))
    owner.sync_dir(root)
