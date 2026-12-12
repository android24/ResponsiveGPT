"""Detached per-slot enrollment verification. No signing, provisioning, or live admission."""
from dataclasses import dataclass
from hashlib import sha256
import json
from pathlib import Path
import time

from .call_identity import semantic_hash


class MoneyHold(PermissionError):
    pass


def require(ok, reason):
    if not ok:
        raise MoneyHold(reason)


RECEIPT = "dev05-money-enrollment.json"
SIGNATURE = "dev05-money-enrollment.sig"
DOMAIN = b"ResponsiveGPT/DEV05/slot-enrollment/v2\x00"


@dataclass(frozen=True)
class ReceiptTrust:
    """Supplied by a trusted caller, never inferred from the run config or batch files."""
    policy_sha256: str
    public_key: bytes

    def __post_init__(self):
        require(type(self.policy_sha256) is str and len(self.policy_sha256) == 64
                and all(c in "0123456789abcdef" for c in self.policy_sha256)
                and type(self.public_key) is bytes and len(self.public_key) == 32, "invalid receipt anchor")


def read(path):
    require(path == path.resolve() and path.is_file(), "missing or redirected " + path.name)
    return path.read_bytes()


@dataclass(frozen=True)
class Enrollment:
    folder: Path
    digest: str
    signature: bytes
    marker_digest: str
    start: int
    end: int

    def check_current(self):
        require(self.start <= time.time() < self.end, "enrollment expired or not yet valid")
        require(sha256(read(self.folder/RECEIPT)).hexdigest() == self.digest and
                read(self.folder/SIGNATURE) == self.signature, "enrollment changed")
        require(sha256(read(self.folder/"run_identity.json")).hexdigest() == self.marker_digest,
                "run marker changed")


def verify(trust, *, folder, config, slot, ledger, policy):
    # Optional dependency: other G6 routes never construct this verifier.
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

    raw, sig = read(folder/RECEIPT), read(folder/SIGNATURE)
    try:
        Ed25519PublicKey.from_public_bytes(trust.public_key).verify(sig, DOMAIN + raw)
    except (ValueError, InvalidSignature) as exc:
        raise MoneyHold("invalid enrollment signature") from exc
    body = json.loads(raw)
    raw_marker = read(folder/"run_identity.json")
    marker = json.loads(raw_marker)
    require(marker["version"] == "run_identity_v1" and marker["identity"]["config"] == config
            and (marker["run_id"], marker["identity_hash"]) == (ledger.run_id, ledger.identity_hash)
            and semantic_hash(marker["identity"]) == ledger.identity_hash, "foreign run marker")
    require([tuple(row) for row in ledger.db.execute("SELECT run_id,identity_hash FROM owner")] ==
            [(ledger.run_id, ledger.identity_hash)], "foreign native ledger")
    start, end = body.get("not_before"), body.get("expires_at")
    require(type(start) is int and type(end) is int and start < end, "invalid enrollment validity")
    expected = dict(version="g6_slot_enrollment_v2", plan_sha256=policy["plan_sha256"],
                    policy_sha256=trust.policy_sha256, unit_id=slot["unit_id"], slot_id=slot["slot_id"],
                    arm=slot["arm"], run_id=ledger.run_id, identity_hash=ledger.identity_hash,
                    book_id=policy["book_id"], not_before=start, expires_at=end)
    require(body == expected, "foreign enrollment")
    result = Enrollment(folder, sha256(raw).hexdigest(), sig, sha256(raw_marker).hexdigest(), start, end)
    result.check_current()
    return result
