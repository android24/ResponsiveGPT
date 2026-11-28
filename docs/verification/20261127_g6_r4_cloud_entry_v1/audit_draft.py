"""Check the exact development unit against the declared exposure snapshot and the sealed pool."""
import hashlib
import json
from pathlib import Path
import sys

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[2]
sys.path[:0]=[str(ROOT/"src"),str(ROOT)]
from scripts.prepare_g6_holdout import generate_units,target_fingerprint,environment_fingerprint
from responsivegpt.application import g6_cloud_contract as c, g6_window_candidate as candidate
from responsivegpt.domain.preference_state import content_hash

def read(p):return json.loads(p.read_bytes())
def main():
    old=ROOT/"docs/plans/20261127_g6_r4_cloud_development_v1/development-plan.json"
    path=ROOT/"docs/plans/20261127_g6_r4_cloud_development_v2/development-plan.json"
    plan=c.validate_plan(path)
    prev=read(old)
    assert set(k for k in plan if prev[k]!=plan[k])=={"source_sha256","execution_path"}
    x=read(path.parent/plan["exposure_index"])
    split=read(path.parent/plan["split"])
    evals=read(path.parent/plan["targets"])["targets_by_unit"]
    assert plan["candidate"]==candidate.method_contract() and not plan["real_model_calls_authorized"] and split["formal_N"] is None
    pool_manifest=ROOT/plan["holdout_manifest"]["path"]
    pool=read(pool_manifest.parent/"pool.json")
    assert c.sha(pool_manifest.parent/"pool.json")==read(pool_manifest)["files"]["pool.json"]
    pt=set(x["target_fingerprints"]);pc=set(x["context_fingerprints"])
    ht={v["target_fingerprint"] for v in pool["ordered_units"]}
    hc={g for v in pool["ordered_units"] for g in v["context_fingerprints"]}
    q=split["units"][0]
    t=target_fingerprint(evals[q["unit_id"]][q["user_id"]])
    groups=[environment_fingerprint(program,q["adaptation_initial"]) for program in ("constant","brake_recover")]
    groups.append(environment_fingerprint("pulse",q["evaluation_initial"]))
    assert len(set(groups))==3 and not set(groups)&(hc|pc) and t not in ht|pt
    fixed=read(HERE/"final-bridge/declared.json")["mechanical_inputs"]
    assert target_fingerprint(fixed["simulated_target"]) in pt and set(fixed["context_fingerprints"])<=pc
    units,rejected=generate_units(capacity=1,seed=candidate.SEED,bounds=pool["initial_prior_bounds"],excluded_targets=pt|ht,excluded_contexts=pc|hc)
    assert not rejected and units[0]["target_fingerprint"]==t and units[0]["context_fingerprints"]==groups
    assert [s["arm"] for s in plan["slots"]]==list(c.ARMS)
    assert all(not (path.parent/n).exists() for n in ("authorization.json","batch-started.json","runs"))
    for s in plan["slots"]:
        assert "simulated_target" not in s["public_execution"] and set(evals[q["unit_id"]][q["user_id"]]).isdisjoint(s["public_execution"])
    print(json.dumps(dict(plan_sha256=c.sha(path),superseded_draft_sha256=c.sha(old),pool_units=len(pool["ordered_units"]),
        prior_targets=len(pt),prior_contexts=len(pc),new_development_units=1,context_count=len(groups),
        overlapping_target=False,overlapping_context=False,generator_rejections=rejected,prior_mechanical_fixture_in_exposure=True,
        target_source="independent controlled evaluator",method_hash=plan["candidate"]["method_hash"],
        slots=len(plan["slots"]),public_budget=plan["budgets"],authorized=False,real_dispatches=0),indent=2))
if __name__=="__main__":main()
