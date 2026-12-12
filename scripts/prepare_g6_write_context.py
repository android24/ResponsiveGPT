"""Prepare/check the offline eight-slot design; no runner, authorization or dispatch."""
import argparse
import hashlib
import importlib.util
import platform
import sqlite3
import sys
from importlib.metadata import version
from pathlib import Path

from scripts import prepare_g6_question_coordinate as prior
from scripts.run_g6_sc1_registered_v2 import route, verify_inventory

p, audit, ROOT = prior.parent, prior.audit, prior.ROOT
PLAN = Path("docs/plans/20261205_g6_write_context_manifest_v1")
FROZEN = ROOT/PLAN/"frozen"
BATCH = Path("runs/g6_write_context_dev_v1")
DESIGN = Path("docs/plans/20261205_g6_write_context_design_v1")
ENG = Path("docs/verification/20261205_g6_write_context_fixture_v2")
FAILED = ENG.with_name("20261205_g6_write_context_fixture_v1")
QUESTION = ENG.with_name("20261205_g6_question_coordinate_registered_v1")
PINS = {
    DESIGN/"SHA256SUMS":"a88395fbf714e8210fd59c2fca90df4080fe88f82185bd1c9db1aa00e9e0c7cb",
    ENG/"SHA256SUMS":"ad3bc4aa36c55f5ccb03edb21b524c84da23b10a2d9dd135c265893517c2a93d",
    FAILED/"SHA256SUMS":"2b6719b592ce85e979ddf7e58c23658e44f0aecbb56058f67b9aa8ce163fc0f7",
    QUESTION/"SHA256SUMS":"22e8cf4f683d48f9f68162b6edb91fe2aaa8eda4290d515dc4feec76b0f3883a",
    prior.PLAN/"frozen/manifest.json":"1ae71ff11127a9a37332b36850e4ee394f823188bcdf549442e0ca6a5746a02e",
}
read, require = audit.read, audit.require


def checked_design():
    for path, digest in PINS.items():
        audit.check_member(ROOT,path,digest)
        if path.name=="SHA256SUMS":
            verify_inventory(ROOT/path)
    qualified=read(ROOT/ENG/"review.json")
    require(qualified["status"]=="NONREGISTERED_ENGINEERING_PASS" and
            qualified["registered_slots_started"]==0 and len(qualified["slots"])==8 and
            len(qualified["across_context"])==4 and all(c["status"]=="MATCH" and c["changed_aligned"]==0
            and c["adaptation_frames"]==600 and c["feedback_and_capsule_equal"] for c in qualified["across_context"].values()),
            "paired engineering evidence not qualified")
    tree=audit.identity(p.source_identity())
    for slot,summary in qualified["slots"].items():
        base=ROOT/"runs/g6_fixture_write_context_v2"
        audit.check_member(base,slot+"-review.json",summary["review_sha256"])
        raw=read(base/(slot+"-review.json"))["raw"]
        audit.check_member(base/slot,"run_identity.json",raw["run_identity.json"])
        owner=read(base/slot/"run_identity.json")
        require(owner["run_id"]==summary["run_id"] and audit.identity(owner["identity"]["source"])==tree,
                "candidate source tree differs from the qualified fixture")
    protocol=read(ROOT/DESIGN/"protocol.json")
    spec=importlib.util.spec_from_file_location("write_context_contract",ROOT/DESIGN/"design_check.py")
    module=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.validate(protocol)
    return protocol


def physical_inputs(root, relative, pins=None):
    names=("config.json","study.json","evaluation/targets.json")
    hashes={n:audit.sha(audit.member(root,relative/n)) for n in names}
    if pins is not None:
        require(all(h==pins[n] for n,h in hashes.items()),"exposed input differs from reviewed original")
    cfg,study,target=(read(root/relative/n) for n in names)
    require(len(cfg["users"])==1 and set(cfg["users"])==set(target["targets"]) and
            cfg["programs"]==list(p.PROGRAMS),"unsupported engineering exposure")
    user,=cfg["users"]
    return dict(input_sha256=hashes,target=p.target_fingerprint(target["targets"][user]),
                contexts=[p.environment_fingerprint(program,initial) for program,initial in
                          zip(p.PROGRAMS,(cfg["initial"],cfg["initial"],study["evaluation_initial"]),strict=True)])


