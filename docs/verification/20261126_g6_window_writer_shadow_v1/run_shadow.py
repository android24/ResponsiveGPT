"""Run one predeclared, offline adaptation and frozen-evaluation study in a fresh directory."""
import argparse
import gzip
import json
from pathlib import Path
import shutil
import socket
import tempfile
import traceback

from window_writer import CLOCK, HERE, METHOD, ROOT, ClockRecorder, WindowCommitter, WindowEvidence, bind_slow_payload, content_hash, require
from ledger_snapshot import export_ledger
from responsivegpt.application.g6_staged import StagedDevelopmentRunner, sha
from responsivegpt.infrastructure.state_store import StateStore

USER = "owned-clock-fixture"
INITIAL = dict(ego_speed_mps=20.,lead_speed_mps=20.,gap_m=85.,previous_accel_mps2=0.)
TARGET = dict(progress_speed_mps=29.,following_margin_s=3.5,comfort_jerk_mps3=1.5)
PLAN = ROOT/"docs/plans/20261126_g6_window_writer_shadow_v1/experiment-plan.md"


def write(path, value):
    with path.open("x") as stream:
        json.dump(value,stream,ensure_ascii=False,indent=2,allow_nan=False)
        stream.write("\n")


def binding_for(run):
    code = {f.name:sha(f) for f in (HERE/"window_writer.py",Path(__file__),CLOCK/"clock_replay.py",HERE/"ledger_snapshot.py")}
    identity = dict(method=METHOD, code=code,plan_sha256=sha(PLAN),clock_manifest=sha(CLOCK/"manifest.json"),
                    controls_sha256=sha(PLAN.with_name("negative-controls.md")),ledger_plan_sha256=sha(PLAN.with_name("ledger-recheck.md")))
    require(identity["clock_manifest"]=="c0ffc8ef7494a367aa2567725ca9cf2e6efcc060a261f230dc9d0b751c7daf32"
            and identity["plan_sha256"]=="62379d08d960ed7cdca93c0eb517cd9bda958f2591c185f8427c8150bb018123","upstream contract changed")
    return dict(identity=identity,method_hash=content_hash(identity),execution_identity=run.owned.identity_hash,run_id=run.owned.run_id)


class ShadowStudy(StagedDevelopmentRunner):
    def install(self):
        self.binding = binding_for(self)
        self.probes = {}
        self.evidence = WindowEvidence(self.root,self.binding,self.config["initial"],self.config["programs"])
        session = self.session
        session.reactive.cache_namespace["candidate_method_hash"] = self.binding["method_hash"]
        session.committer = WindowCommitter(session.committer,self.evidence)
        readonly = StateStore(session.committer.store.path, run_id=self.owned.run_id, read_only=True)
        self.executor = ClockRecorder(readonly,self.binding)
        bind_slow_payload(session.slow_tasks,self.evidence)
        # Intercept only the validated signed delivery, never the target or score receipt.
        due = self.evaluations.due
        def register_arrivals(user, now):
            events = due(user,now)
            if self.phase == "adaptation":
                for event in events:
                    digest = content_hash(event)
                    first = self.evidence.delivered.setdefault(event["feedback_id"],digest)
                    require(first == digest, "delivery identity conflict")
            return events
        self.evaluations.due = register_arrivals

    def _deliver(self,now):
        super()._deliver(now)
        writer = self.session.committer
        if self.phase == "adaptation" and self.frame in (299,599):
            self.probes[f"state_at_{self.frame}"] = writer.store.load(USER).to_dict()
        if self.phase == "adaptation" and "retries" not in self.probes and writer.store.load(USER).version > 0:
            with writer.store.connection() as db:
                row = db.execute("SELECT body FROM audits WHERE action='proposal_committed' ORDER BY sequence DESC LIMIT 1").fetchone()
                original = json.loads(row[0])["proposal"]
                event = json.loads(writer.store.feedback(USER,original["feedback_ids"][0])["body"])
            before = writer.store.load(USER).to_dict()
            retry = writer.commit(USER,original,now_s=now)
            redelivered = self.session.submit_queued_feedback(USER,event,now_s=now,context_group_id=self.env.context_group_id)
            new = dict(original,proposal_id="retry-consumed-with-fresh-id",source_profile_version=before["version"])
            refused = writer.commit(USER,new,now_s=now)
            after = writer.store.load(USER).to_dict()
            require(before == after and retry.get("replayed") and redelivered.get("replayed") and
                    refused.get("reason") == "evidence_not_pending", "feedback reused")
            self.probes["retries"] = dict(frame=self.frame,before=before,after=after,
                                          proposal_replay=retry,feedback_replay=redelivered,new_id=refused)
        if self.phase == "frozen_evaluation" and "frozen_write" not in self.probes:
            require(writer.token is None and writer.store.read_only, "frozen handle writable")
            try:
                self.session.submit_queued_feedback(USER,{},now_s=now,context_group_id=self.env.context_group_id)
            except PermissionError as error:
                self.probes["frozen_write"] = str(error)
            else:
                raise ValueError("frozen feedback accepted")


def export(run, out):
    write(out/"binding.json",run.binding)
    write(out/"window-inputs.json",run.evidence.inputs)
    write(out/"qualifications.json",run.evidence.results)
    write(out/"probes.json",dict(**run.probes,input_validations=run.evidence.validations))
    with run.evaluations.db() as db:
        rows = [dict(r) for r in db.execute("SELECT feedback_id,decision_id,arrived_at,body_hash,result FROM deliveries ORDER BY arrived_at")]
    write(out/"deliveries.json",rows)
    for name in ("execution.owner.json","study.json","config.json","run_identity.json","freeze-capsule.json","summary.json"):
        if (run.root/name).is_file():
            shutil.copyfile(run.root/name,out/name)
    export_ledger(run.ledger,out/"requests.sqlite.gz")
    for name in ("preferences.sqlite","slow.sqlite"):
        with (run.root/name).open("rb") as src, (out/(name+".gz")).open("xb") as dst:
            with gzip.GzipFile(fileobj=dst,mode="wb",mtime=0) as packed:
                shutil.copyfileobj(src,packed)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("output",type=Path)
    args = parser.parse_args()
    args.output.mkdir(parents=True,exist_ok=False)
    def deny(*a,**kw):
        raise RuntimeError("External socket prohibited in this study")
    socket.socket.connect = socket.socket.connect_ex = socket.create_connection = deny
    config = dict(max_frames=900,users=[USER],programs=["constant","brake_recover","pulse"],initial=INITIAL,
                  run_limits=dict(max_attempts=1200,max_tokens=3000000,stop_on_unresolved=True))
    with tempfile.TemporaryDirectory() as tmp:
        run = ShadowStudy(Path(tmp)/"study",config,{USER:TARGET},arm="full",evaluation_initial=INITIAL)
        try:
            run.install()
            result = run.run()
            require(result["technical_complete"],"runner incomplete")
            print(result["source_frames"],"frames;",run.evidence.validations,"qualification checks",flush=True)
        except BaseException:
            (args.output/"failure.txt").write_text(traceback.format_exc())
            raise
        finally:
            try:
                if hasattr(run,"evidence"):
                    export(run,args.output)
            finally:
                run.close()


if __name__ == "__main__":
    main()
