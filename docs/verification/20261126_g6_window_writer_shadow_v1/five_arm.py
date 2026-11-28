"""One matched engineering unit across five existing arm entry points, zero cloud transport."""
import argparse
import gzip
import json
from pathlib import Path
import shutil
import socket
import tempfile
import traceback

from run_shadow import HERE, INITIAL, PLAN, TARGET, USER, ShadowStudy, sha, write
from window_writer import content_hash, require
from ledger_snapshot import export_ledger
from responsivegpt.application.g6_staged import ARMS, StagedDevelopmentRunner


class FullArm(ShadowStudy):
    # Use the same normal delivery boundary as every control; leave out the deliberate retry probes.
    _deliver = StagedDevelopmentRunner._deliver


def run_arm(root, out, arm):
    full = arm == "full"
    cfg=dict(max_frames=900,users=[USER],programs=["constant","brake_recover","pulse"],initial=INITIAL,
             update_rule="risk_conditioned" if full else "transparent",reasoning_mode="structured" if full else "direct",
             run_limits=dict(max_attempts=1200,max_tokens=3000000,stop_on_unresolved=True))
    cls=FullArm if full else StagedDevelopmentRunner
    run=cls(root,cfg,{USER:TARGET},arm=arm,evaluation_initial=INITIAL)
    try:
        if full:
            run.install()
        result=run.run()
        with run.evaluations.db() as db:
            events=[dict(row) for row in db.execute("SELECT feedback_id,decision_id,arrived_at,body_hash,result FROM deliveries ORDER BY arrived_at")]
        with run.session.committer.store.connection() as db:
            proposals=[json.loads(r[0]) for r in db.execute("SELECT body FROM audits WHERE action='proposal_committed' ORDER BY sequence")]
        starts=[run.store.get(i,"outcome")["execution"]["outcome"]["before"] for i in (0,300,600) if run.store.get(i,"outcome")]
        write(out/"observations.json",dict(arm=arm,run=run.owned.run_id,execution_identity=run.owned.identity_hash,
              evaluator_identity=run.evaluations.owner["target_identity"],starts=starts,deliveries=events,
              committed=proposals,method_binding=run.binding if full else dict(arm=arm,study_sha256=run.study_sha256)))
        if full:
            write(out/"qualifications.json",run.evidence.results)
        require(result["technical_complete"] and result["source_frames"]==900 and result["frozen_state_checks"]==300
                and result["frozen_store_unchanged"] and result["cost"]["unresolved_requests"]==0, "incomplete arm or frozen drift")
        print(arm,result["source_frames"],len(proposals),flush=True)
    finally:
        try:
            for name in ("summary.json","freeze-capsule.json","study.json","config.json","run_identity.json","trajectory.jsonl.gz"):
                if (root/name).is_file():
                    shutil.copyfile(root/name,out/name)
            export_ledger(run.ledger,out/"requests.sqlite.gz")
            for name in ("preferences.sqlite",):
                with (root/name).open("rb") as src,(out/(name+".gz")).open("xb") as dst:
                    with gzip.GzipFile(fileobj=dst,mode="wb",mtime=0) as packed:
                        shutil.copyfileobj(src,packed)
        finally:
            run.close()


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("output",type=Path)
    out=parser.parse_args().output
    out.mkdir(parents=True,exist_ok=False)
    require((HERE/"verified-writer.json").is_file() and (HERE/"mechanism.json").is_file(),"writer acceptance inputs")
    write(out/"binding.json",dict(schema="g6_single_fixture_five_arm_engineering_v1",arms=ARMS,
          plan_sha256=sha(PLAN.with_name("five-arm-engineering.md")),adapter_sha256=sha(Path(__file__)),
          writer_check_sha256=sha(HERE/"verified-writer.json"),mechanisms_sha256=sha(HERE/"mechanism.json"),
          ledger_plan_sha256=sha(PLAN.with_name("ledger-recheck.md"))))
    def deny(*args,**kw):
        raise RuntimeError("Local transports only")
    socket.socket.connect=socket.socket.connect_ex=socket.create_connection=deny
    with tempfile.TemporaryDirectory() as tmp:
        for arm in ARMS:
            member=out/arm
            member.mkdir()
            try:
                run_arm(Path(tmp)/arm,member,arm)
            except Exception:
                (member/"failure.txt").write_text(traceback.format_exc())
                raise


if __name__=="__main__":
    main()
