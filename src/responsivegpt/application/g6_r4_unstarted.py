"""Single-use supplement for exactly the four untouched arms of the stopped R4 unit."""
from pathlib import Path

from . import g6_r4_second_unit as second
from ..infrastructure.atomic_io import atomic_json

SCOPE = "G6_R4_UNIT2_NEVER_STARTED_FOUR_ONLY_NOT_G7"
DEST = Path("docs/plans/20261129_g6_r4_unit2_unstarted_v1/development-plan.json")
PARENT = "9019bac317ab566abb7c5f84cd7ad4e534a18a24eec9315e6168d0db4bd8b79d"
TERMINAL = "61374e3a5aa7aa515a55042cf89024743372617d1e1e12fe3239f09e163bb700"
START = "7ee73c269902de5fc0ac54c28b87ad8e8a53ce4a5e86dd68be045f4c54600ad8"
ENTRY_FILES = {
    "src/responsivegpt/application/g6_cloud_contract.py",
    "src/responsivegpt/interface/g6_cloud_development.py",
    "src/responsivegpt/application/g6_r4_unstarted.py",
}


def expected(root):
    parent = root / second.DISPATCH_DEST
    source = second.verified(parent, PARENT)
    batch = second.verified(parent.with_name("batch-status.json"), TERMINAL)
    start = second.verified(parent.with_name("batch-started.json"), START)
    runs = batch["runs"]
    if (start["plan_sha256"] != PARENT or batch["plan_sha256"] != PARENT or batch["pending"] != 0
            or [r["status"] for r in runs] != ["FAILED"] + ["NOT_STARTED_BATCH_STOP"] * 4
            or [r["slot_id"] for r in runs] != [s["slot_id"] for s in source["slots"]]):
        raise PermissionError("R4 parent is not the reviewed five-slot terminal batch")
    slots = []
    for slot in source["slots"][1:]:
        sid = slot["slot_id"]
        if any(p.exists() or p.is_symlink() for p in (parent.parent / "runs" / sid,
               parent.with_name(sid + ".started.json"), parent.with_name(sid + ".started.consumed.json"))):
            raise PermissionError("Source slot already claimed")
        slots.append(dict(slot, slot_id=sid + "__u1"))
    origin = dict(source_plan_sha256=PARENT, terminal_sha256=TERMINAL, started_sha256=START,
                  excluded_failed_slot=runs[0]["slot_id"], prior_ledger=runs[0]["cost"],
                  latest_end_epoch_s=start["started_epoch_s"] + source["budgets"]["max_wall_time_s"],
                  source_slot_ids=[r["slot_id"] for r in runs[1:]])
    return source, slots, origin


def validate(root, path, plan):
    source, slots, origin = expected(root)
    if (path != root / DEST or plan["slots"] != slots or plan["continuation"] != origin
            or any(plan[k] != source[k] for k in (
                "binding", "candidate", "stop_policy", "holdout_manifest", "split", "split_sha256",
                "targets", "targets_sha256", "exposure_index", "exposure_index_sha256"))
            or plan["budgets"] != dict(source["budgets"], max_attempts=2400, max_tokens=8000000, max_wall_time_s=7200)
            or plan["admission"] != dict(source["admission"], conditional_upper_usd="74.22", usd_cap="80.00")):
        raise PermissionError("Unapproved R4 supplemental schedule, budget or input")
    old = source["source_sha256"]
    new = plan["source_sha256"]
    if any(old.get(k) != new.get(k) for k in (old.keys() | new.keys()) - ENTRY_FILES):
        raise PermissionError("Original method, metric or runtime changed")


def prepare(root):
    from . import g6_cloud_contract as contract

    source, slots, origin = expected(root)
    path = root / DEST
    budgets = dict(source["budgets"], max_attempts=2400, max_tokens=8000000, max_wall_time_s=7200)
    rates = second.verified(root / second.RATES, second.RATES_SHA)["rates"]["undiscounted"]
    admission = dict(source["admission"], conditional_upper_usd=second.price_bound(
        budgets, source["binding"]["max_completion_tokens"], rates), usd_cap="80.00")
    plan = dict(source, execution_path=str(path), scope=SCOPE, slots=slots, continuation=origin,
                budgets=budgets, admission=admission, source_sha256=contract.source_hashes())
    validate(root, path, plan)
    path.parent.mkdir(exist_ok=False)
    for key in ("split", "targets", "exposure_index"):
        p = (root / second.DISPATCH_DEST).with_name(source[key])
        second.verified(p, source[key + "_sha256"])
        member = path.with_name(source[key])
        with member.open("xb") as stream:
            stream.write(p.read_bytes())
        member.chmod(0o400 if key == "targets" else 0o444)
    atomic_json(path, plan)
    path.chmod(0o444)
    contract.validate_plan(path)
    return dict(plan=str(path), sha256=contract.sha(path), slots=len(slots), admission=admission,
                budgets=budgets, latest_end_epoch_s=origin["latest_end_epoch_s"], model_calls=0)
