"""Frozen three-arm replication on a new development-only simulator sample."""
import argparse
from collections import Counter
import gzip
import json
from pathlib import Path
import shutil
import socket
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import run_g6_clarify_once as cq
import prepare_g6_holdout as sampler

dq,probe,check,checked=cq.dq,cq.probe,cq.check,cq.checked
DESIGN=Path("docs/verification/20261129_g6_clarify_fresh_v1/design.md")
DESIGN_SHA="4edb16583599b85012afdb0b33d33ede87c74abade47eba8f983b0c7d7731bdf"
SOURCE=Path("docs/verification/20261129_g6_clarify_once_v1/manifest.json")
SOURCE_SHA="71594d4438b765fde763723f82ae406265207de7dbde3d1370a9d5a6e24bea2d"
R4=Path("docs/plans/20261127_g6_r4_cloud_development_v2/development-plan.json")
R4_SHA="066107ba27bf43b3371de0a3c61862dbb13e7d03a474ad8fd170610a34542877"
CAL=Path("docs/plans/20261122_g6_calibration_v7/development-split.json")
CAL_SHA="e0378ddd4bae833f1658e89e16a09042b879e499f810483ab9255c0709a7eef3"
GEN_SHA="52e94cf59b6f0fb6f313ba1c2ba5d24460cc067bbb00600cb6ad7fcdfd13e586"
SEED="ResponsiveGPT|G6|clarify-fresh-development|20261129|v1"
CAP=9
DONORS=("0002","0003","0007")
ARMS=("DQ1","DEFER","ASK")


def load_json(path):
    return json.loads(path.read_bytes())


def assignment(archive):
    inputs,local={},{}
    checked(probe.ROOT,DESIGN,DESIGN_SHA,local)
    checked(probe.ROOT,Path("scripts/prepare_g6_holdout.py"),GEN_SHA,local)
    source=load_json(checked(probe.ROOT,SOURCE,SOURCE_SHA,local))
    for name,h in (source["local_inputs"]|source["implementation"]).items():
        if name.endswith(".py"):
            checked(probe.ROOT,Path(name),h,local)
    tree={str(p.relative_to(probe.ROOT)):probe.digest(p) for p in (probe.ROOT/"src/responsivegpt").rglob("*.py")}
    check(probe.content_hash(tree)==probe.SOURCE_SHA==source["source_tree_digest"],"production source drift")
    r4=load_json(checked(archive,R4,R4_SHA,inputs))
    index=load_json(checked(archive,R4.parent/r4["exposure_index"],r4["exposure_index_sha256"],inputs))
    split=load_json(checked(archive,R4.parent/r4["split"],r4["split_sha256"],inputs))
    ct,cc=set(index["target_fingerprints"]),set(index["context_fingerprints"])
    ht,hc=set(index["holdout_target_fingerprints"]),set(index["holdout_context_fingerprints"])
    check((len(ht),len(hc))==(256,768) and index["holdout_manifest"]==r4["holdout_manifest"] and
          ct.isdisjoint(ht) and cc.isdisjoint(hc),"reserved exclusion index inconsistent")
    cal=load_json(checked(archive,CAL,CAL_SHA,inputs))
    check(len(cal["units"])==7 and all(u["target_fingerprint"] in ct and set(u["context_fingerprints"])<=cc
          for u in cal["units"]),"calibration or design exposure missing")
    for u in split["units"]:
        ct.add(u["target_fingerprint"])
        cc.update(u["context_fingerprints"])
    units,rejected=sampler.generate_units(capacity=CAP,seed=SEED,bounds=split["prior"],
                                          excluded_targets=ct|ht,excluded_contexts=cc|hc)
    rel=Path("runs/g6_clarify_once_v1/frames.jsonl.gz")
    biases={u:[] for u in DONORS}
    with gzip.open(checked(probe.ROOT,rel,source["raw"][str(rel)],local),"rt") as f:
        for r in map(json.loads,f):
            if r["arm"]=="DQ1" and r["frame"]<600:
                b=biases[r["unit"]]
                check(r["frame"]==len(b),"bias clock mismatch")
                b.append(r["bias"])
    check(all(len(v)==600 for v in biases.values()),"incomplete donor")
    public,targets=[],{}
    seen_t,seen_c=ct|ht,cc|hc
    for n,u in enumerate(units,1):
        uid=f"dev-clarify-v1-{n:04d}"
        user="controlled-"+uid
        donor=DONORS[(n-1)%len(DONORS)]
        t=u["target_fingerprint"]
        g=u["context_fingerprints"]
        check(sampler.target_fingerprint(u["simulated_target"])==t and t not in seen_t and
              len(set(g))==3 and seen_c.isdisjoint(g),"duplicate development instance")
        seen_t.add(t)
        seen_c.update(g)
        public.append(dict(unit=uid,user=user,donor=donor,bias_sha256=probe.content_hash(biases[donor]),
                           target_fingerprint=t,contexts=g,adapt_initial=u["adaptation_initial"],
                           freeze_initial=u["evaluation_initial"],programs=u["adaptation_programs"]+[u["evaluation_program"]]))
        targets[user]=u["simulated_target"]
    plan=dict(scope="G6_FRESH_CLARIFY_DEVELOPMENT_ONLY",design=DESIGN_SHA,seed=SEED,units=public,arms=list(ARMS),
              prior_targets=len(ct),prior_contexts=len(cc),reserved_targets=len(ht),reserved_contexts=len(hc),
              overlap_rejections=rejected,external_calls=0,source_tree=probe.SOURCE_SHA,local_inputs=local,
              archive_inputs=inputs,runner_sha256=probe.digest(Path(__file__)),target_file_identity=probe.content_hash(targets))
    return plan,targets,biases


