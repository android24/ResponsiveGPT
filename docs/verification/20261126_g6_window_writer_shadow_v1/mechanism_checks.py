"""Exercise the writer on the four predeclared historical disagreements in new local stores."""
import argparse
import gzip
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
from uuid import uuid4

from run_shadow import binding_for, sha, write
from window_writer import HERE, ROOT, ClockRecorder, WindowCommitter, WindowEvidence, WindowIntegrityError, content_hash, require
from responsivegpt.application.control_proposal import control_context
from responsivegpt.application.preference_committer import PreferenceCommitter
from responsivegpt.domain.feedback import FeedbackEvent
from responsivegpt.domain.preference_state import SCHEMA_VERSION
from responsivegpt.infrastructure.execution_store import ExecutionStore
from responsivegpt.infrastructure.state_store import StateStore
from responsivegpt.simulation.longitudinal_env import LongitudinalEnv

R3 = HERE.parent/"20261126_g6_feedback_window_r3_v1"
PAIR = "dev-cloud-v7-0005__full__v10"
BOUNDARY = "dev-cloud-v7-0001__full"


def read(path):
    return json.loads(path.read_bytes())


def sources():
    require(sha(R3/"manifest.json") == "fcb599d05a5ad684c3aacdb5b5af2b5746d73edfb2edb42764342d2409bcf89f","R3 identity")
    require(sha(R3/"historical.json") == read(R3/"manifest.json")["files"]["historical.json"],"R3 diagnostic")
    report = read(R3/"historical.json")
    chosen = {(r["slot"],r["source_frame"]):r for r in report["windows"]
              if r["v1_reason"]=="held_uninformative" and r["qualification"] in ("informative","unknown")}
    require(set(chosen)=={(PAIR,0),(PAIR,300),(BOUNDARY,360),(BOUNDARY,420)},"registered selection")
    archives = {}
    for slot in (PAIR,BOUNDARY):
        paths = [ROOT/k for k,v in report["inputs"].items() if Path(k).parent.name == slot and sha(ROOT/k)==v]
        require({p.name for p in paths}=={"config.json","trajectory.jsonl.gz"},"raw archive identity")
        root = paths[0].parent
        ids = {i for s,t in chosen if s==slot for i in range(max(0,t-1),t+15)}
        with gzip.open(root/"trajectory.jsonl.gz","rt") as stream:
            rows = {r["source_frame"]:r for r in map(json.loads,stream) if r["source_frame"] in ids}
        archives[slot] = (read(root/"config.json"),rows)
    return chosen,archives


class Probe:
    def __init__(self, root, source, starts):
        config,self.rows = source
        self.root=root
        self.programs,self.initial=config["programs"],config["initial"]
        self.user=self.rows[starts[0]]["execution"]["outcome"]["user_id"]
        owner = SimpleNamespace(run_id=uuid4().hex,identity_hash=content_hash({"purpose":"sparse controlled mechanism fixture","starts":starts,"initial":self.initial}))
        self.binding=binding_for(SimpleNamespace(owned=owner))
        self.journal=ExecutionStore(root/"execution.sqlite",run_id=owner.run_id,identity_hash=owner.identity_hash,create=True)
        self.store=StateStore(root/"preferences.sqlite",run_id=owner.run_id,create=True)
        self.old=PreferenceCommitter(self.store,protocol="online_predict_then_feedback")
        self.old.initialize(self.user,values=self.rows[starts[0]]["execution"]["effective_snapshot"]["values"])
        self.evidence=WindowEvidence(root,self.binding,self.initial,self.programs)
        self.writer=WindowCommitter(self.old,self.evidence)
        self.recorder=ClockRecorder(StateStore(self.store.path,run_id=owner.run_id,read_only=True),self.binding)
        self.details=[]

    def segment(self, first, last, *, decision=False, missing=None):
        record=self.rows[first]
        ep=record["episode_id"]
        state=record["execution"]["outcome"]["before"]
        env=LongitudinalEnv(user_id=self.user,episode_id=ep,program=self.programs[int(ep.split(":")[1])],
                            initial=self.initial,source_offset=first-state["local_frame"],state=state)
        for i in range(first,last+1):
            row=self.rows[i]["execution"]
            snap=self.writer.snapshot(self.user,now_s=i/5,context_group_id=env.context_group_id)
            did=f"{ep}:frame:{i}"
            if decision and i==first:
                self.writer.record_decision(snap,decision_id=did,window_end_time_s=(i+15)/5,
                          longitudinal_observation=env.observation(),controller_bias=row["bias_mps2"])
            control=dict(control_context(snap,did),longitudinal_bias_mps2=row["bias_mps2"])
            checked=self.recorder.check(env.observation(),snap,decision_id=did,raw_proposal=control,episode_id=ep)
            actual=self.recorder.execute(env,checked)
            require(all(content_hash(actual[k])==content_hash(row[k]) for k in ("controller","outcome")),"new physics differs from source")
            if i != missing:
                self.journal.put(i,"checked",checked)
                self.journal.put(i,"outcome",dict(episode_id=ep,execution=actual))

    def deliver(self,start,reference,sign=None,missing=None):
        if start:
            self.segment(start-1,start-1)
        self.segment(start,start+14,decision=True,missing=missing)
        ep=start//300
        did=f"episode:{ep}:frame:{start}"
        end=(start+15)/5
        now=(start+16)/5
        self.writer.record_score(self.user,did,scored_at_time_s=end)
        event=FeedbackEvent.parse(dict(schema_version=SCHEMA_VERSION,user_id=self.user,target_decision_id=did,
            feedback_id="P1:"+did,source="controlled_simulation",kind="behavior_comparison",scope="persistent",
            observed_at_time_s=end,arrived_at_time_s=now,expires_at_time_s=None,dimension=reference["dimension"],
            direction=reference["direction"] if sign is None else sign,raw_text="controlled mechanism test input"))
        self.evidence.delivered[event.feedback_id]=event.content_hash
        with self.store.connection() as db:
            old=self.old._eligibility(db,event,self.user,now)
        result=self.writer.ingest(self.user,event.to_dict(),now_s=now)
        new=self.evidence.results.get(event.feedback_id,{}).get("result",{})
        self.details.append(dict(start=start,v1_reason=old[1],candidate=result,window=new,event_hash=event.content_hash,
                                 direction=event.direction,dimension=event.dimension))
        require(old[:2]==("held","held_uninformative"),"positive disagreement did not reach the legacy gate")
        return event.feedback_id


