from contextlib import ExitStack, closing, contextmanager
from dataclasses import replace
import json
import os
from pathlib import Path
import sqlite3
import sys
import time
from unittest.mock import patch

import httpx
import pytest

from responsivegpt.application import g6_cloud_contract as contract, g6_sdk_release as sdk
from responsivegpt.application import g6_cloud_runtime as rt
from responsivegpt.application.effective_snapshot import EffectiveSnapshot
from responsivegpt.application.planning_schema import default_planning_output
from responsivegpt.domain.preference_state import PARAMETERS
from responsivegpt.infrastructure.atomic_io import append_json_record
from responsivegpt.infrastructure.request_ledger import RequestLedger
from scripts import g6_dev05_launcher_handoff as launch, provision_g6_dev05_money as owner
from tests.test_g6_dev05_owner_setup import batch, checked, template


def probe_inputs(batch):
    path, grant, key, signer = batch
    plan = json.loads(path.read_bytes())
    plan["execution"] = sdk.manifest_contract()
    path.write_bytes(owner.encode(plan))
    grant.update(plan_sha256=owner.digest(path.read_bytes()),slot_cap=100000,unit_cap=200000,
                 batch_cap=300000,covered_nano_usd=300000)
    setup = checked(batch)
    trust = setup.provision()
    raw = owner.encode(grant)
    release = owner.encode(dict(purpose=sdk.PURPOSE, plan_sha256=grant["plan_sha256"],
            grant_sha256=owner.digest(raw), policy_sha256=trust.policy_sha256,
            not_before=grant["not_before"], expires_at=grant["expires_at"]))
    path.with_name("authorization.json").write_bytes(release)
    a = launch.Anchors(path,key.public_key().public_bytes_raw(),raw,key.sign(owner.GRANT_DOMAIN+raw),
            owner.digest(raw),trust.policy_sha256,owner.digest(release),key.sign(sdk.DOMAIN+release))
    return setup,a


@pytest.fixture
def kit(batch):
    path, grant, _, signer = batch
    setup,a = probe_inputs(batch)
    sid = next(iter(setup.roster))
    slot = setup.slots[sid]
    root = path.parent/"runs"/sid
    cfg = launch.config_for(setup,slot,a)
    now = sdk.wall_seconds()
    common = dict(plan_sha256=grant["plan_sha256"],authorization_sha256=a.release_sha256,
                  supervisor_pid=os.getppid())
    batch_marker = owner.encode(dict(common, execution_kind="OFFLINE_SDK_PROBE", started_wall_s=now,deadline_wall_s=now+55,
                                    power_guard={"fixture_awake":True}))
    slot_marker = owner.encode(dict(common,slot_id=sid,deadline_wall_s=now+50))
    path.with_name("batch-started.json").write_bytes(batch_marker)
    path.with_name(sid+".started.json").write_bytes(slot_marker)
    path.with_name("batch-status.json").write_bytes(owner.encode(dict(common,stop_policy=contract.STOP_POLICY,
        runs=[dict(slot_id=s,status="STARTED_WITHOUT_FINAL_STATUS" if s==sid else "NOT_STARTED") for s in setup.roster])))
    access = sdk.SDKRelease(a, os.getpid(),owner.digest(batch_marker),owner.digest(slot_marker))
    with closing(launch.new_study_owner(root,cfg,launch.public_study(cfg,slot))) as run:
        RequestLedger(root/"requests.sqlite",run_id=run.run_id,identity_hash=run.identity_hash,
                      run_limits=cfg["run_limits"]).close()
        kw = dict(authorization_sha256=a.release_sha256)
        msg = setup.enrollment(sid,a.policy_sha256,**kw)
        setup.enrollment(sid,a.policy_sha256,signature=signer.sign(msg),**kw)
        yield root,run,cfg,access


