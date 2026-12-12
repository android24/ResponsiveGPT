"""One disclosed, disconnected full-arm workload. No private evaluator or provider."""
from contextlib import closing, contextmanager
from contextvars import ContextVar
import gzip
import json
from pathlib import Path
import sys
from unittest.mock import patch

import httpx

from responsivegpt.application import g6_cloud_runtime as rt
from responsivegpt.infrastructure.atomic_io import atomic_json
from responsivegpt.infrastructure.contract_transport import ContractTransport
from responsivegpt.infrastructure.execution_store import unpack_body
from responsivegpt.domain.preference_state import content_hash
from scripts import provision_g6_dev05_money as owner
from scripts.g6_dev05_sdk_supervisor import connection
from scripts.report_g6_frozen_preference import slot_report
from tests.test_g6_sdk_release import local_http


active_fixture=ContextVar("disclosed_local_http",default=None)


def public_goal(user):
    return {user:dict(following_margin_s=2.8,comfort_jerk_mps3=1.1,progress_speed_mps=17.0)}


@contextmanager
def fixture_clients(root,cfg):
    transport = ContractTransport(root)
    def reply(_, request):
        owner.require(str(request.url)==rt.G6_BASE_URL+"/chat/completions", "unexpected fixture endpoint")
        body=json.loads(request.content)
        if "\nRead-only request identity:\n" in body["messages"][-1]["content"]:
            content='{"longitudinal_bias_mps2":0.0}'
        else:
            content=transport.chat(**body).choices[0].message.content
        return httpx.Response(200,json=dict(id="offline",object="chat.completion",created=1,model="gpt-5.2",
            choices=[dict(index=0,finish_reason="stop",message=dict(role="assistant",content=content))],
            usage=dict(prompt_tokens=6,completion_tokens=4,total_tokens=10)))
    def embedding(_,url,*,json,timeout):
        owner.require(url=="http://localhost:11434/api/embeddings","unexpected embedding endpoint")
        return transport.embedding(url,json=json,timeout=timeout)
    with local_http(root,cfg), patch.object(httpx.HTTPTransport,"handle_request",reply), \
            patch("responsivegpt.infrastructure.embed_ollama.requests.Session.post",embedding):
        token=active_fixture.set((root,owner.digest(owner.encode(cfg))))
        try:
            yield
        finally:
            active_fixture.reset(token)


def worker(pipe,root,run_id,identity,config,fault_spec=None,*,sdk_release):
    from scripts.audit_g6_dev05_evaluator_handoff import guard
    sys.addaudithook(guard)
    with fixture_clients(Path(root),config):
        rt.slow_worker(pipe,root,run_id,identity,config,fault_spec,sdk_release=sdk_release)


class OfflineSlow(rt.G6SlowProcess):
    entry=staticmethod(worker)


def read(root,name):
    return json.loads(owner.receipt.read(root/name))


def verify_result(root,run,identity):
    score=slot_report(root)
    saved=read(root,"disclosed-score.json")
    capsule=read(root,"freeze-capsule.json")
    summary=read(root,"summary.json")
    counts=capsule["table_counts"]
    owner.require(saved==score and read(root,"evaluation/targets.json")["targets"]==
                  public_goal(read(root,"config.json")["users"][0]),"score or disclosed target changed")
    owner.require(run==score["run_id"]==summary["run_id"]==capsule["run_id"]==
                  read(root,"candidate-entry.json")["run_id"]==read(root,"candidate-windows.json")["run_id"]
                  and identity==capsule["owned_identity_hash"]==summary["candidate_entry"]["execution_identity"],
                  "mixed study identities")
    exec_owner=read(root,"execution.owner.json")
    owner.require(exec_owner["run_id"]==run and exec_owner["identity_hash"]==identity and
                  all(read(root,f)["run_id"]==run for f in ("preferences.sqlite.owner.json","slow.sqlite.owner.json",
                      "evaluation/scores.owner.json")),"foreign component owner")
    with connection(root/"execution.sqlite") as db, gzip.open(root/"trajectory.jsonl.gz","rt") as trace:
        owner.require([json.loads(r[0]) for r in db.execute("SELECT body FROM owner")]==[exec_owner],
                      "foreign execution journal")
        rows=db.execute("SELECT frame_id,body,body_hash FROM phases WHERE phase='outcome' ORDER BY frame_id")
        for index,(logged,line) in enumerate(zip(rows,trace,strict=True)):
            frame,body,digest=logged
            row=unpack_body(body)
            owner.require(frame==index and content_hash(row)==digest and
                          json.loads(line)==dict(source_frame=index,**row),"execution and export disagree")
        owner.require(db.execute("SELECT COUNT(*) FROM phases WHERE phase='outcome'").fetchone()==(900,),
                      "missing source frames")
    owner.require(summary["technical_complete"] and summary["source_frames"]==900 and
                  capsule["source_frame"]==600 and capsule["writer_token_revoked"] and summary["frozen_state_checks"]==300
                  and summary["frozen_store_unchanged"] and owner.digest((root/"preferences.sqlite").read_bytes())
                  ==capsule["preference_store_sha256"] and 0<counts["feedback"]<=8 and
                  summary["formal_result_eligibility"]=="ENGINEERING_ONLY" and
                  score["status"]!="invalid" and score["safety"]["observed_frames"]==300,
                  "incomplete study, frozen state or score")
    return score


def exercise_full(root,cfg,stage,slot):
    run=stage.owned
    runner_type=owner.routing.select(owner.routing.SCOPE,slot).runner_type()
    with fixture_clients(root,cfg), closing(runner_type(root,cfg,public_goal(cfg["users"][0]),staged_probe=stage)) as study:
        summary=study.run()
        owner.require(summary["technical_complete"], "disclosed runner stopped: "+summary["status"])
        atomic_json(root/"disclosed-score.json",slot_report(root))
        verify_result(root,run.run_id,run.identity_hash)
