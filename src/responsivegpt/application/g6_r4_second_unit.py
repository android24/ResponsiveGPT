"""Offline admission of the one reviewed successor. An admitted plan is not billable consent."""
from copy import deepcopy
from decimal import Decimal, ROUND_CEILING
import hashlib
import json
from pathlib import Path

from ..domain.preference_state import content_hash
from ..infrastructure.atomic_io import atomic_json


SCOPE = "G6_R4_SECOND_COSTED_DEVELOPMENT_UNIT_ONLY_NOT_G7"
UNIT = "dev-cloud-r4-0002"
DESIGN = Path("docs/plans/20261129_g6_r4_one_unit_costed_v1/draft.json")
DESIGN_SHA = "fdc772e161430a863bfa8586358055ceb2041c9a827e08e972a5515f1299cc3f"
DEST = Path("docs/plans/20261129_g6_r4_unit2_admission_v1/development-plan.json")
DISPATCH_DEST = Path("docs/plans/20261129_g6_r4_unit2_dispatch_v1/development-plan.json")
DISPATCH = "LOCAL_DISPATCH_BUDGET_SETTLEMENT_VARIANCE_ACCEPTED"
OLD = Path("docs/plans/20261127_g6_r4_cloud_development_v2/development-plan.json")
FRESH = Path("docs/verification/20261129_g6_clarify_fresh_v1/development-exposure.json")
TARGET = "a56de5a97537fd71fae1583d41ab7d23b06df8b9d45bc47a1e0a2a70750a1383"
INPUT_LOCK = "c0824cde1c9d7fa15a8dd56d451277202db32ef768af8a94c873bd2014f24e82"
RATES = Path("docs/verification/20261129_g6_r4_spend_decision_v1/rates.json")
RATES_SHA = "53dbcfc9bb3f6de60d7d89df00339920b47dfacfc8fa5534e5cac37d10875c83"
USD_CAP = Decimal("100")


def verified(path, digest):
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != digest:
        raise PermissionError("R4 reviewed input changed: " + path.name)
    return json.loads(data)


def price_bound(caps, per_chat, rates):
    """Worst case: every attempt is chat, no input is discounted, output is most expensive."""
    a, t = caps["max_attempts"], caps["max_tokens"]
    if any(type(x) != int or x <= 0 for x in (a, t, per_chat)):
        raise PermissionError("Invalid R4 resource limit")
    ri, rc, ro = map(Decimal, rates)
    if not ro >= ri >= rc >= 0:
        raise PermissionError("Unsupported R4 rate ordering")
    out = min(t, a * per_chat)
    amount = ((t-out)*ri + out*ro) / 1_000_000
    if amount > USD_CAP:
        raise PermissionError("R4 prospective cost exceeds USD 100")
    return str(amount.quantize(Decimal("0.01"), rounding=ROUND_CEILING))


def projection(plan, split, index, targets):
    fields = ("binding", "slots", "budgets", "stop_policy", "holdout_manifest", "candidate")
    return content_hash([*[plan[k] for k in fields], split, index, targets])


def validate(root, path, plan, split, index, targets):
    if path not in (root / DEST, root / DISPATCH_DEST) or projection(plan, split, index, targets) != INPUT_LOCK:
        raise PermissionError("R4 second-unit path, matched inputs or immutable limits changed")
    d = verified(root / DESIGN, DESIGN_SHA)
    rates = verified(root / RATES, RATES_SHA)["rates"]["undiscounted"]
    amount = price_bound(plan["budgets"], plan["binding"]["max_completion_tokens"], rates)
    if (plan["admission"] != policy(amount, dispatch=path == root / DISPATCH_DEST) or d["budget_preference_USD"] != USD_CAP
            or d["development_exposure"]["target_fingerprint"] != TARGET):
        raise PermissionError("R4 second-unit spend policy changed")


def policy(amount, *, dispatch=False):
    return dict(design_sha256=DESIGN_SHA, rate_card_sha256=RATES_SHA, usd_cap="100.00",
                conditional_upper_usd=amount, dispatch_status=DISPATCH if dispatch else "HOLD_UNVERIFIED_ACCOUNT_LIMIT")


def require_dispatch_clearance(plan):
    if plan.get("scope") == SCOPE and plan.get("admission",{}).get("dispatch_status") != DISPATCH:
        # There is no reviewed account-side stop or all-inclusive tariff evidence yet.
        # Plan fields and approval text are not independent evidence of either.
        raise PermissionError("R4 second-unit dispatch blocked: USD 100 account limit/terms not verified")


