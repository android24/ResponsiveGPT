"""Opt-in G6 offline adapter. R4 provenance stays local; worker and committer see one task."""
from copy import deepcopy
from inspect import getclosurevars
import json
from pathlib import Path
import sys
from types import SimpleNamespace

from responsivegpt.application import g6_window_candidate as r4
from responsivegpt.application.g6_persistent_write_contrast import PersistentWriteStudy
from responsivegpt.application.slow_tasks import SlowTaskStore
from responsivegpt.domain.preference_state import content_hash
from responsivegpt.infrastructure.atomic_io import atomic_json

VERSION = "g6_visible_window_v2"


def require(condition, reason):
    if not condition:
        raise RuntimeError(reason)


def visible_window(item, source, receipt, owner, now):
    """Validate the owned R4 receipt, then project only completed, observable facts."""
    fid = item["feedback"]["feedback_id"]
    event, cap, window, result = source["feedback"], source["capsule"], source["window"], receipt["result"]
    require(all((x["run_id"],x["identity_hash"]) == owner for x in (source["owner"],cap,*cap["frames"])),
            "foreign window owner")
    require(receipt["method_hash"] == r4.METHOD and receipt["input_hash"] == content_hash(source) and
            receipt["result_hash"] == content_hash(result), "invalid private window receipt")
    require(event["feedback_id"] == fid and content_hash(event) == item["feedback_hash"] and
            item["feedback"] == {k:v for k,v in event.items() if k!="raw_text"} and
            cap["decision"] == item["decision_id"] == event["target_decision_id"] and
            cap["user"] == event["user_id"] and result["coordinate"] == event["dimension"] and
            result["direction"] == event["direction"] and result["status"] == "informative", "unbound feedback")
    start = cap["start"]
    require(len(window) == len(cap["frames"]) == result["exact_frames"] == 15 and
            (start+15)/5 <= event["observed_at_time_s"] <= event["arrived_at_time_s"] <= now,
            "window unavailable at decision time")
    facts = []
    for frame,(row,cut) in enumerate(zip(window,cap["frames"],strict=True),start):
        out = row["execution"]["outcome"]
        obs = out["observation"]
        require(row["source_frame"] == cut["frame"] == obs["source_frame"] == frame and
                row["episode_id"] == cap["episode"] and obs["user_id"] == cap["user"], "window frame binding")
        facts.append([frame,obs["gap_m"],obs["ego_speed_mps"],obs["lead_speed_mps"],
                      out["actual_accel_mps2"],out["actual_jerk_mps3"]])
    return dict(schema=VERSION, start_frame=start, frames=15, coordinate=result["coordinate"],
                direction=result["direction"], status="informative", directional_response=result["directional_response"],
                observations_sha256=content_hash(facts))


def link(task, private, owner):
    return dict(schema=VERSION, run_id=owner[0], identity_hash=owner[1], task_id=task["task_id"],
                visible_task_sha256=content_hash(task), windows=private)


def verify_link(task, record, inputs, receipts, owner):
    private = {}
    for item,c in zip(task["evidence"], task["required_conclusions"]["constraints"],strict=True):
        event = item["feedback"]
        require("window_qualification" not in item and "window_result_hash" not in c,
                "private R4 receipt in public task")
        if (event["kind"],event["scope"]) != ("behavior_comparison","persistent"):
            require("verified_window" not in item and "verified_window_sha256" not in c, "unexpected qualification")
            continue
        fid = event["feedback_id"]
        v = visible_window(item,inputs[fid],receipts[fid],owner,task["snapshot"]["source_time_s"])
        require(item["verified_window"] == v and c["verified_window_sha256"] == content_hash(v) and
                c["selectability"]=="window_informative" and c["decision_id"]==item["decision_id"], "public evidence drift")
        private[fid] = {k:receipts[fid][k] for k in ("method_hash","input_hash","result_hash")}
    require(record == link(task,private,owner), "foreign or modified private task link")


def project(raw, inputs, receipts, owner):
    task = deepcopy(raw)
    private = {}
    for item,c in zip(task["evidence"],task["required_conclusions"]["constraints"],strict=True):
        event = item["feedback"]
        if (event["kind"],event["scope"]) != ("behavior_comparison","persistent"):
            continue
        fid = event["feedback_id"]
        receipt = receipts[fid]
        private[fid] = item.pop("window_qualification")
        require(private[fid] == {k:receipt[k] for k in ("method_hash","input_hash","result_hash")} and
                c.pop("window_result_hash")==receipt["result_hash"], "unbound native qualification")
        v = visible_window(item,inputs[fid],receipt,owner,task["snapshot"]["source_time_s"])
        item["verified_window"] = v
        c["verified_window_sha256"] = content_hash(v)
    record=link(task,private,owner)
    verify_link(task,record,inputs,receipts,owner)
    return task,record


class VisibleWriteStudy(PersistentWriteStudy):
    """Fresh study only. Do not modify the sealed R4 implementation or other study instances."""
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        try:
            self._install_projection()
        except BaseException:
            self.close()
            raise

    def _install_projection(self):
        inbox, evidence = self.session.slow_tasks, self.evidence
        owner = (self.owned.run_id,self.owned.identity_hash)
        # Recompose the sealed R4 enqueue decorator with one adapter immediately
        # before durable enqueue. Reject unknown wrappers rather than bypassing them.
        wrapper = inbox.enqueue
        captured = getclosurevars(wrapper).nonlocals
        writer = sys.modules["window_writer"]
        require(Path(writer.__file__).resolve()==r4.WRITER/"window_writer.py" and
                wrapper.__code__ in writer.bind_slow_payload.__code__.co_consts and
                captured=={"enqueue":SlowTaskStore.enqueue.__get__(inbox),"evidence":evidence},
                "unrecognized native enqueue wiring")
        folder=self.root/"private-window-links"
        folder.mkdir(exist_ok=False)
        def private_path(task_id):
            require(isinstance(task_id,str) and len(task_id)==64 and all(x in "0123456789abcdef" for x in task_id),
                    "unexpected task id")
            return folder/(task_id+".json")
        def enqueue(**kw):
            if kw["kind"]=="preference":
                public,record = project(kw["payload"],evidence.inputs,evidence.results,owner)
                require(public["task_id"]==kw["task_id"], "task ownership mismatch")
                path=private_path(kw["task_id"])
                if path.exists():
                    require(json.loads(path.read_bytes())==record, "private link conflict")
                else:
                    atomic_json(path,record)
                kw={**kw,"payload":public}
            return captured["enqueue"](**kw)
        pipeline=SimpleNamespace(enqueue=enqueue)
        writer.bind_slow_payload(pipeline,evidence)
        inbox.enqueue=pipeline.enqueue
        native_collect=inbox.collect
        def collect(task_id,committer,**kw):
            row=inbox.get(task_id)
            if row and row["kind"]=="preference":
                task=json.loads(row["body"])["payload"]
                verify_link(task,json.loads(private_path(task_id).read_bytes()),evidence.inputs,evidence.results,owner)
            return native_collect(task_id,committer,**kw)
        inbox.collect=collect
        code_sha=r4.digest(Path(__file__))
        self.session.reactive.cache_namespace["write_context_evidence"]=content_hash([VERSION,code_sha])
        atomic_json(self.root/"write-context-adapter.json", dict(schema=VERSION,source_sha256=code_sha,
                    run_id=owner[0],identity_hash=owner[1],r4_method=r4.METHOD))