def snapshot():
    archive=Path(read(ROOT/p.PRIOR)["archive_root"])
    for root in (archive,ROOT):
        p.check_empty_batch(root,BATCH)
    ht,hc,rt,rc,provenance=audit.history(archive)
    m=read(prior.FROZEN/"manifest.json")
    for n,h in m["input_file_sha256"].items():
        audit.check_member(prior.FROZEN,n,h)
    old=read(prior.FROZEN/"exposure.json")["snapshot"]
    require(set(old["historical_targets"])<=ht and set(old["historical_contexts"])<=hc and
            set(old["reserved_targets"])==rt and set(old["reserved_contexts"])==rc,"exposure history regressed")
    qt,qc=prior.known_inputs(read(prior.FROZEN/"public-input.json"),read(prior.FROZEN/"evaluator-inputs.json")["cells"])
    require(qt=={s["target_fingerprint"] for s in m["slots"]} and qc==set(m["phase_contexts"].values()) and
            qt<=ht and qc<=hc,"consumed question-coordinate inputs missing")
    new={}
    for slot,record in read(ROOT/ENG/"review.json")["slots"].items():
        base=Path("runs/g6_fixture_write_context_v2")
        audit.check_member(ROOT,base/(slot+"-review.json"),record["review_sha256"])
        new[str(base/slot)]=physical_inputs(ROOT,base/slot,read(ROOT/base/(slot+"-review.json"))["raw"])
    for slot,record in read(ROOT/FAILED/"review.json")["slots"].items():
        base=Path("runs/g6_fixture_write_context_v1")/slot
        new[str(base)]=physical_inputs(ROOT,base,record["raw"])
    require(all(row["target"] in ht and set(row["contexts"])<=hc for row in new.values()),
            "live scan omitted a write-context fixture")
    # The shared historical scan covers runs/ and docs/. Engineering launch probes
    # also used artifacts/; explicitly account for their observed physical inputs.
    probes={}
    for label,root in (("worktree",ROOT),("archive",archive)):
        for target in sorted((root/"artifacts").glob("g6*/**/evaluation/targets.json")):
            rel=target.parents[1].relative_to(root)
            row=physical_inputs(root,rel)
            probes[f"{label}:{rel}"]=row
            ht.add(row["target"])
            hc.update(row["contexts"])
    require(not (ht & rt or hc & rc) and (len(rt),len(rc))==(256,768),"reserved pool contamination")
    return dict(historical_targets=sorted(ht),historical_contexts=sorted(hc),reserved_targets=sorted(rt),
                reserved_contexts=sorted(rc),archive_root=str(archive),provenance=provenance,
                question_coordinate=dict(targets=sorted(qt),contexts=sorted(qc)),write_context_fixtures=new,probes=probes)


def candidate(design,bounds,index):
    def draw(label,limits):
        return p.uniform(design["seed"],index,label,*limits)
    speed=draw("public_speed",design["public_speed_range_mps"])
    profile={p.SPEED:speed,"following_margin_s":2.0,"comfort_jerk_mps3":1.5}
    adapt={k:draw("adaptation:"+k,limits) for k,limits in bounds.items()}
    base={k:draw("evaluation:"+k,limits) for k,limits in bounds.items() if k!="lead_speed_mps"}
    frozen={k:{**base,"lead_speed_mps":round(speed+v,6)} for k,v in design["evaluation_lead_offset_mps"].items()}
    goals={k:{**profile,p.SPEED:round(speed+v,6)} for k,v in design["goal_offset_mps"].items()}
    tf={k:p.target_fingerprint(v) for k,v in goals.items()}
    cf={**{k:p.environment_fingerprint(k,adapt) for k in design["programs"][:2]},
        **{k:p.environment_fingerprint(design["programs"][2],v) for k,v in frozen.items()}}
    require(len(set(tf.values()))==2 and len(set(cf.values()))==4,"degenerate design")
    return dict(profile=profile,adapt=adapt,frozen=frozen,goals=goals,targets=tf,contexts=cf)


def select(design,bounds,targets,contexts,*,max_index=1000):
    rejected=[]
    for index in range(1,max_index+1):
        c=candidate(design,bounds,index)
        t=sorted(targets.intersection(c["targets"].values()))
        e=sorted(contexts.intersection(c["contexts"].values()))
        if not t and not e:
            return index,c,rejected
        rejected.append(dict(index=index,conflicting_targets=t,conflicting_contexts=e))
    raise ValueError("no unused complete candidate; no partial replacement")


