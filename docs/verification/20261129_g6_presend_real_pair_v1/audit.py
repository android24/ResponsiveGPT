"""Read-only admission review. No provider, inference, preflight or approval."""
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[3]
sys.path[:0]=[str(ROOT),str(ROOT/"src")]
from responsivegpt.application import g6_presend_pair as pair, g6_cloud_contract as c


def main():
    path=ROOT/pair.DEST
    plan=c.validate_plan(path)
    parent=pair.second.verified(ROOT/pair.INTEGRATION,pair.INTEGRATION_SHA)
    base=(ROOT/pair.INTEGRATION).parent
    checked={}
    for group in ("files","inputs","raw"):
        for member,digest in parent[group].items():
            if c.sha((base if group=="files" else ROOT)/member)!=digest:
                raise ValueError("Prior integration content changed: "+member)
        checked[group]=len(parent[group])
    idx=json.loads(path.with_name(plan["exposure_index"]).read_bytes())
    split=json.loads(path.with_name(plan["split"]).read_bytes())
    unit,=split["units"]
    old_targets=set(idx["target_fingerprints"]+idx["holdout_target_fingerprints"])
    old_contexts=set(idx["context_fingerprints"]+idx["holdout_context_fingerprints"])
    assert unit["target_fingerprint"] not in old_targets and not set(unit["context_fingerprints"]) & old_contexts
    states={k:(path.parent/k).exists() for k in ("authorization.json","batch-started.json","batch-status.json","runs")}
    if any(states.values()): raise ValueError("No longer an unstarted draft; use a new terminal audit")
    archived={}
    for d,digest in ((pair.second.DISPATCH_DEST,"61374e3a5aa7aa515a55042cf89024743372617d1e1e12fe3239f09e163bb700"),
                     (Path("docs/plans/20261129_g6_r4_unit2_unstarted_v1/development-plan.json"),
                      "705c625049ea52e2359688223abe017ef4832e6214a4bb0116c2ccc199ff080a")):
        status=(ROOT/d).with_name("batch-status.json")
        old=pair.second.verified(status,digest)
        archived[str(status.relative_to(ROOT))]=dict(sha256=digest,runs=[
            [r["slot_id"],r["status"]] for r in old["runs"]])
    print(json.dumps(dict(plan_sha256=c.sha(path),scope=plan["scope"],status="PREPARED_NOT_AUTHORIZED",
        prior_integration_files_verified=checked,pair_arms=[s["arm"] for s in plan["slots"]],
        independent_units=split["independent_units"],formal_N=split["formal_N"],
        exclusion_counts={k:len(v) for k,v in idx.items() if isinstance(v,list)},
        target_fingerprint=unit["target_fingerprint"],context_fingerprints=unit["context_fingerprints"],
        overlap=False,binding=plan["binding"],caps=plan["budgets"],cost=plan["admission"],launch_artifacts=states,
        completed_new_real_slots=0,completed_historical_comparisons="0/4",historical_terminal=archived,
        scientific_support="NOT_EVALUATED"),indent=2))


if __name__=="__main__":
    main()
