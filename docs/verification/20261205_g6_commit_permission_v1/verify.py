"""Independently inspect sealed engineering databases; never construct a study."""
from collections import Counter
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import sys

from fixture import ARMS, BASE, RAW, read
from responsivegpt.application.g6_window_candidate import digest
from responsivegpt.domain.preference_state import content_hash
from responsivegpt.infrastructure.execution_store import unpack_body

HERE = Path(__file__).resolve().parent


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def rows(path, query):
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
        db.row_factory = sqlite3.Row
        return list(db.execute(query))


def decoded(row):
    body = unpack_body(row["body"])
    require(content_hash(body) == row["body_hash"], "raw body hash")
    return body


def strip_owner(obj, owner):
    if isinstance(obj, dict):
        for k in obj:
            if k == "run_id":
                require(obj[k] == owner, "foreign R4 run ID")
                obj[k] = "<own run>"
            else:
                strip_owner(obj[k], owner)
    elif isinstance(obj, list):
        for item in obj:
            strip_owner(item, owner)


def arm_report(arm):
    root = RAW / arm
    cfg = read(root / "config.json")
    user, = cfg["users"]
    profile = cfg["initial_preferences"][user]
    summary, freeze, cw1, binding, owner = (read(root / f) for f in (
        "summary.json", "freeze-capsule.json", "cw1.json", "persistent-permission.json", "run_identity.json"))
    run_id = owner["run_id"]
    require(binding["permission"] == arm and binding["run_id"] == freeze["run_id"] == summary["run_id"] == run_id
            and binding["base_sha256"] == digest(root / "sc1-cache-v2.json")
            and binding["source_sha256"] == owner["identity"]["source"]["src/responsivegpt/application/g6_persistent_write_contrast.py"]
            and summary["technical_complete"] and summary["frozen_state_checks"] == 300
            and freeze["writer_token_revoked"] and cw1["frozen_denials"] == 2 and summary["frozen_store_unchanged"]
            and cfg == read(BASE / "config.json") and read(root / "study.json") == read(BASE / "study.json")
            and read(root / "evaluation/targets.json") == read(BASE / "evaluation/targets.json"), "binding/freeze/config")
    store = root / "preferences.sqlite"
    require(digest(store) == freeze["preference_store_sha256"], "changed frozen bytes")
    receipts = [json.loads(r["body"]) for r in rows(store, """SELECT body FROM audits WHERE
                action IN ('persistent_would_write','proposal_committed')""")]
    receipt, = receipts
    proposal, result = receipt["proposal"], receipt["result"]
    answer = cw1["answer"]
    require(proposal["feedback_ids"] == proposal["evidence_ids"] == [answer["id"]]
            and result["status"] == ("committed" if arm == "allow" else "would_write")
            and result["persistent_changed"] == (arm == "allow"), "commit semantics")
    p2, = [r for r in rows(store, "SELECT * FROM feedback") if r["feedback_id"].startswith("P2:")]
    require(p2["status"] == result["status"] and p2["body_hash"] == answer["digest"]
            and p2["consumed_version"] == result["profile_version"], "P2 consumption")
    saved, = [r for r in rows(store, "SELECT * FROM proposals") if r["proposal_id"] == proposal["proposal_id"]]
    require(saved["body_hash"] == content_hash(proposal) and json.loads(saved["result"]) == result, "replay receipt")
    versions = {r["version"]: json.loads(r["body"]) for r in rows(store, "SELECT * FROM versions")}
    expected = {0: profile}
    if arm == "allow":
        expected[1] = {**profile, "progress_speed_mps": profile["progress_speed_mps"] + proposal["delta"]}
    require(versions == expected and freeze["state"]["values"] == versions[max(versions)], "persistent writes")
    signals = [decoded(r) for r in rows(store, "SELECT * FROM feedback ORDER BY feedback_id")]
    require(len(signals) == 8 and all(s["arrived_at_time_s"] < 120 for s in signals), "adaptation feedback slots")
    calls = Counter(json.loads(line)["request"]["model"] for line in (root / "provider_calls.jsonl").read_text().splitlines())
    require(set(calls) == {"contract-local-v1", "contract-embedding-v1"} and
            sum(calls.values()) == summary["cost"]["attempts"] and not summary["cost"]["unresolved_requests"], "nonlocal calls")
    journal = root / "execution.sqlite"
    def phases(phase):
        return {r["frame_id"]: decoded(r) for r in rows(journal, "SELECT * FROM phases WHERE phase='" + phase + "'")}
    checks, outcomes, fast = (phases(k) for k in ("checked", "outcome", "before_reactive"))
    require(set(checks) == set(outcomes) == set(range(900)) and set(fast) == set(range(0, 900, 5)), "phase coverage")
    cut = (min(f for f, b in checks.items() if b["effective_snapshot"]["profile_version"] > 0) if arm == "allow"
           else round(receipt["source_time_s"] * 5))
    require(0 < cut < 600, "unexercised boundary")
    prefix = []
    active = []
    for f in range(900):
        checked, out = checks[f], outcomes[f]["execution"]
        s = checked["effective_snapshot"]
        effective_version = int(arm == "allow" and f >= cut)
        require(s["profile_version"] == effective_version and s["values"] == versions[effective_version] and
                out["sc1"]["base_snapshot"] == s and out["effective_snapshot"]["profile_hash"] == s["profile_hash"]
                and out["effective_snapshot"]["values"] == {**s["values"], "progress_speed_mps":
                    s["values"]["progress_speed_mps"] + out["sc1"]["offset"]}, "shadow/compensation leaked")
        if out["sc1"]["offset"] != 0:
            active.append(f)
        if f in fast:
            require(fast[f]["payload"]["snapshot"] == s, "upstream read a different profile")
        if f < cut:
            strip_owner(checked, run_id)
            strip_owner(out, run_id)
            for key in ("before", "after"):
                del out["contract_outcome"][key]["clock"]["wall_arrival_s"]
            if f in fast:
                del fast[f]["payload"]["clock"]["wall_arrival_s"]
            prefix.append([f, checked, out, fast.get(f)])
    require(active == list(range(16, 31)), "short-term B compensation lost or retained")
    q = read(root / "candidate-windows.json")
    slow = {}
    for row in rows(root / "slow.sqlite", "SELECT * FROM tasks"):
        task = decoded(row)
        snap = task["snapshot"]
        require(snap["values"] == versions[snap["profile_version"]], "slow task read shadow values")
        if snap["source_time_s"] * 5 >= cut:
            continue
        for item in task["payload"].get("evidence", []):
            qual = item.get("window_qualification") if isinstance(item, dict) else None
            if qual:
                fid = item["feedback"]["feedback_id"]
                source = json.loads(json.dumps(q["inputs"][fid]))
                require(qual["input_hash"] == content_hash(source), "slow receipt not bound to source")
                strip_owner(source, run_id)
                qual["input_hash"] = content_hash(source)
        slow[task["task_id"]] = task
    request = dict(cw1["request"])
    require(request.pop("run_id") == run_id, "foreign CW1 request")
    pair_fields = dict(cut=cut, fast_ticks=sum(f < cut for f in fast), slow_tasks=len(slow),
                       prefix_hash=content_hash(prefix), slow_prefix_hash=content_hash(slow),
                       delivered_prefix_hash=content_hash([s for s in signals if s["arrived_at_time_s"] * 5 < cut]),
                       cw1=content_hash([request, answer]), proposal_hash=content_hash(proposal),
                       cache=read(root / "sc1-cache-v2.json")["semantic_key"], active=active)
    return dict(run_id=run_id, pair_fields=pair_fields, p2=answer["id"], status=result["status"],
                frozen_checks=300, frozen_profile=freeze["state"], local_calls=calls,
                frozen_windows=[w for w in summary["declared_preference_windows"] if w["episode_id"] == "episode:2"])


def review():
    require(read(RAW / "batch.json")["arms"] == dict.fromkeys(ARMS, "COMPLETED"), "incomplete pair")
    arms = {k:arm_report(k) for k in ARMS}
    a, b = arms.values()
    require(a["run_id"] != b["run_id"] and a["pair_fields"] == b["pair_fields"], "unmatched pre-commit histories")
    return dict(scope="nonregistered fixture, not scientific evidence", arms=arms,
                raw_sha256={str(p.relative_to(RAW)):digest(p) for p in sorted(RAW.rglob("*")) if p.is_file()})


if __name__ == "__main__":
    result = review()
    path = HERE / "engineering-review.json"
    if sys.argv[1:] == ["record"]:
        with path.open("x") as f:
            json.dump(result, f, sort_keys=True, indent=2, allow_nan=False)
            f.write("\n")
    elif sys.argv[1:] == ["check"]:
        require(read(path) == result, "evidence changed")
    else:
        raise SystemExit("use record or check")
    print("Verified paired pre-commit frames:", result["arms"]["allow"]["pair_fields"]["cut"],
          "raw files:", len(result["raw_sha256"]))
