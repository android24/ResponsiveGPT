"""Reserve the first fresh development draw. Not a cloud plan or an authorization."""
import argparse
import json
from pathlib import Path
import sys


ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "scripts"))
import prepare_g6_holdout as sampler


SEED = "ResponsiveGPT|G6|R4-source-time-window|second-development-unit|20261129"
UNIT = "dev-cloud-r4-0002"
OLD = "066107ba27bf43b3371de0a3c61862dbb13e7d03a474ad8fd170610a34542877"
FRESH = "1023b9cc7af26224d2fa1dc56e947274aa1372b9c2448401602a2a755f3f1f57"


def check(ok, message):
    if not ok:
        raise ValueError(message)


def read(path, pin):
    check(sampler.sha(path) == pin, "digest mismatch: " + path.name)
    return json.loads(path.read_bytes())


def draft(archived):
    plan = read(archived, OLD)
    index = read(archived.parent / plan["exposure_index"], plan["exposure_index_sha256"])
    split = read(archived.parent / plan["split"], plan["split_sha256"])
    recent = read(ROOT / "docs/verification/20261129_g6_clarify_fresh_v1/development-exposure.json", FRESH)
    t, c = set(index["target_fingerprints"]), set(index["context_fingerprints"])
    for u in split["units"] + recent["units"]:
        t.add(u["target_fingerprint"])
        c.update(u["context_fingerprints"])
    ht, hc = set(index["holdout_target_fingerprints"]), set(index["holdout_context_fingerprints"])
    check((len(ht), len(hc)) == (256,768) and not (t & ht or c & hc), "reserved universe overlap")
    check(sampler.sha(ROOT / "scripts/prepare_g6_holdout.py") ==
          "52e94cf59b6f0fb6f313ba1c2ba5d24460cc067bbb00600cb6ad7fcdfd13e586", "sampler drift")
    draws, rejects = sampler.generate_units(capacity=1, seed=SEED, bounds=split["prior"],
                                             excluded_targets=t|ht, excluded_contexts=c|hc)
    u, = draws
    check(not rejects and u["target_fingerprint"] not in t|ht and
          len(set(u["context_fingerprints"])) == 3 and not set(u["context_fingerprints"]) & (c|hc),
          "first draw not fresh; never skip or replace")
    slots = [dict(slot_id=UNIT+"__"+s["arm"], arm=s["arm"], frames=900, adaptation=600, frozen=300,
                  attempts=s["public_execution"]["run_limits"]["max_attempts"],
                  tokens=s["public_execution"]["run_limits"]["max_tokens"],
                  wall_s=plan["binding"]["max_wall_time_s"]) for s in plan["slots"]]
    return dict(status="DESIGN_DRAFT_NOT_EXECUTABLE", unit=UNIT, seed=SEED, sampler_first_draw=1,
                previous_plan_sha256=OLD, previous_split_sha256=plan["split_sha256"],
                previous_index_sha256=plan["exposure_index_sha256"], additional_exposure_sha256=FRESH,
                exclusion_counts=dict(previous_dev_targets=len(t), previous_dev_contexts=len(c),
                                      reserved_targets=len(ht), reserved_contexts=len(hc)),
                development_exposure=dict(unit=UNIT, target_fingerprint=u["target_fingerprint"],
                                          context_fingerprints=u["context_fingerprints"]),
                programs=u["adaptation_programs"]+[u["evaluation_program"]],
                adaptation_initial=u["adaptation_initial"], evaluation_initial=u["evaluation_initial"],
                method_sha256=plan["candidate"]["method_hash"], chat_model=plan["binding"]["chat_model"],
                model_output_observed=False, slots=slots, batch_caps=plan["budgets"], stop_policy=plan["stop_policy"],
                budget_preference_USD=100, available_minutes=150, start_time=None,
                approved_for_dispatch=False, account_terms_verified=False, enforceable_usd_limit_verified=False,
                runner_accepts_new_unit=False, prior_unresolved_request_action="retain_without_retry")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archived_plan", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    data = draft(args.archived_plan)
    with args.output.open("x") as f:
        json.dump(data, f, indent=2, allow_nan=False)
        f.write("\n")