def classify(arms,initial):
    names=("ASK","DEFER","DQ1")
    if any(arms[k]["status"]!="complete" or arms[k]["score"]["value"] is None for k in names) or initial["score"]["value"] is None:
        return dict(status="unidentified",rescued=False,harmful_release=False)
    ask,defer,native=[arms[k] for k in names]
    delta=ask["score"]["value"]-defer["score"]["value"]
    fresh=any(r["reconsider"] and r["receipt"].get("persistent_changed") for r in ask["reviews"])
    original_delta=native["score"]["value"]-initial["score"]["value"]
    isolated=(fresh and defer["values"]==initial["values"] and ask["values"]==native["values"]!=initial["values"])
    dispositions={k:cq.disposition(native["values"],initial["values"],arms[k]["values"],original_delta) for k in names[:2]}
    return dict(status="observed",fresh_commit=fresh,isolated=isolated,ask_minus_defer=delta,
                original_minus_initial=original_delta,dispositions=dispositions,
                rescued=isolated and original_delta < -1e-12 and delta < -1e-12,
                harmful_release=fresh and delta>1e-12)


def summary(units):
    audits=[u["audit"] for u in units]
    cases=[u for u in units if u["audit"]["status"]=="observed"]
    ds=[u["audit"]["ask_minus_defer"] for u in cases]
    return dict(enrolled=len(units),observed_primary=len(ds),unidentified=len(units)-len(ds),
        directions=dict(Counter("better" if d < -1e-12 else "worse" if d>1e-12 else "tie" for d in ds)),
        mean_complete_pair_delta=sum(ds)/len(ds) if ds else None,
        rescued=sum(r["rescued"] for r in audits),harmful_releases=sum(r["harmful_release"] for r in audits),
        dispositions={a:dict(Counter(u["audit"]["dispositions"][a] for u in cases)) for a in ("DEFER","ASK")},
        clarification_status=dict(Counter(u["arms"]["ASK"].get("clarification_status","incomplete") for u in units)),
        fresh_commits=sum(r.get("fresh_commit",False) for r in audits),
        questions=sum(u["arms"]["ASK"].get("clarification_used",False) for u in units))


