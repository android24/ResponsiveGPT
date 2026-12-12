from contextlib import closing, contextmanager
from copy import deepcopy
from dataclasses import replace
import json

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
import pytest

from responsivegpt.application.g6_cloud_runner import CloudDevelopmentRunner
from scripts import g6_dev05_evaluator_owner as ev
from scripts.g6_dev05_evaluator_owner import handoff, owner
from tests.test_g6_dev05_launcher_handoff import batch, kit, template


@contextmanager
def staged(kit, sid):
    setup, _, a = kit
    slot = setup.slots[sid]
    cfg = handoff.config_for(setup, slot, a)
    user, = cfg["users"]
    values = ((2.8, 1.1, 17.) if slot["unit_id"].endswith("-01") else (1.4, 2.3, 24.))
    goal = {user:dict(zip(("following_margin_s","comfort_jerk_mps3","progress_speed_mps"),values))}
    root = setup.batch/"runs"/sid
    with closing(handoff.new_study_owner(root, cfg, handoff.public_study(cfg, slot))) as run:
        yield run, cfg, goal, owner.routing.select(owner.routing.SCOPE, slot).runner_type()


def issue(batch, a, run, cfg, goal, *, changes=None, signer=None):
    signer = signer or Ed25519PrivateKey.generate()
    key = signer.public_key().public_bytes_raw()
    _, body = ev.expectation(a, run, cfg, goal)
    receipt = ev.Receipt(a, key, batch[2].sign(ev.delegation(a,key)),
                         signer.sign(ev.message(dict(body, **(changes or {})))))
    return receipt


def test_two_goals_five_native_evaluators_each(kit, batch):
    setup, _, a = kit
    rows = []
    signer = Ed25519PrivateKey.generate()
    for sid in setup.roster:
        with staged(kit, sid) as (run,cfg,goal,runner):
            user, = goal
            receipt = issue(batch,a,run,cfg,goal,signer=signer)
            with pytest.raises(PermissionError,match="offline only"):
                runner(run.path, cfg, goal)
            evaluator, scores = runner.open_disclosed_evaluation(run,cfg,goal,receipt)
            row = dict(risk={"validity":"valid"},outcome=dict(user_id=user,actual_jerk_mps3=1.1,
                       outcome_time_s=0., after=dict(ego_speed_mps=17.,lead_x_m=47.6,ego_x_m=0.)))
            score = evaluator.score(user,[row],required_frames=1)
            assert score["status"] == "observed"
            scores.record(dict(decision_id="fixture",episode_id="fixture",user_id=user,scored_at_time_s=0.,score=score), None)
            envelope = json.loads((run.path/ev.CLAIM).read_bytes())
            claim = envelope["body"]
            assert scores.owner["target_identity"] == claim["target_identity"] and scores.owner["run_id"] == run.run_id
            assert all(not (run.path/n).exists() for n in ("config.json","requests.sqlite","execution.sqlite"))
            assert json.loads((run.path/"run_identity.json").read_bytes())["identity"]["config"] == cfg
            assert scores.get("fixture")["score"] == score
            rows.append(dict(slot=sid,run=run.run_id,identity=scores.owner["target_identity"],
                             synthetic_loss=score["value"],context=claim["context"],receipt=envelope))
            with pytest.raises(PermissionError,match="already opened"):
                runner.open_disclosed_evaluation(run,cfg,goal,receipt)
    assert len({r["run"] for r in rows}) == len(rows) == 10
    assert len({(r["identity"],r["context"],r["synthetic_loss"]) for r in rows[:5]}) == 1
    assert len({(r["identity"],r["context"],r["synthetic_loss"]) for r in rows[5:]}) == 1
    assert rows[0]["identity"] != rows[5]["identity"] and rows[0]["context"] != rows[5]["context"]
    assert rows[0]["synthetic_loss"] == pytest.approx(0) and rows[5]["synthetic_loss"] == pytest.approx(.30333333333333334)
    print("DISCLOSED_OWNER_RESULT="+json.dumps(dict(authority_key=a.authority_key.hex(),
          delegation_message=ev.delegation(a,receipt.evaluator_key).hex(), rows=rows),sort_keys=True))


@pytest.mark.parametrize("fault",["swapped_goal","alias","other_config","closed_run","wrong_runner","wrong_signer",
    "money_signer","authority_signer","signature","foreign_arm","foreign_unit","expired","marker","replay_after_claim",
    "signed_draw","signed_user","signed_context","signed_run_id","signed_run_identity","signed_scope","signed_plan",
    "signed_target","signed_slot","signed_release","started_sdk","foreign_source"])
def test_refusal_before_evaluator_or_store(kit,batch,monkeypatch,fault):
    setup, _, a = kit
    ids = list(setup.roster)
    with staged(kit,ids[0]) as (run,cfg,goal,runner):
        field = {"draw":"draw","user":"user","context":"context","run_id":"run_id","run_identity":"run_identity",
                 "scope":"purpose","plan":"plan","target":"target_identity","slot":"slot","release":"release"}
        changes = {field[fault[7:]]:"foreign"} if fault.startswith("signed_") else None
        signer = {"money_signer":batch[3],"authority_signer":batch[2]}.get(fault)
        receipt = issue(batch,a,run,cfg,goal,changes=changes,signer=signer)
        if fault in ("foreign_arm","foreign_unit"):
            with staged(kit,ids[1 if fault=="foreign_arm" else 5]) as (r,c,g,_):
                receipt = issue(batch,a,r,c,g)
        if fault=="swapped_goal": goal[next(iter(goal))].update(following_margin_s=1.4,comfort_jerk_mps3=2.3,progress_speed_mps=24.)
        if fault=="alias": goal={"another":next(iter(goal.values()))}
        if fault=="other_config":
            cfg=deepcopy(cfg)
            cfg["initial"]["gap_m"] += 1
        if fault=="closed_run": run.close()
        if fault=="wrong_runner": runner=CloudDevelopmentRunner
        if fault=="wrong_signer": receipt=replace(receipt,delegation_signature=batch[3].sign(ev.delegation(a,receipt.evaluator_key)))
        if fault=="signature": receipt=replace(receipt,signature=b"bad")
        if fault=="expired": monkeypatch.setattr(owner.time,"time",lambda:batch[1]["expires_at"])
        if fault=="marker":
            path=run.path/"run_identity.json"
            marker=json.loads(path.read_bytes()); marker["run_id"]="other"; path.write_bytes(owner.encode(marker))
        if fault=="foreign_source":
            path=run.path/"run_identity.json"
            marker=json.loads(path.read_bytes())
            marker["identity"]["source"]={}
            marker["identity_hash"]=run.identity_hash=ev.semantic_hash(marker["identity"])
            path.write_bytes(owner.encode(marker))
        if fault=="started_sdk": (run.path/"requests.sqlite").touch()
        if fault=="replay_after_claim": owner.new_file(run.path/ev.CLAIM,b"prior interrupted opening")
        def unexpected(*args):
            pytest.fail("invalid binding reached evaluator construction")
        monkeypatch.setattr(CloudDevelopmentRunner,"_open_evaluation",staticmethod(unexpected))
        with pytest.raises((PermissionError, ValueError, FileExistsError)):
            runner.open_disclosed_evaluation(run,cfg,goal,receipt)
        assert not (run.path/"evaluation").exists() and (run.path/"requests.sqlite").exists() == (fault=="started_sdk")
        assert (run.path/ev.CLAIM).exists() == (fault=="replay_after_claim")
