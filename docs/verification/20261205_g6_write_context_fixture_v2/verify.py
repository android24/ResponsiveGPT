"""Independent read-only replay of the nonregistered adapter qualification."""
from copy import deepcopy
import json
import sys

from fixture import HERE, ORDER, PARENT, PIN, RAW, confirm, get, inputs, old, require, review, wire
from scripts.g6_write_context_evidence import verify_link
from scripts.run_g6_sc1_registered_v2 import verify_inventory


def permission_requests(key,report):
    root=RAW/"-".join(key)
    events=[json.loads(s)["request"] for s in (root/"provider_calls.jsonl").read_text().splitlines()]
    proposal=report["first_proposal"]
    if proposal is None:
        return events
    for i,event in enumerate(events):
        for m in event.get("messages",[]):
            if m["role"]=="user" and proposal["proposal_id"].removeprefix("slow:") in m["content"]:
                try:
                    task=json.loads(m["content"])["task"]
                except (ValueError,KeyError,TypeError):
                    continue
                if task.get("permitted_proposal",{}).get("proposal_id")==proposal["proposal_id"]:
                    return events[:i+1]
    raise ValueError("did not observe common proposal request")


def must_reject(fn):
    try:
        fn()
    except (RuntimeError,ValueError) as error:
        return str(error)
    raise ValueError("altered evidence accepted")


def faults(reports):
    k=("write","allow","limited")
    root=RAW/"-".join(k)
    other=RAW/"write-allow-room"
    raw=get(root/"candidate-windows.json")
    task=next(wire.old.body(row)["payload"] for row in wire.rows(root/"slow.sqlite",
              "SELECT * FROM tasks WHERE kind='preference' ORDER BY rowid"))
    name=task["task_id"]+".json"
    rec=get(root/"private-window-links"/name)
    owner=(rec["run_id"],get(root/"run_identity.json")["identity_hash"])
    check=lambda tx,r:verify_link(tx,r,raw["inputs"],raw["qualifications"],owner)
    foreign=must_reject(lambda:check(task,get(other/"private-window-links"/name)))
    forged=deepcopy(rec)
    next(iter(forged["windows"].values()))["input_hash"]="0"*64
    bad=must_reject(lambda:check(task,forged))
    arms={a:deepcopy(reports["write",a,"limited"]["report"]) for a in ("allow","block")}
    arms["block"]["frozen_windows"].pop()
    pair=old.reviewer.pair(arms,-1)
    require(pair["delta"] is None and pair["loss_direction"]=="MISSING","missing loss imputed")
    arms["block"]["first_proposal"]["delta"]*=-1
    mismatch=must_reject(lambda:old.reviewer.pair(arms,-1))
    return dict(swapped_local_receipt=foreign,modified_receipt=bad,proposal_mismatch=mismatch,missing_window="MISSING")


def build():
    require(old.sha(PARENT)==PIN and get(RAW/"batch.json")["status"]=="ENGINEERING_VERIFIED","incomplete or unbound batch")
    verify_inventory(PARENT)
    results,slots,across,pairs={},{},{},{}
    for key in ORDER:
        label="-".join(key)
        record=review(key)
        confirm(key,record,results)
        require(record==get(RAW/(label+"-review.json")),"raw/review drift: "+label)
        results[key]=record
        r=record["report"]
        slots[label]=dict(run_id=r["run_id"],raw_files=len(record["raw"]),review_sha256=old.sha(RAW/(label+"-review.json")),
                          frozen_version=r["frozen_state"]["version"],private_links=record["private_links"],
                          attempts=r["cost"]["attempts"],synthetic_tokens=r["cost"]["total_tokens"],
                          unresolved=r["cost"]["unresolved_requests"],frozen_checks=r["frozen_checks"])
        if "cross_context" in record:
            across[label]=dict(record["cross_context"],adaptation_frames=600,feedback_and_capsule_equal=True)
        if "permission_pair" in record:
            a=(key[0],"allow",key[2])
            left,right=(permission_requests(k,results[k]["report"]) for k in (a,key))
            require(left==right,"pre-treatment model requests differ between permissions")
            pairs[label]=dict(record["permission_pair"],common_requests=len(left),common_frames=r["prefix"]["cut"])
    return dict(status="NONREGISTERED_ENGINEERING_PASS",prior_v1="STOP_CONTEXT_ISOLATION",registered_slots_started=0,
                slots=slots,across_context=across,within_permission_contrasts=pairs,fault_checks=faults(results))


if __name__=="__main__":
    mode,=sys.argv[1:]
    result=build()
    if mode=="record":
        old.exclusive_json(HERE/"review.json",result)
    else:
        require(mode=="check" and get(HERE/"review.json")==result,"report drift")
    print(result["status"],len(result["slots"]),"engineering runs;",
          sum(v["changed_aligned"] for v in result["across_context"].values()),"mismatched adaptation requests")