def evaluate(plan,targets,biases,out):
    spec=cq.spec_from_file_location("sealed_replay",probe.ROOT/cq.physical.R3)
    replay=cq.module_from_spec(spec)
    spec.loader.exec_module(replay)
    results=[]
    default={k:v[2] for k,v in dq.PARAMETERS.items()}
    with TemporaryDirectory() as tmp,(out/"frames.jsonl.gz").open("xb") as f,gzip.GzipFile(filename="",fileobj=f,mode="wb",mtime=0) as gz:
        for u in plan["units"]:
            uid,user=u["unit"],u["user"]
            cfg=dict(initial=u["adapt_initial"],programs=u["programs"])
            b=biases[u["donor"]]
            check(probe.content_hash(b)==u["bias_sha256"],"wrong assigned bias")
            judge=cq.Judge({user:targets[user]})
            freeze=dict(user_id=user,episode_id="episode:2",source_offset=600,program=u["programs"][-1],initial=u["freeze_initial"])
            def score(state):
                trajectory=dq.transfer.simulate(state,freeze)
                metric=judge.frozen_score(user,trajectory,freeze["initial"]["gap_m"])
                check(not metric["integrity_errors"] and metric["status"]!="invalid","invalid frozen result")
                return trajectory,dict(values=state.values,version=state.version,score=metric,safety=dq.transfer.safety(trajectory))
            def emit(arm,rows):
                for row in rows:
                    gz.write((json.dumps(dict(unit=uid,arm=arm,**dq.brief(row)),sort_keys=True,allow_nan=False)+"\n").encode())
            initial_rows,initial=score(dq.transfer.PreferenceState.create(user,default))
            emit("initial_reference",initial_rows)
            arms={}
            for arm in ARMS:
                db=Path(tmp)/(uid+"-"+arm+".sqlite")
                try:
                    if arm=="DQ1":
                        state,rows,events=dq.adapt(arm,user,default,cfg,b,judge.answer,db)
                        notes={}
                    else:
                        state,rows,events,notes=cq.intervention(arm,user,default,cfg,b,judge.dimension_answer,db,replay)
                except ValueError as exc:
                    if str(exc) not in ("early termination; keep failed run","interrupted adaptation; do not replace user"):
                        raise
                    dest=out/(uid+"-"+arm+"-interrupted.sqlite")
                    shutil.copy2(db,dest)
                    arms[arm]=dict(status="adaptation_terminated",error=str(exc),state_file=dest.name,state_sha256=probe.digest(dest))
                    continue
                check(len(events)==8 and len(rows)==600 and {e["context"] for e in events}==set(u["contexts"][:2])
                      and dq.LongitudinalEnv(**freeze).context_group_id==u["contexts"][2],"arm coverage or assignment drift")
                frozen,scored=score(state)
                emit(arm,rows)
                emit(arm,frozen)
                if state.values==initial["values"]:
                    check(scored["score"]==initial["score"],"identical reference changed loss")
                arms[arm]=dict(status="complete",events=events,opportunities=len(events),responses=sum(e["event"] is not None for e in events),
                               adaptation_safety=dq.transfer.safety(rows),**notes,**scored)
            contrasts={}
            for a,c in (("ASK","DEFER"),("ASK","DQ1"),("DEFER","DQ1")):
                contrasts[a+"_minus_"+c]=(dq.transfer.compare(arms[a],arms[c])
                        if arms[a]["status"]==arms[c]["status"]=="complete" else None)
            result=dict(unit=uid,donor=u["donor"],initial=initial,arms=arms,contrasts=contrasts,audit=classify(arms,initial))
            probe.save_new(out/(uid+".json"),result)
            results.append(result)
    probe.save_new(out/"summary.json",dict(summary=summary(results),units=[u["unit"] for u in results],
                   plan_identity=probe.content_hash(plan),frames_sha256=probe.digest(out/"frames.jsonl.gz"),external_calls=0))
    print(json.dumps(summary(results),sort_keys=True))


def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("phase",choices=("prepare","run"))
    p.add_argument("--archive",required=True,type=Path)
    p.add_argument("--plan",required=True,type=Path)
    p.add_argument("--output",type=Path)
    a=p.parse_args(argv)
    if (a.phase=="run")!=(a.output is not None):
        p.error("--output is required for execution only")
    archive=a.archive.resolve(strict=True)
    plan_dir=a.plan.resolve()
    out=plan_dir if a.phase=="prepare" else a.output.resolve()
    for protected in (archive,probe.ROOT/"docs/verification",probe.ROOT/"runs/g6_clarify_once_v1"):
        check(protected not in (out,*out.parents),"read-only source")
    if a.phase=="run":
        check(plan_dir not in (out,*out.parents),"do not write into locked plan")
    with patch.object(socket,"socket",side_effect=AssertionError("offline only")) as guard:
        plan,targets,biases=assignment(archive)
        if a.phase=="prepare":
            out.mkdir(mode=0o700,parents=True,exist_ok=False)
            probe.save_new(out/"public.json",plan)
            probe.save_new(out/"evaluator-only.json",targets)
            probe.save_new(out/"lock.json",{name:probe.digest(out/name) for name in ("public.json","evaluator-only.json")})
            print("Prepared",len(plan["units"]),"development units; zero trajectories executed.")
        else:
            lock=load_json(plan_dir/"lock.json")
            check(lock=={n:probe.digest(plan_dir/n) for n in ("public.json","evaluator-only.json")} and
                  load_json(plan_dir/"public.json")==plan and load_json(plan_dir/"evaluator-only.json")==targets,
                  "pre-run identity mismatch; do not execute")
            out.mkdir(mode=0o700,parents=True,exist_ok=False)
            try:
                evaluate(plan,targets,biases,out)
            except Exception as exc:
                probe.save_new(out/"interruption.json",dict(error=type(exc).__name__,message=str(exc)))
                raise
        guard.assert_not_called()


if __name__=="__main__":
    main()
