"""Offline comparison of two development units; no hidden targets, models or ledger writes."""
import gzip
import json
import math
from collections import Counter
from pathlib import Path
from runpy import run_path
from statistics import mean, stdev

from responsivegpt.application.longitudinal_risk import controller

previous = run_path(str(Path(__file__).resolve().parents[1] / "20261212_g6_dev05_real_tail9_results_v1/check.py"))
read, sha, database, owner = (previous[k] for k in ("read", "sha", "database", "owner"))
parent = Path.cwd() / "runs/g6_dev05_fb4efeb1_01"
nine = parent.with_name(parent.name + "_untouched_nine_v1")
one = parent.with_name(parent.name + "_posthoc_first_fixed_v1")


def replay(trace):
    initial = trace[0]["execution"]["effective_snapshot"]["values"]
    versions = [r["execution"]["effective_snapshot"]["profile_version"] for r in trace]
    frozen = trace[600]["execution"]["effective_snapshot"]["values"]
    assert len(set(versions[600:])) == 1
    counts, delta = Counter(), []
    for row in trace[600:]:
        ex = row["execution"]
        assert ex["risk"]["validity"] == "valid"
        def command(values):
            return controller(ex["observation"], values, bias=ex["bias_mps2"])["final_accel_mps2"]
        now = command(ex["effective_snapshot"]["values"])
        assert abs(now - ex["outcome"]["executed_accel_mps2"]) < 1e-9
        diff = abs(now - command(initial))
        counts["changed"] += diff > 1e-9
        delta.append(diff)
    return dict(checked=len(delta), changed=counts["changed"], mean_absolute_change_mps2=mean(delta),
                initial=initial, frozen=frozen, versions=sorted(set(versions)),
                first_changed_frame=next((i for i,v in enumerate(versions) if v!=versions[0]),None))