@contextmanager
def local_http(root, cfg):
    from responsivegpt.infrastructure import llm_jiekou
    env = dict(PRIMARY_MODEL="gpt-5.2",JIEKOU_API_KEY="not-a-provider-key",
               OLLAMA_EMBED_MODEL=cfg["g6_binding"]["binding"]["embedding_model"],
               OLLAMA_EMBED_DIGEST=cfg["g6_binding"]["binding"]["embedding_digest"])
    sdk_class = llm_jiekou.OpenAI
    def construct(**kwargs):
        append_json_record(root/"peer.jsonl", dict(event="construct",pid=os.getpid()))
        return sdk_class(**kwargs)
    def reply(transport, req):
        assert req.method=="POST" and str(req.url)==contract.G6_BASE_URL+"/chat/completions"
        append_json_record(root/"peer.jsonl",dict(event="http", pid=os.getpid()))
        data = dict(id="mock",object="chat.completion",created=1,model="gpt-5.2",
            choices=[dict(index=0,finish_reason="stop",message=dict(role="assistant",
                        content=json.dumps(default_planning_output("local SDK transport test"))))],
            usage=dict(prompt_tokens=4,completion_tokens=2,total_tokens=6))
        return httpx.Response(200,json=data)
    def awake(protection):
        assert protection == {"fixture_awake":True}
    with ExitStack() as stack:
        for obj, name, sub in ((contract,"load_private_env",lambda:env), (sdk,"verify_awake",awake),
                               (contract,"verify_awake",awake), (httpx.HTTPTransport,"handle_request",reply),
                               (llm_jiekou,"OpenAI",construct)):
            stack.enter_context(patch.object(obj,name,sub))
        yield


def offline_worker(pipe,root,run_id,identity_hash,config,fault_spec=None,*,sdk_release):
    from scripts.audit_g6_dev05_evaluator_handoff import guard
    sys.addaudithook(guard)
    with local_http(Path(root),config):
        rt.slow_worker(pipe,root,run_id,identity_hash,config,fault_spec,sdk_release=sdk_release)


class LocalSDKWorker(rt.G6SlowProcess):
    entry = staticmethod(offline_worker)


def components(kit):
    root,run,cfg,access = kit
    return rt.model_components(root,run.run_id,run.identity_hash,cfg,role="fast",sdk_release=access)


def events(root):
    path = root/"peer.jsonl"
    return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []


def exercise_local_sdk(kit):
    root,run,cfg,access = kit
    with local_http(root,cfg):
        model,_,_,ledger,_ = components(kit)
        with closing(ledger), closing(model.client), model.usage_context("reactive"):
            model._complete("test","fast","gpt-5.2",max_completion_tokens=8)
            inbox = rt.SlowTaskStore(root/"slow.sqlite",run_id=run.run_id,
                method_identity=dict(identity_hash=run.identity_hash,source_protocol="responsivegpt_execution_w6_v1"),
                create=True)
            snap = EffectiveSnapshot(cfg["users"][0],0,"synthetic",0,"risk","group",0.,
                tuple((k,(v[0]+v[1])/2) for k,v in PARAMETERS.items()),())
            inbox.observe(snap)
            with closing(LocalSDKWorker(root,run,cfg,sdk_release=access)) as worker:
                for frame in (1,2):
                    tid = "task-"+str(frame)
                    payload=dict(dataset="highd",driver_type="balanced",feedback="",planning_interval=5,
                                 current_frame=frame,time_horizon_s=2.,recent_scene_summaries="",
                                 recent_safety_summaries="",recent_decision_summaries="",current_safety_snapshot="")
                    # Separate synthetic users avoid collecting a prior response into preference state.
                    current = replace(snap,user_id="test"+str(frame))
                    inbox.observe(current)
                    inbox.enqueue(task_id=tid,kind="risk_planning",snapshot=current,payload=payload,
                                  cache_context=dict(user_id=current.user_id,effective_snapshot_hash=current.effective_hash))
                    assert worker.execute_and_wait(tid,inbox=inbox,ledger=ledger)["status"]=="responded"
                assert worker.process.is_alive()
                slow_pid = worker.process.pid
    assert slow_pid != os.getpid()
    with closing(sqlite3.connect(root.parent.parent/owner.money.BOOK)) as db:
        assert dict(db.execute("SELECT role,pid FROM sdk_roles WHERE slot=?", (root.name,))) == {"fast":os.getpid(),"slow":slow_pid}
        assert db.execute("SELECT COUNT(*),SUM(actual) FROM charges WHERE slot=?", (root.name,)).fetchone() == (3,24)
    assert events(root) == [dict(event=e,pid=p) for e,p in
            (("construct",os.getpid()),("http",os.getpid()),("construct",slow_pid),("http",slow_pid),("http",slow_pid))]


