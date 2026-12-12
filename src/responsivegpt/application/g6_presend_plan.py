"""Native G6 transport integration, restricted to one disclosed mechanical fixture."""
from contextvars import ContextVar
from importlib.metadata import version
import json
from pathlib import Path
import platform

from .g6_r4_second_unit import verified

SCOPE = "G6_R4_PRESEND_FIVE_ARM_OFFLINE_QUALIFICATION_V1"
PREFIX = "dev-cloud-r4-presend-fixture__"
ROLE = "DISCLOSED_ENGINEERING_FIXTURE_NOT_A_RESEARCH_SAMPLE"
SEAL = "docs/verification/20261129_g6_presend_v1/manifest.json"
DIGEST = "1e14394bada18cac5c3b49a97a77891ad9fa4aaa46ad4c57418733596bad034b"
ADAPTER = "scripts/g6_presend_transport.py"
POLICY = "docs/plans/20261129_g6_presend_v1/transport-policy.json"
REFERENCE = "runs/g6_r4_unit2_reconcile_v1/legacy-bridge-b"
INDEX = "docs/verification/20261109_g6_cloud_entry_v1/offline-final/fixtures/g6_cloud_raw/full_history_direct/declared-inputs/exposure-index.json"
PUBLIC_SPLIT = "docs/plans/20261129_g6_presend_integration_v1/development-split.json"
SPLIT_SHA = "b9247cf017f32f10b557300cbc21ab0d333595d30188bea672810de3086a1c7e"
TARGETS_SHA = "9242ab2bc670dc3d0678afabd01f323c04a31b894ed8bf035399b9cadb257804"
INDEX_SHA = "18405c8a901edfa57a2bc6bd299c1f90b7a387dca867b0a9cb0547dfb7c25414"
UID = "dev-cloud-r4-0001"
USER = "controlled-" + UID
fixture_context = ContextVar("g6_presend_fixture_context", default=None)


def identity(root):
    from .g6_cloud_contract import sha
    seal = verified(root/SEAL, DIGEST)
    runtime = dict(python=platform.python_version(), **{k:version(k) for k in ("openai","httpx","httpcore")})
    if runtime != seal["runtime"] or any(sha(root/k) != seal["inputs"][k] for k in (ADAPTER,POLICY)):
        raise PermissionError("Unqualified pre-send adapter, policy or runtime")
    return dict(qualification_sha256=DIGEST, adapter_sha256=seal["inputs"][ADAPTER],
                policy_sha256=seal["inputs"][POLICY], runtime=runtime, roles=["fast","slow"],
                cloud_inference_allowed=False, per_arm_dispatch_guard_usd=20)


def fixture_inputs(root):
    declared = verified(root/REFERENCE/"declared.json", "aaaefe96f12d9843fb2026621fcc8d8a37dfa452e89e67b099704d173d570f5f")
    cfg = verified(root/REFERENCE/"full/config.json", "5e065040a5627dc508e8388c1ceae403ea395f75bd2774a3bbdd8c70f5570052")
    index = verified(root/INDEX, INDEX_SHA)
    return declared["mechanical_inputs"], cfg["g6_binding"]["binding"], index


def validate(root, plan, split, exposure, targets):
    from .g6_matched_controls_v2 import ARMS
    original, binding, index = fixture_inputs(root)
    unit = {k:v for k,v in original.items() if k != "simulated_target"}
    if ((plan["split_sha256"],plan["targets_sha256"],plan["exposure_index_sha256"]) !=
            (SPLIT_SHA,TARGETS_SHA,INDEX_SHA) or plan["holdout_manifest"] != index["holdout_manifest"]
            or plan["presend"] != identity(root) or plan["binding"] != binding or exposure != index
            or split["role"] != ROLE or split["independent_units"] != 0 or split["seed"] is not None
            or split["units"] != [dict(unit,unit_id=UID,user_id=USER)]
            or targets != {"targets_by_unit":{UID:{USER:original["simulated_target"]}}}
            or [s["slot_id"] for s in plan["slots"]] != [PREFIX+a for a in ARMS]
            or any(s["public_execution"]["run_limits"] != dict(max_attempts=600,max_tokens=2000000,stop_on_unresolved=True)
                   for s in plan["slots"])):
        raise PermissionError("Pre-send fixture identity, schedule, runtime or budget drift")


def no_paid_entry(plan):
    if plan["scope"] == SCOPE:
        raise PermissionError("Offline transport qualification has no cloud dispatch or approval")


def fixture_ticket(path, ticket):
    from .g6_cloud_contract import sha, validate_plan
    plan = validate_plan(path)
    ctx = fixture_context.get()
    if (plan["scope"] != SCOPE or not ctx or Path(path).resolve() != ctx[0]
            or Path(ticket).is_symlink() or Path(ticket).resolve() != ctx[0].with_name("offline-fixture.json")):
        raise PermissionError("No bound offline fixture")
    data = json.loads(Path(ticket).read_bytes())
    if data != dict(plan_sha256=sha(path),cloud_inference_allowed=False):
        raise PermissionError("Wrong offline fixture identity")
    return plan,data