def make_files(protocol,exposure):
    design,comp,caps=(protocol[k] for k in ("design","comparison","proposed_caps"))
    ht,hc,rt,rc=(set(exposure[k]) for k in ("historical_targets","historical_contexts","reserved_targets","reserved_contexts"))
    require(not (ht & rt or hc & rc) and (len(rt),len(rc))==(256,768),"invalid exposure snapshot")
    bounds=read(ROOT/audit.POOL/"pool.json")["initial_prior_bounds"]
    index,c,rejected=select(design,bounds,ht|rt,hc|rc)
    cfg=p.execution_config(users=[p.USER],initial=c["adapt"],programs=design["programs"],
            initial_preferences={p.USER:c["profile"]},fixture_bias=0.,max_frames=comp["adaptation_frames"]+comp["frozen_frames"],
            run_limits=dict(max_attempts=caps["per_slot"]["local_attempts"],max_tokens=caps["per_slot"]["synthetic_tokens"],
                            stop_on_unresolved=True))
    files={"adaptation-input.json":cfg}
    for regime,initial in c["frozen"].items():
        files[f"freeze-{regime}.json"]=initial
    for goal,values in c["goals"].items():
        p.ControlledEvaluator({p.USER:values})  # Constructor validates the domain; never call score/feedback.
        files[f"evaluator-{goal}.json"]={p.USER:values}
    overlap={g:audit.overlap_fields(t,c["contexts"].values(),ht,hc,rt,rc) for g,t in c["targets"].items()}
    require(all(not any(v.values()) for v in overlap.values()),"overlapping selected input")
    files["exposure.json"]=dict(snapshot=exposure,selected_index=index,rejected_candidates=rejected,initial_envelope=bounds,
                                target_fingerprints=c["targets"],context_fingerprints=c["contexts"],overlaps=overlap)
    slots=[dict(slot=s,workspace=str(BATCH/s),evaluator_cell=g,regime=r,permission=a,status_at_freeze="NOT_STARTED",
                config_file="adaptation-input.json",evaluation_initial_file=f"freeze-{r}.json",evaluator_file=f"evaluator-{g}.json",
                target_fingerprint=c["targets"][g],evaluation_context=c["contexts"][r]) for s,g,r,a in design["order"]]
    sources=[*PINS,Path(__file__).relative_to(ROOT),Path("scripts/prepare_g6_commit_permission.py"),
             Path("scripts/prepare_g6_question_coordinate.py"),Path("scripts/prepare_g6_holdout.py"),
             Path("scripts/audit_g6_sc1_admission.py"),Path("scripts/run_g6_sc1_registered_v2.py"),
             Path("scripts/check_route_acceptance.py"),Path("scripts/g6_write_context_evidence.py"),
             Path("scripts/review_g6_write_context.py"),Path("scripts/review_g6_commit_permission.py"),
             DESIGN/"protocol.json",DESIGN/"design_check.py",p.PLAN/"score.py",p.PLAN/"protocol.json",
             audit.POOL/"manifest.json",audit.POOL/"pool.json",Path("docs/plans/20261028_execution/protocol-freeze.json")]
    files["manifest.json"]=dict(schema=PLAN.name,status="DESIGN_FROZEN_NOT_AUTHORIZED",dispatch_argv=None,
            registered_slots_started_at_freeze=0,scope="G6 local development only; four paired contrasts, two simulated goals",
            slots=slots,selection=design,comparison=comp,budget=caps,context_fingerprints=c["contexts"],
            input_file_sha256={n:hashlib.sha256(p.encode(v)).hexdigest() for n,v in files.items()},
            source_sha256={str(n):audit.sha(ROOT/n) for n in sources},source_tree_sha256=audit.identity(p.source_identity()),
            adapter="scripts.g6_write_context_evidence.VisibleWriteStudy",r4_contract=audit.method_contract(),
            cw1_sha256=audit.CW1_HASH,score_pair=str(p.PLAN/"score.py")+":pair",joint=str(DESIGN/"design_check.py")+":describe",
            privacy="Only the evaluator receives its own target; never expose slot/goal/regime/permission, private receipt or future initial to model or semantic cache.",
            admission="Serial fresh exclusive paths. Bind native run IDs and hashes on first open. No resume, substitution, retry, or historical authorization. Supervisor and direction-neutral verification require a separate release.",
            runtime=dict(python=sys.executable,version=platform.python_version(),sqlite=sqlite3.sqlite_version,system=platform.system(),
                         machine=platform.machine(),packages={k:version(k) for k in ("httpx","numpy","openai","pydantic","requests")}))
    return files


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    sub=parser.add_subparsers(dest="mode",required=True)
    sub.add_parser("prepare")
    for mode in ("check","check-live"):
        sub.add_parser(mode).add_argument("--sha256",required=True)
    args=parser.parse_args()
    protocol=checked_design()
    if args.mode=="check":
        audit.check_member(FROZEN,"manifest.json",args.sha256)
        audit.check_member(FROZEN,"exposure.json",read(FROZEN/"manifest.json")["input_file_sha256"]["exposure.json"])
        data=read(FROZEN/"exposure.json")["snapshot"]
    else:
        route()
        data=snapshot()
    files=make_files(protocol,data)
    p.save_or_check(files,FROZEN,"prepare" if args.mode=="prepare" else "check",getattr(args,"sha256",None))
    print("DESIGN_FROZEN_NOT_AUTHORIZED",audit.sha(FROZEN/"manifest.json"),"8 slots; no dispatch")


if __name__=="__main__":
    main()