def test_fast_and_persistent_slow_sdk_use_same_process_as_claim(kit):
    exercise_local_sdk(kit)


@pytest.mark.parametrize("fault", ["no_send_signature","plan","release","owner","receipt","batch_claim","slot_claim"])
def test_invalid_release_never_constructs_sdk(kit, batch, fault):
    root,run,cfg,access=kit
    a=access.anchors
    if fault=="no_send_signature":
        sig=batch[2].sign(launch.DOMAIN+a.plan.with_name("authorization.json").read_bytes())
        access=replace(access,anchors=replace(a,release_signature=sig))
    if fault=="plan": a.plan.write_bytes(a.plan.read_bytes()+b" ")
    if fault=="release": a.plan.with_name("authorization.json").write_bytes(b"{}")
    if fault=="owner": access=replace(access,owner_pid=os.getpid()+1)
    if fault=="receipt": (root/owner.receipt.SIGNATURE).unlink()
    if fault=="batch_claim": access=replace(access,batch_claim_sha256="0"*64)
    if fault=="slot_claim": access=replace(access,slot_claim_sha256="0"*64)
    with local_http(root,cfg), pytest.raises(PermissionError):
        components((root,run,cfg,access))
    assert events(root)==[]


@pytest.mark.parametrize("fault", ["release_after_first","deadline_after_first","cap","replay","late_budget_stop",
                                   "out_of_order","plan_at_sdk","authority_at_sdk","role_at_sdk"])
def test_atomic_stop_before_next_sdk(kit,monkeypatch,fault):
    root,run,cfg,access=kit
    book=root.parent.parent/owner.money.BOOK
    with local_http(root,cfg):
        model,_,_,ledger,_=components(kit)
        with closing(ledger), closing(model.client), model.usage_context("reactive"):
            model._complete("t","first","gpt-5.2",max_completion_tokens=8)
            if fault=="release_after_first": access.anchors.plan.with_name("authorization.json").write_bytes(b"{}")
            if fault=="deadline_after_first": monkeypatch.setattr(sdk,"wall_seconds",lambda:float("inf"))
            if fault=="out_of_order":
                path = access.anchors.plan.with_name("batch-status.json")
                state = json.loads(path.read_bytes())
                state["runs"][1]["status"]="STARTED_WITHOUT_FINAL_STATUS"
                path.write_bytes(owner.encode(state))
            if fault in ("late_budget_stop","plan_at_sdk","authority_at_sdk","role_at_sdk"):
                original=model._send_request
                def after_reservation(kwargs):
                    if fault in ("plan_at_sdk","authority_at_sdk"):
                        path = access.anchors.plan if fault=="plan_at_sdk" else access.anchors.plan.with_name("authorization.json")
                        path.write_bytes(path.read_bytes()+b" ")
                    else:
                        with closing(sqlite3.connect(book)) as db:
                            if fault=="role_at_sdk": db.execute("UPDATE sdk_roles SET pid=0")
                            else: db.execute("UPDATE owner SET stop='prior role stopped'")
                            db.commit()
                    return original(kwargs)
                monkeypatch.setattr(model,"_send_request",after_reservation)
            if fault=="replay":
                with pytest.raises(PermissionError):
                    components(kit)
            with pytest.raises(PermissionError):
                model._complete("t","x"*(100000 if fault=="cap" else 2),"gpt-5.2",max_completion_tokens=8)
    assert events(root) == [dict(event=e,pid=os.getpid()) for e in ("construct","http")]
    with closing(sqlite3.connect(book)) as db:
        assert db.execute("SELECT stop FROM owner").fetchone()[0]
        assert db.execute("SELECT COUNT(*) FROM charges WHERE actual IS NOT NULL").fetchone()==(1,)
