"""Verify-only research evaluator handoff. No target-file reader, signer, SDK or dispatch."""
from dataclasses import dataclass, field
import json
import os
from pathlib import Path
import sys

from responsivegpt.application.call_identity import semantic_hash
from responsivegpt.application.g6_cloud_runner import public_study, study_identity
from responsivegpt.application.run_identity import RunDirectory
from responsivegpt.simulation import feedback_evaluator
from scripts import check_g6_dev05_native_routing_v2 as native
from scripts import g6_dev05_launcher_handoff as handoff
from scripts.audit_g6_dev05_arm_bindings import sealed_units
from scripts.check_g6_dev05_matched_entry import evaluator_identity
from scripts.g6_dev05_launcher_handoff import owner, require


DOMAIN = b"ResponsiveGPT/DEV05/research-evaluator-verify-only/v1\x00"
CLAIM = "research-evaluator-verified.json"


@dataclass(frozen=True)
class Delegation:
    public_key: bytes
    signature: bytes


def public_catalog():
    """Rebuild the roster from pinned public documents, never from learner-supplied hashes."""
    units = sealed_units()
    rows = {}
    for _, _, slot in native.inputs():
        unit, arm, sid = slot["unit_id"], slot["arm"], slot["slot_id"]
        public, binding = units[unit]
        require(binding.public_hash == owner.routing.UNITS[unit] and binding.unit == unit and
                public["evaluation_initial"] == slot["evaluation_initial"], "foreign public draw")
        rows[sid] = dict(unit=unit, arm=arm, slot=sid, user=slot["public_execution"]["users"][0],
                         context=binding.evaluation_context, commitment=binding.target_fingerprint,
                         public_slot_sha256=owner.digest(owner.encode(slot)))
    require(list(rows) == [u + "__" + a for u in owner.routing.UNITS for a in owner.routing.ARMS]
            and len({r["commitment"] for r in rows.values()}) == 2, "incomplete public draw")
    return rows


def _delegate_message(anchors, key, catalog):
    return DOMAIN + b"delegate\x00" + owner.encode(dict(
        verifier=owner.digest(Path(__file__).read_bytes()), evaluator=owner.digest(Path(feedback_evaluator.__file__).read_bytes()),
        draw=native.review.prepared.RECEIPT, roster=owner.digest(owner.encode(catalog)),
        plan=owner.digest(owner.receipt.read(anchors.plan)), release=anchors.release_sha256,
        grant=anchors.grant_sha256, evaluator_key=key.hex()))


def delegation_message(anchors, key):
    require(type(anchors) is handoff.Anchors, "missing independent no-send trust")
    setup = anchors.checked()
    require(type(key) is bytes and len(key) == 32 and key not in (anchors.authority_key, setup.key),
            "independent evaluator key required")
    return _delegate_message(anchors, key, public_catalog())


def _challenge(anchors, root, delegation):
    require(type(anchors) is handoff.Anchors and type(delegation) is Delegation, "missing verification authority")
    setup = anchors.checked()
    roster = public_catalog()
    key = delegation.public_key
    require(type(key) is bytes and len(key) == 32 and key not in (anchors.authority_key, setup.key),
            "independent evaluator key required")
    delegated = _delegate_message(anchors, key, roster)
    owner.check_signature(anchors.authority_key, delegated, delegation.signature)
    root = Path(root)
    sid = root.name
    require(sid in roster and root == root.resolve() == setup.batch / "runs" / sid, "foreign evaluation slot")
    require(list(setup.slots) == list(roster) and all(
        owner.digest(owner.encode(slot)) == roster[k]["public_slot_sha256"] for k, slot in setup.slots.items()
    ), "public slot mismatch")
    row, slot = roster[sid], setup.slots[sid]
    require({p.name for p in root.iterdir()} == {".run.lock", "run_identity.json"}, "run already used or not fresh")
    raw = owner.receipt.read(root / "run_identity.json")
    marker = json.loads(raw)
    cfg = handoff.config_for(setup, slot, anchors)
    study = public_study(cfg, slot)
    identity = study_identity(cfg, study)
    require(set(marker) == {"version", "run_id", "identity", "identity_hash"} and
            marker["version"] == "run_identity_v1" and type(marker["run_id"]) is str and
            len(marker["run_id"]) == 32 and all(c in "0123456789abcdef" for c in marker["run_id"]) and
            study["phases"][-1]["context_groups"] == [row["context"]] and
            marker["identity"] == identity and marker["identity_hash"] == semantic_hash(identity),
            "wrong frozen context or native study identity")
    return dict(**row, purpose="verify_research_evaluator_no_dispatch", program="P1",
                plan=setup.g["plan_sha256"], draw=native.review.prepared.RECEIPT,
                delegation=owner.digest(delegated), run_id=marker["run_id"], run_identity=marker["identity_hash"],
                marker_sha256=owner.digest(raw))


def _message(body):
    return DOMAIN + b"attest\x00" + owner.encode(body)


@dataclass(frozen=True)
class OwnerEvaluation:
    """Local to the evaluator process. Only the detached signature may attest this opening."""
    attestation: bytes
    evaluator: feedback_evaluator.ControlledEvaluator = field(repr=False)

    def __reduce__(self):
        raise TypeError("owner evaluation cannot cross a process boundary")


def open_on_owner(anchors, root, delegation, resolve_unit):
    """Evaluator side only. Build P1 from the same checked coordinates that the owner attests."""
    body = _challenge(anchors, root, delegation)
    try:
        targets = {u: dict(v) for u, v in resolve_unit(body["unit"]).items()}
        evaluator_identity(body["unit"], body["commitment"], unit=body["unit"], user=body["user"], targets=targets)
        evaluator = feedback_evaluator.ControlledEvaluator(targets, program="P1")
    except Exception:
        # A resolver error can contain coordinates; never propagate its text to a shared log.
        raise PermissionError("evaluator did not open the committed target") from None
    return OwnerEvaluation(_message(body), evaluator)


def verify_once(anchors, owned, delegation, signature):
    """Learner/supervisor side: no coordinates, resolver or evaluator object cross this interface."""
    require(type(owned) is RunDirectory and owned._lock is not None and not owned._lock.closed and
            os.path.samestat(os.fstat(owned._lock.fileno()), (owned.path / ".run.lock").stat()),
            "active native run owner required")
    body = _challenge(anchors, owned.path, delegation)
    require((body["run_id"], body["run_identity"]) == (owned.run_id, owned.identity_hash), "wrong native run")
    owner.check_signature(delegation.public_key, _message(body), signature)
    record = dict(body=body, evaluator_key=delegation.public_key.hex(), signature=signature.hex(),
                  delegation_signature=delegation.signature.hex())
    owner.new_file(owned.path / CLAIM, owner.encode(record))
    owner.sync_dir(owned.path)
    return dict(status="VERIFIED_NO_DISPATCH", run_id=owned.run_id, slot=body["slot"])


if __name__ == "__main__":
    if sys.argv[1:] != ["--catalog"]:
        raise SystemExit("Only --catalog is supported; this tool cannot dispatch.")
    sys.addaudithook(native.guard)
    print(json.dumps(public_catalog(), indent=2))
