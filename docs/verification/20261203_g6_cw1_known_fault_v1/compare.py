"""Read-only historical-fault comparison, never a fresh independent pair."""
import gzip
import json
import sys
from unittest.mock import patch
from regression import BASE, CW, HERE, ID, NEW, OLD, PLAN, RAW, cw, historical_inputs, matched_inputs, need, read, sha, validate_sources
import review as cw_review
from responsivegpt.evaluation.staged_preference import score_frozen_phase


def trace(folder):
    with gzip.open(folder/"trajectory.jsonl.gz","rt") as f:
        data=[json.loads(line) for line in f]
    need([r["source_frame"] for r in data]==list(range(900)), "incomplete trace")
    return data


def window_score(folder,rows):
    cfg,targets,initial=historical_inputs()
    need(read(folder/"config.json")==cfg and read(folder/"evaluation/targets.json")["targets"]==targets
         and read(folder/"study.json")==read(OLD/"study.json"),"unmatched physical experiment")
    return score_frozen_phase(cfg["users"][0],rows[600:],targets=targets,initial_gap_m=initial["gap_m"])


def classify(prior,candidate,prefix):
    k="following_margin_s";tol=1e-9
    (original,)=prior["commits"]
    need(original["dim"]==k and abs(original["delta"]-.1)<=tol and abs(prior["final"][k]-2.1)<=tol,
         "baseline fault not established")
    q,a=candidate["request"],candidate["answer"]
    if not (prefix and q and q["dimension"]==k and q["sign"]==1 and
            sorted(q["evidence"])==sorted(original["ids"])):
        return "NOT_EXERCISED"
    held=(candidate["question_count"]==1 and candidate["p1_count"]==7 and a and a["sign"]==0 and
          abs(candidate["final"][k]-2.)<=tol and not any(c["dim"]==k for c in candidate["commits"]))
    return "PASS" if held else "FAIL"


def behavior(old,new):
    if not all(s["status"]=="observed" and s["window_count"]==s["observed_window_count"]==2 and
               not s["integrity_errors"] and s["safety"]["observed_frames"]==300 for s in (old,new)):
        return dict(status="NOT_COMPARABLE",delta=None)
    delta=new["value"]-old["value"]
    return dict(status="WORSE" if delta>1e-9 else "LOWER" if delta< -1e-9 else "EQUAL",delta=delta)


def analyze():
    need(validate_sources()==read(ID),"sealed source drift")
    need(read(RAW/"batch.json")==dict(status="COMPLETED",identity_sha256=sha(ID),only_job=NEW.name),
         "unexpected execution disposition")
    p,cell,*_=matched_inputs()
    # Redirect only the read root of the already sealed verifier to this new store.
    need(cw_review.__file__==str(CW/"review.py"),"wrong verifier")
    with patch.object(cw_review,"RAW",RAW):
        cand=cw_review.job(p,cell,"cw1")
    base=read(BASE/"contrast-review.json")["cells"]["env_slow_lead"]
    need(cand["run_id"]!=base["run_id"],"duplicated execution identity")
    old,new=trace(OLD),trace(NEW)
    ids=["P1:episode:0:frame:0","P1:episode:1:frame:300"]
    need(base["commits"][0]["ids"]==ids,"unexpected original evidence")
    def physics(row):
        r=row["execution"]
        return [row["episode_id"],r["observation"],r["outcome"]["before"],r["outcome"]["after"],
                r["controller"]["final_accel_mps2"],r["outcome"]["actual_accel_mps2"]]
    prefix=all(physics(x)==physics(y) for x,y in zip(old[:315],new[:315],strict=True))
    for fid in ids:
        first,second=(next(e for e in series if e["id"]==fid) for series in (base["adaptation_events"],cand["events"]))
        need(first["dim"]==second["dim"]=="following_margin_s" and first["sign"]==second["sign"]==1
             and first["observed"]==second["observed"],"trigger event mismatch")
    old_score,new_score=window_score(OLD,old),window_score(NEW,new)
    need(old_score["value"]==base["frozen_behavior_loss"] and new_score["value"]==cand["frozen_loss"] and
         old_score["safety"]==base["safety"] and new_score["safety"]==cand["safety"],"score differs from native review")
    return dict(scope="One selected historical fault, zero new independent subjects; G6 only",
                protocol_sha256=sha(PLAN),launcher_identity_sha256=sha(ID),prior_candidate_identity=sha(cw.IDENTITY),
                historical_run_id=base["run_id"],candidate_run_id=cand["run_id"],trigger_prefix_frames=315,
                identical_physical_prefix=prefix,regression=classify(base,cand,prefix),behavior=behavior(old_score,new_score),
                historical=dict(final=base["final"],commits=base["commits"],frozen=old_score),
                candidate=cand,candidate_frozen=new_score,fresh_joint_result="INCONCLUSIVE",promote=False)


if __name__=="__main__":
    result=analyze();data=(json.dumps(result,indent=2,allow_nan=False)+"\n").encode()
    path=HERE/"comparison.json"
    if sys.argv[1:]==["--emit"]:
        with path.open("xb") as f: f.write(data)
    elif not sys.argv[1:]: need(data==path.read_bytes(),"comparison no longer reproduces")
    else: raise SystemExit("use --emit once or no arguments for verification")
    print(result["regression"],result["behavior"])