def check_reserved_spend(db):
    # Integer quarter-microdollars: $1.75/M input and $14/M output. No cache discount.
    # The journal already includes the proposed request when this hook runs.
    cost = 0
    for reservation, usage, status in db.execute(
            "SELECT reservation,usage,usage_status FROM attempts WHERE model='gpt-5.2'"):
        if status == "known":
            u = json.loads(usage)
            prompt, total = u["prompt_tokens"], u["total_tokens"]
            cost += 7 * prompt + 56 * (total - prompt)
        else:
            out = min(reservation, 2048)
            cost += 7 * (reservation-out) + 56 * out
    if cost > 20 * 4_000_000:
        raise PermissionError("R4 per-slot dispatch budget exceeded, including open reservations")
    return cost


def inputs(root, archive):
    from scripts.prepare_g6_holdout import generate_units

    d = verified(root / DESIGN, DESIGN_SHA)
    old = verified(archive / OLD, d["previous_plan_sha256"])
    folder = archive / OLD.parent
    prior = verified(folder / old["exposure_index"], d["previous_index_sha256"])
    base = verified(folder / old["split"], d["previous_split_sha256"])
    recent = verified(root / FRESH, d["additional_exposure_sha256"])
    index = {k: prior[k] for k in ("holdout_manifest", "holdout_target_fingerprints", "holdout_context_fingerprints")}
    for field, unit_field in (("target_fingerprints","target_fingerprint"),("context_fingerprints","context_fingerprints")):
        seen = set(prior[field])
        for u in base["units"] + recent["units"]:
            value = u[unit_field]
            seen.update(value if isinstance(value, list) else [value])
        index[field] = sorted(seen)
    units, rejected = generate_units(capacity=1, seed=d["seed"], bounds=base["prior"],
            excluded_targets=set(index["target_fingerprints"]+index["holdout_target_fingerprints"]),
            excluded_contexts=set(index["context_fingerprints"]+index["holdout_context_fingerprints"]))
    u, = units
    if (rejected or u["target_fingerprint"] != TARGET or
            u["context_fingerprints"] != d["development_exposure"]["context_fingerprints"] or
            any(u[k] != d[k] for k in ("adaptation_initial","evaluation_initial"))):
        raise PermissionError("R4 first draw no longer reproduces the registered unit")
    user = "controlled-" + UNIT
    split = dict(base, seed=d["seed"], units=[dict(unit_id=UNIT, user_id=user,
            **{k:u[k] for k in ("adaptation_initial","evaluation_initial","target_fingerprint","context_fingerprints")})])
    targets = dict(targets_by_unit={UNIT:{user:u["simulated_target"]}})
    slots = deepcopy(old["slots"])
    for s in slots:
        s.update(unit_id=UNIT, slot_id=UNIT+"__"+s["arm"], evaluation_initial=u["evaluation_initial"])
        s["public_execution"].update(initial=u["adaptation_initial"], users=[user])
    common = {k: old[k] for k in ("binding","budgets","stop_policy","holdout_manifest","candidate")}
    common["slots"] = slots
    return common, split, index, targets


def prepare(root, archive, *, dispatch=False):
    from . import g6_cloud_contract as contract

    path = root / (DISPATCH_DEST if dispatch else DEST)
    if dispatch:
        previous = root / DEST
        verified(previous, "144554ca692194c149fb3f90f6a8562c5d2b542b7df00074537d64c3a72be0f2")
        if any(previous.with_name(n).exists() for n in ("runs","authorization.json","batch-started.json","batch-status.json")):
            raise PermissionError("Previous second-unit plan not unused; no replacement or retry")
    common, split, index, targets = inputs(root, archive)
    rates = verified(root / RATES, RATES_SHA)["rates"]["undiscounted"]
    plan = dict(common, schema_version=contract.VERSION, scope=SCOPE, execution_path=str(path),
                real_model_calls_authorized=False, status="PREPARED_NO_INFERENCE", source_sha256=contract.source_hashes(),
                admission=policy(price_bound(common["budgets"],common["binding"]["max_completion_tokens"],rates), dispatch=dispatch))
    validate(root, path, plan, split, index, targets)
    path.parent.mkdir(exist_ok=False)
    for key, name, value in (("split","development-split.json",split),("exposure_index","exposure-index.json",index),
                             ("targets","evaluation-inputs.json",targets)):
        member = path.parent / name
        atomic_json(member,value)
        member.chmod(0o400 if key=="targets" else 0o444)
        plan[key], plan[key+"_sha256"] = name, contract.sha(member)
    atomic_json(path,plan)
    path.chmod(0o444)
    contract.validate_plan(path)
    return dict(status="PENDING_EXACT_AUTHORIZATION" if dispatch else "OFFLINE_ADMITTED_DISPATCH_BLOCKED", path=str(path), plan_sha256=contract.sha(path),
                slots=len(plan["slots"]), admission=plan["admission"], model_calls=0)