def analyze():
    old = previous["audit"]()
    batch, grant, policy = (read(one / x) for x in ("batch-status.json", "authorization.json", "dev05-money-policy.json"))
    assert sha(one / "batch-status.json") == "14f7382b0815aad21ac238c34c17107e1f3876548ea242455032c4550a76b15e"
    assert batch["followup"]["source_terminal_sha256"] == sha(parent / "batch-status.json")
    assert batch["followup"]["completed_terminal_sha256"] == sha(nine / "batch-status.json")
    assert batch["followup"]["replaces_original"] is False and batch["followup"]["starts_at_frame"] == 0
    assert sha(one / "development-plan.json") == batch["plan_sha256"] == grant["plan_sha256"]
    assert sha(one / "authorization.json") == batch["authorization_sha256"]
    assert sha(one / "dev05-money-policy.json") == grant["policy_sha256"]
    assert read(one / "development-plan.json")["slots"] == read(parent / "development-plan.json")["slots"][:1]
    s, = batch["runs"]
    sid = s["slot_id"]
    root, private = one / "runs" / sid, one / "evaluator-private" / s["run_id"]
    opening = read(root / "live-evaluator.claim")
    assert opening["run_id"] == s["run_id"] != read(parent / "runs" / sid / "live-evaluator.claim")["run_id"]
    owner.check_signature(bytes.fromhex(grant["evaluator_public_key"]), previous["OPEN_DOMAIN"] + owner.encode(opening),
                          (root / "live-evaluator.sig").read_bytes())
    summary = previous["reconcile"](root, private, opening, bytes.fromhex(opening["channel_key"]))
    assert summary["export_digest"] == sha(private / "frozen.json") == s["export_sha256"]
    assert batch["status"] == s["status"] == "COMPLETED" and s["exit_code"] == 0 and s["technical_review"]["technical_pass"]
    assert all(s["technical_review"]["checks"].values()) and (s["source_frames"],s["frozen_checks"]) == (900,300)
    assert read(root / "study.json") == read(parent / "runs" / sid / "study.json")
    capsule = read(root / "freeze-capsule.json")
    assert capsule["writer_token_revoked"] and capsule["source_frame"] == 600
    assert sha(root / "preferences.sqlite") == capsule["preference_store_sha256"]
    cost, tokens = {}, 0
    with database(root / "requests.sqlite") as db:
        for aid, state, status, raw in db.execute("SELECT attempt_id,state,usage_status,usage FROM attempts WHERE model=?", (policy["model"],)):
            assert (state,status) == ("parsed","known")
            u = json.loads(raw)
            tokens += u["total_tokens"]
            cost[aid] = u["prompt_tokens"] * policy["input_rate"] + (u["total_tokens"]-u["prompt_tokens"]) * policy["output_rate"]
    with database(one / "dev05-money.sqlite") as db:
        assert cost == dict(db.execute("SELECT attempt,actual FROM charges WHERE slot=?", (sid,)))
    assert tokens == s["cost"]["cloud_known_tokens"] and len(cost) == s["chat_attempts"] and sum(cost.values()) == s["metered_nano_usd"]
    assert not (s["unsettled"] or s["reserved_nano_usd"])
    records, contexts, replays, resources = {}, {}, {}, {}
    for folder in (nine, one):
        for row in read(folder / "batch-status.json")["runs"]:
            unit, arm = row["slot_id"].split("__")
            root = folder / "runs" / row["slot_id"]
            claim, cfg, study = (read(root / name) for name in ("live-evaluator.claim","config.json","study.json"))
            context = ([claim[k] for k in ("user","unit","context","program","commitment")],
                       [cfg[k] for k in ("initial","initial_preferences","programs","feedback_program","run_limits")],
                       [study[k] for k in ("phases","evaluation_initial","feedback_query_indices","evaluation_feedback")])
            assert contexts.setdefault(unit,context) == context
            export = folder / "evaluator-private" / row["run_id"] / "frozen.json"
            assert sha(export) == row["export_sha256"]
            score = read(export)["body"]["score"]
            windows = score["windows"]
            loss = score["preference_loss"]
            assert score["status"] == "observed" and score["identification_interval"] == [loss,loss]
            assert [w["eligible_frames"] for w in windows] == [45,75]
            assert all(w["status"] == "observed" and not w["integrity_errors"] for w in windows)
            assert math.isclose(loss,mean(w["preference_loss"] for w in windows))
            with gzip.open(root / "trajectory.jsonl.gz","rt") as stream:
                trace = list(map(json.loads,stream))
            physical = previous["safety"](trace,claim["user"])
            if arm == "full":
                replays[unit] = replay(trace)
            if arm == "fixed_profile":
                assert all(t["execution"]["effective_snapshot"]["profile_version"] == 0 for t in trace)
            records.setdefault(unit,{})[arm] = dict(loss=loss, windows=[w["preference_loss"] for w in windows],
                dimensions=[w["raw_behavior"]["losses"] for w in windows], physical=physical,
                kind="posthoc" if folder == one else "registered_tail", run_id=row["run_id"])
            resources.setdefault(arm,Counter()).update(dict(**row["technical_review"]["sdk_sends"],
                local=row["cost"]["local_embedding_unmetered"],cloud_tokens=row["cost"]["cloud_known_tokens"],
                nano_usd=row["metered_nano_usd"]))
    pairs = {}
    for arm, baseline in old["contrasts"].items():
        ds = [r["full"]["loss"] - r[arm]["loss"] for _,r in sorted(records.items())]
        for observed, d in zip(baseline["points"],ds,strict=True):
            assert observed is None or observed == d
        pairs[arm] = dict(original=baseline, with_diagnostic=ds, mean_with_diagnostic=mean(ds), sd_with_diagnostic=stdev(ds))
    assert len(records) == 2 and sum(len(r) for r in records.values()) == 10
    physical_totals = Counter()
    for arms in records.values():
        for row in arms.values():
            physical_totals.update(row["physical"]["frames"])
    return dict(complete_records=records, paired=pairs, frozen_same_state_replay=replays, resources=resources,
                original_failed_safety=old["parent_partial"], ten_complete_totals=sum(resources.values(),Counter()),
                all_complete_safety=physical_totals)


if __name__ == "__main__":
    print(json.dumps(analyze(),indent=2,allow_nan=False))
