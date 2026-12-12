"""Independent grouped queries and frame/clock checks; repeat without updating source stores."""
from collections import Counter
import csv
import gzip
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from audit import BATCH, check, classify, db, read, run, sha


def verify():
    out=Path(__file__).resolve().parent/"output"
    saved=read(out/"audit.json")
    for u in saved["units"]:
        root=BATCH/"runs"/u["slot"]
        with db(root/"slow.sqlite") as con:
            triples=con.execute("""SELECT json_extract(body,'$.payload.permitted_proposal.update_decision'),
                json_extract(response,'$.proposal.update_decision'),json_extract(result,'$.status'),count(*)
                FROM tasks WHERE kind='preference' GROUP BY 1,2,3""").fetchall()
        independent=Counter()
        for permit,reply,receipt,n in triples:
            independent[classify(permit,reply,receipt)]+=n
        check(dict(independent)==u["classified"],"independent disposition counts")
        with db(root/"preferences.sqlite") as con:
            reasons=dict(con.execute("SELECT reason,count(*) FROM feedback GROUP BY reason"))
            consumed={r[0] for r in con.execute("SELECT feedback_id FROM feedback WHERE consumed_version IS NOT NULL")}
        check(reasons==u["freeze_feedback"] and consumed=={i for t in u["tasks"] if
              t["final"]=="committed" for i in t["evidence"]},"feedback disposition counts")
        with gzip.open(root/"trajectory.jsonl.gz","rt") as f:
            trace=[json.loads(s)["execution"]["effective_snapshot"] for s in f]
        phase=[{s["context_group_id"] for s in trace[i:i+300]} for i in (0,300,600)]
        check(all(len(g)==1 for g in phase) and len(set.union(*phase))==3,"unexpected context switch")
        changed=u["first_executed_frame"]["1"]
        check(300<changed<600 and all(s["profile_version"]==0 for s in trace[:changed]) and
              all(s["profile_version"]==1 for s in trace[changed:]),"unexpected version switch")
        remaining={s["context_group_id"] for s in trace[changed:600]}
        check(remaining==phase[1] and all({e["context"]}==remaining for e in u["feedback"]
              if e["freeze_status"]=="pending"),"more adaptation contexts after change")
        print(u["unit"],"first executed v1 frame",changed,"remaining adaptation frames",600-changed,
              "distinct remaining contexts",len(remaining),"freeze reasons",reasons)
    for key in ("tasks","feedback"):
        with (out/(key+".csv")).open(newline="") as f:
            rows=list(csv.DictReader(f))
        check(Counter(r["unit"] for r in rows)=={u["unit"]:len(u[key]) for u in saved["units"]},"index coverage")
    check(classify("propose_persistent_update","uncertain","held")=="model_withheld" and
          classify("propose_persistent_update","hold","held")=="model_withheld" and
          classify("hold","hold","held")=="rule_no_permission" and
          classify("propose_persistent_update",None,"held")=="unknown" and
          classify("propose_persistent_update","propose_persistent_update","rejected")=="unknown","failure cases")
    with TemporaryDirectory() as tmp:
        replica=Path(tmp)/"replica"
        run(replica)
        check(all(sha(replica/k)==sha(out/k) for k in ("audit.json","feedback.csv","tasks.csv")),"replica differs")
    for u in saved["units"]:
        check(all(sha(BATCH/"runs"/u["slot"]/k)==v for k,v in u["inputs"].items()),"raw artifact changed")
    print("PASS: independent counts, all phase contexts, negative cases, byte-identical outputs and unchanged sources")


if __name__=="__main__":
    verify()