def exercise(root, label, chosen, archives):
    slot = BOUNDARY if label=="other_disagreements" else PAIR
    starts = [360,420] if slot==BOUNDARY else [0] if label=="missing" else [0,300]
    p=Probe(root,archives[slot],starts)
    ids=[p.deliver(start,chosen[(slot,start)],sign=-1 if label=="opposite" and start==300 else None,
                   missing=4 if label=="missing" else None) for start in starts]
    now=(starts[-1]+16)/5
    details=dict(run_id=p.store.run_id,slot=slot,windows=p.details)
    if label=="other_disagreements":
        require([r["candidate"]["status"] for r in p.details]==["pending","held"] and
                p.details[-1]["window"]["status"]=="hold_unobservable","empty feasible set admitted")
    elif label=="missing":
        require(p.details[0]["candidate"]["reason"]=="window_hold_missing_journal_frame","incomplete window admitted")
    elif label=="tamper":
        p.evidence.results[ids[0]]["result"]["status"]="hold"
        try:
            p.writer.prepare(p.user,ids,now_s=now,proposal_id="test")
        except WindowIntegrityError as err:
            details["integrity_stop"]=str(err)
        else:
            raise AssertionError("tampered receipt reused")
    else:
        require(all(r["candidate"]["status"]=="pending" for r in p.details),"individual window held")
        proposal=p.writer.prepare(p.user,ids,now_s=now,proposal_id="pair")
        if label=="opposite":
            require(proposal.get("reason")=="uncertain_consensus","opposite directions authorized")
            details["proposal"]=proposal
        else:
            require(proposal["delta"]==.5 and set(proposal["evidence_ids"])==set(ids),"wrong update")
            class Interrupted(Exception):
                pass
            def fault(phase):
                if phase==label:
                    raise Interrupted()
            p.writer.fault=fault
            try:
                p.writer.commit(p.user,proposal,now_s=now)
            except Interrupted:
                pass
            else:
                raise AssertionError("missed transaction interruption")
            reopened=StateStore(p.store.path,run_id=p.store.run_id)
            details["immediately_after_fault"]=dict(version=reopened.load(p.user).version,
                                  consumed=[reopened.feedback(p.user,f)["consumed_version"] for f in ids])
            expected=(0,[None,None]) if label=="before_commit" else (1,[1,1])
            require((reopened.load(p.user).version,details["immediately_after_fault"]["consumed"])==expected,"split transaction")
            # Reopen both sides. Rebuild evidence only from delivered input and the original journal.
            new_evidence=WindowEvidence(root,p.binding,p.initial,p.programs)
            new_evidence.delivered=dict(p.evidence.delivered)
            writer=WindowCommitter(PreferenceCommitter(reopened),new_evidence)
            retry=writer.commit(p.user,proposal,now_s=now)
            require(retry["status"]=="committed" and bool(retry.get("replayed"))==(label=="after_commit"),"wrong retry result")
            details["retry"]=retry
    details["version"]=p.store.load(p.user).version
    details["votes"]=[(f,p.store.feedback(p.user,f)["status"],p.store.feedback(p.user,f)["consumed_version"]) for f in ids]
    require(details["version"]==int(label in ("before_commit","after_commit")),"unexpected write")
    return details


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("output",type=Path)
    dest=parser.parse_args().output
    chosen,archives=sources()
    results={}
    with tempfile.TemporaryDirectory() as tmp:
        for label in ("before_commit","after_commit","opposite","other_disagreements","missing","tamper"):
            path=Path(tmp)/label
            path.mkdir()
            results[label]=exercise(path,label,chosen,archives)
    write(dest,results)


if __name__=="__main__":
    main()
