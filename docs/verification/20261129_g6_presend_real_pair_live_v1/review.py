"""Read the live pair's own counters or seal a terminal review, never dispatch."""
from contextlib import closing
from datetime import datetime
import json
from pathlib import Path
from runpy import run_path
import sqlite3
import sys
from zoneinfo import ZoneInfo

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "src")]
from responsivegpt.application import g6_cloud_contract as c, g6_presend_pair as pair
from responsivegpt.interface.g6_cloud_development import ledger_cost
from responsivegpt.infrastructure.execution_store import unpack_body, content_hash
from responsivegpt.evaluation.staged_preference import score_frozen_phase

P = ROOT / pair.DEST
DAY = P.parent
EXPECTED = "5d44805637777cf61ca64cc7053fcb4e5df843e78fd296ac03442bf6038fef90"
counts = run_path(str(HERE.parent / "20261129_g6_r4_unit2_dispatch_v1/status.py"))["counts"]


def read(path):
    return json.loads(path.read_bytes())


def snapshot():
    batch = read(DAY / "batch-status.json")
    return dict(at=datetime.now(ZoneInfo("Asia/Shanghai")).isoformat(timespec="seconds"),
                arms=[dict(arm=r["slot_id"].split("__")[-1], status=r["status"],
                           **counts(DAY / "runs" / r["slot_id"])) for r in batch["runs"]])


