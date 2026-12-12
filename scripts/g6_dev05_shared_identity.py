"""Read-only DEV-05 identity match. No signing, target opening, SDK lease or dispatch."""
from dataclasses import dataclass
import json
import os
from pathlib import Path

from responsivegpt.application import g6_sdk_release as sdk
from responsivegpt.application.call_identity import semantic_hash
from responsivegpt.application.run_identity import RunDirectory
from scripts import g6_dev05_research_evaluator as ev
from scripts.g6_dev05_launcher_handoff import Anchors, config_for, owner, require

DOMAIN = b"ResponsiveGPT/DEV05/public-run-identity/evaluator/v1\x00"


@dataclass(frozen=True)
class SDKReferences:
    """Detached copies of native SDK release and enrollment records. No runtime authority."""
    release: bytes
    policy: bytes
    enrollment: bytes
    enrollment_signature: bytes


def _object(raw):
    def unique(pairs):
        result = dict(pairs)
        require(len(result) == len(pairs), "ambiguous identity record")
        return result

    obj = json.loads(raw, object_pairs_hook=unique)
    require(isinstance(obj, dict), "expected identity record")
    return obj


def _hex(value, length):
    return type(value) is str and len(value) == length and all(c in "0123456789abcdef" for c in value)


def _binding(anchors, root, refs, evaluator_key):
    require(type(anchors) is Anchors and type(refs) is SDKReferences, "pinned SDK references required")
    root = Path(root)
    _object(anchors.grant)
    # OwnerSetup only checks the detached grant, plan, public routing and clock. Never provision.
    setup = owner.OwnerSetup(anchors.plan, anchors.grant, anchors.grant_signature,
                             authority_key=anchors.authority_key, grant_sha256=anchors.grant_sha256)
    g = setup.g
    require(type(evaluator_key) is bytes and len(evaluator_key) == 32
            and len({evaluator_key, setup.key, anchors.authority_key}) == 3, "independent pinned keys required")
    plan = _object(sdk.pinned(anchors.plan, g["plan_sha256"]))
    contract = sdk.manifest_contract()
    require(set(plan) == {"scope", "binding", "slots", "execution"} and
            owner.encode(plan["execution"]) == owner.encode(contract), "not the native SDK execution manifest")
    catalog = ev.public_catalog()
    slots = plan["slots"]
    require([s["slot_id"] for s in slots] == list(catalog) and all(
        owner.digest(owner.encode(s)) == catalog[s["slot_id"]]["public_slot_sha256"] for s in slots
    ), "public roster order or slot changed")
    sid = root.name
    require(sid in catalog and root == root.resolve() == setup.batch/"runs"/sid, "foreign run location")
    row, slot = catalog[sid], setup.slots[sid]

    # Mirror only the public identity assertions in checked_manifest and enrollment.verify.
    # Verifying these detached bytes never checks a money balance or consumes a role lease.
    require(_hex(anchors.policy_sha256, 64) and owner.digest(refs.release) == anchors.release_sha256,
            "foreign SDK release reference")
    owner.check_signature(anchors.authority_key, sdk.DOMAIN + refs.release, anchors.release_signature)
    expected_release = dict(purpose=sdk.PURPOSE, plan_sha256=g["plan_sha256"], grant_sha256=anchors.grant_sha256,
                            policy_sha256=anchors.policy_sha256, not_before=g["not_before"], expires_at=g["expires_at"])
    require(owner.encode(_object(refs.release)) == owner.encode(expected_release), "foreign SDK release identity")
    require(owner.digest(refs.policy) == anchors.policy_sha256, "foreign policy reference")
    policy = _object(refs.policy)
    book_id, file_id = policy.get("book_id"), policy.get("local_book_file")
    require(_hex(book_id, 32) and isinstance(file_id, list) and len(file_id) == 2 and
            all(type(v) is int and v >= 0 for v in file_id) and
            owner.encode(policy) == owner.encode(dict(setup.base,book_id=book_id,local_book_file=file_id)),
            "foreign policy identity")
    marker_raw = owner.receipt.read(root/"run_identity.json")
    marker = _object(marker_raw)
    run_id = marker.get("run_id")
    cfg = config_for(setup, slot, anchors)
    study = ev.public_study(cfg, slot)
    identity = ev.study_identity(cfg, study)
    identity_hash = semantic_hash(identity)
    expected_marker = dict(version="run_identity_v1", run_id=run_id, identity=identity, identity_hash=identity_hash)
    require(_hex(run_id, 32) and owner.encode(marker) == owner.encode(expected_marker) and
            study["phases"][-1]["context_groups"] == [row["context"]], "foreign native study or marker")
    owner.check_signature(setup.key, owner.receipt.DOMAIN + refs.enrollment, refs.enrollment_signature)
    record = _object(refs.enrollment)
    expected_enrollment = dict(version="g6_slot_enrollment_v2", plan_sha256=g["plan_sha256"],
        policy_sha256=anchors.policy_sha256, unit_id=row["unit"], slot_id=sid, arm=row["arm"],
        run_id=run_id, identity_hash=identity_hash, book_id=book_id,
        not_before=g["not_before"], expires_at=g["expires_at"])
    require(owner.encode(record) == owner.encode(expected_enrollment),
            "foreign SDK enrollment identity")
    return dict(**row, schema="dev05_public_run_identity_v1", purpose="verify_identity_only_no_dispatch",
                plan_sha256=g["plan_sha256"], draw_sha256=contract["draw_sha256"],
                run_id=run_id, identity_hash=identity_hash, marker_sha256=owner.digest(marker_raw),
                sdk_release_sha256=anchors.release_sha256, enrollment_sha256=owner.digest(refs.enrollment),
                evaluator_key=evaluator_key.hex(), verifier_sha256=owner.digest(Path(__file__).read_bytes()))


def evaluator_message(anchors, root, refs, *, evaluator_key):
    """Evaluator re-reads public records locally; it needs neither a writer lock nor a target."""
    return DOMAIN + owner.encode(_binding(anchors, root, refs, evaluator_key))


def owned_binding(anchors, owned, refs, evaluator_key):
    """Bind the public statement to the still-held native run lock."""
    require(type(owned) is RunDirectory and owned._lock is not None and not owned._lock.closed and
            os.path.samestat(os.fstat(owned._lock.fileno()), (owned.path/".run.lock").lstat()),
            "native run lock not owned")
    body = _binding(anchors, owned.path, refs, evaluator_key)
    require((body["run_id"],body["identity_hash"]) == (owned.run_id,owned.identity_hash), "foreign native owner")
    return body


def verify_shared_identity(anchors, owned, refs, *, evaluator_key, evaluator_signature):
    """Caller pins anchors and evaluator key independently, never from the submitted proof."""
    body = owned_binding(anchors,owned,refs,evaluator_key)
    message = DOMAIN + owner.encode(body)
    owner.check_signature(evaluator_key, message, evaluator_signature)
    return dict(status="IDENTITY_MATCHED_NO_DISPATCH", dispatchable=False, slot=owned.path.name,
                run_id=owned.run_id, statement_sha256=owner.digest(message))