def events(path):
    return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def verify():
    plan, _ = c.validate_authorization(P, DAY / "authorization.json")
    batch = read(DAY / "batch-status.json")
    require(c.sha(P) == batch["plan_sha256"] == EXPECTED
            and c.sha(DAY / "authorization.json") == batch["authorization_sha256"], "plan or receipt")
    require(not batch["pending"] and all(r["status"] not in ("NOT_STARTED", "STARTED_WITHOUT_FINAL_STATUS")
                                        for r in batch["runs"]), "not terminal; do not seal")
    report = snapshot()
    complete = []
    for s, r, item in zip(plan["slots"], batch["runs"], report["arms"], strict=True):
        sid = s["slot_id"]
        root = DAY / "runs" / sid
        require(sid == r["slot_id"], "unmatched slot")
        if r["status"].startswith("NOT_STARTED"):
            require(not root.exists() and not (DAY / (sid+".started.consumed.json")).exists(), "slot was opened")
            continue
        cost = ledger_cost(root / "requests.sqlite", embedding_model=plan["binding"]["embedding_model"])
        require(cost == r["cost"] and cost["attempts"] == item["local"]+item["chat"], "ledger mismatch")
        item.update(cost=cost,supervisor_reason=r.get("reason"),failure_stage=r.get("failure_stage"))
        # Score only observed durable outcomes, against the original 300-frame denominator.
        # Never open or resume an execution runner to audit an interrupted slot.
        with closing(sqlite3.connect((root/"execution.sqlite").as_uri()+"?mode=ro", uri=True)) as db:
            trajectory=[]
            for frame,body,h in db.execute("select frame_id,body,body_hash from phases where phase='outcome' "
                                           "and frame_id>=600 order by frame_id"):
                row=unpack_body(body)
                require(content_hash(row)==h,"corrupt frozen outcome")
                trajectory.append(dict(source_frame=frame,**row))
        targets=read(DAY/plan["targets"])["targets_by_unit"][s["unit_id"]]
        user,=s["public_execution"]["users"]
        audit_score=score_frozen_phase(user,trajectory,targets=targets,initial_gap_m=s["evaluation_initial"]["gap_m"])
        item["observed_only_rescore"]={k:audit_score[k] for k in ("status","value","identification_interval","safety",
            "integrity_errors","window_count","observed_window_count")}
        result = root / "g6-development-result.json"
        if result.exists():
            record = read(result)
            summ, score = record["summary"], record["frozen_evaluation"]
            require(score==audit_score,"native frozen score does not reproduce")
            require(summ["source_frames"] == item["frames"] and record["arm"] == s["arm"] and
                    record["unit_id"] == s["unit_id"] and record["formal_result"] is False,
                    "runner identity or frame denominator")
            item.update(runner_status=summ["status"], frozen_checks=summ["frozen_state_checks"],
                        frozen_status=score["status"], frozen_value=score["value"],
                        frozen_interval=score["identification_interval"], safety=score["safety"])
            review = pair.slot_acceptance(root, summ, score, cost)
            saved = root / "g6-technical-acceptance.json"
            if saved.exists():
                require(read(saved) == review, "technical review does not reproduce")
            item["technical_review"] = review
        if r["status"] == "COMPLETED":
            require(result.exists() and saved.exists() and review["technical_pass"], "unsupported completion")
            complete.append(s["arm"])
        capsule = root / "freeze-capsule.json"
        if capsule.exists():
            frozen = read(capsule)
            with closing(sqlite3.connect((root/"preferences.sqlite").as_uri()+"?mode=ro", uri=True)) as db:
                versions = [(v,json.loads(b)) for v,b in db.execute(
                    "select version,body from versions where user_id=? order by version",(frozen["state"]["user_id"],))]
            require(versions and versions[0][0]==0 and versions[-1]==(frozen["state"]["version"],frozen["state"]["values"]),
                    "frozen preference state and durable version diverged")
            item["profile_at_freeze"] = dict(at=frozen["source_frame"],feedback=len(frozen["feedback_ids"]),
                initial=versions[0][1],frozen=versions[-1][1],version=versions[-1][0],
                writer_token_revoked=frozen["writer_token_revoked"])
        dials = events(root / "g6-presend-dials.jsonl")
        item["tcp"] = dict(fresh=sum(e["event"]=="resolve_started" for e in dials),
                           first_timeouts=sum(e["dial"]==1 and e["event"]=="tcp_timeout_before_stream" for e in dials),
                           second_connected=sum(e["dial"]==2 and e["event"]=="tcp_connected" for e in dials))
        role_logs = [e for role in ("fast","slow") for e in events(root / f"g6-connection-{role}.jsonl")]
        errors = events(root / "g6-transport-errors.jsonl")
        with closing(sqlite3.connect((root/"requests.sqlite").as_uri()+"?mode=ro", uri=True)) as db:
            item["recovered_attempts"] = []
            for e in dials:
                if (e["dial"],e["event"])!=(2,"tcp_connected"):
                    continue
                aid=e["attempt_id"]
                ctx,state,usage=db.execute("select context,state,usage_status from attempts where attempt_id=?",
                                           (aid,)).fetchone()
                item["recovered_attempts"].append(dict(attempt_id=aid,context=ctx,state=state,usage_status=usage,
                    connected_elapsed_ms=e["elapsed_ms"],dials=[x for x in dials if x["attempt_id"]==aid],
                    dispatch_count=db.execute("select count(*) from events where attempt_id=? and state='dispatch_started'",
                                              (aid,)).fetchone()[0],
                    sends=[(x["role"],x["phase"]) for x in role_logs if x.get("attempt_id")==aid
                           and x["phase"] in ("sdk_send","http11_exchange") and x["event"]=="started"]))
            item["cloud_without_known_usage"] = [dict(attempt_id=i,context=ctx,state=state,reservation=res,
                response_absent=bool(absent),dial_events=[(e["dial"],e["event"]) for e in dials if e["attempt_id"]==i],
                trace=[(e["role"],e["phase"],e["event"]) for e in role_logs if e.get("attempt_id")==i],
                exception_types=[e["exception_classes"] for e in errors if e["attempt_id"]==i])
                for i,ctx,state,res,absent in db.execute("select attempt_id,context,state,reservation,response is null "
                    "from attempts where model=? and usage_status!='known'",(plan["binding"]["chat_model"],))]
    report.update(plan_sha256=EXPECTED, authorization_sha256=batch["authorization_sha256"],
                  batch_sha256=c.sha(DAY/"batch-status.json"), wall_elapsed_s=batch["wall_elapsed_s"],
                  completed_arms=complete, technical_pair_pass=complete==list(pair.ARMS),
                  formal_N=None, historical_completed_pairs="0/4 (separate)", scientific_support="NOT_EVALUATED")
    return report


if __name__ == "__main__":
    if sys.argv[1:] == ["--terminal"]:
        data = verify()
        with (HERE/"terminal-review.json").open("x") as f:
            print(json.dumps(data,indent=2),file=f)
    elif not sys.argv[1:]:
        data = snapshot()
    else:
        raise SystemExit("use no arguments for status, --terminal for a create-only review")
    print(json.dumps(data,indent=2))
