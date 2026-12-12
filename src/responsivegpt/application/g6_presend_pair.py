"""Individually pinned real pre-send technical pairs, never continuations."""
from copy import deepcopy
from collections import Counter
from contextlib import closing
from pathlib import Path
import csv
import json
import sqlite3

from . import g6_presend_plan as fixture, g6_r4_second_unit as second
from ..infrastructure.atomic_io import atomic_json

SCOPE = "G6_PRESEND_REAL_TECHNICAL_PAIR_V1_NOT_G7"
UNIT = "dev-cloud-r4-presend-pair-0001"
ARMS = ("full", "fixed_profile")
DEST = Path("docs/plans/20261129_g6_presend_real_pair_v1/development-plan.json")
DESIGN = Path("docs/plans/20261129_g6_presend_pair_design_v1/protocol.json")
DESIGN_SHA = "00847e665f4800a81bd7d21efd64581c2cc4af2739cb6e4b77e9ba3b85a3a3a5"
INTEGRATION = Path("docs/verification/20261129_g6_presend_integration_v1/manifest.json")
INTEGRATION_SHA = "6bf2cab6e33c0017e28f55eb19ad185ce2715e5aedea5f9b38874ba4c9d42571"
OFFLINE = Path("docs/plans/20261129_g6_presend_integration_v1/development-plan.json")
BASE_SHA = "9019bac317ab566abb7c5f84cd7ad4e534a18a24eec9315e6168d0db4bd8b79d"
FRESH_UNIT = "dev-cloud-r4-presend-pair-0002"
FRESH_DEST = Path("docs/plans/20261201_g6_presend_real_pair_0002/development-plan.json")
FRESH_DESIGN = Path("docs/plans/20261201_g6_fresh_pair_design_v1/protocol.json")
FRESH_DESIGN_SHA = "9c5975e207280eb557b26bc581af5f73cb9bbfe4da99432b4f81b5fa01736ac7"
PRIOR_LIVE = Path("docs/verification/20261129_g6_presend_real_pair_live_v1/manifest.json")
HOST_WINDOW = Path("docs/verification/20261130_g6_awake_window_v1/manifest.json")
RESERVED_UNITS = (UNIT, FRESH_UNIT)
RESERVED_PATHS = (DEST, FRESH_DEST)
CAPS = dict(max_attempts=1200,max_tokens=4000000,max_wall_time_s=3600,max_parallel_slots=1,max_execution_processes=2)


def identity(root):
    qualified = fixture.identity(root)
    del qualified["cloud_inference_allowed"]
    return dict(qualified, integration_sha256=INTEGRATION_SHA, requires_exact_new_approval=True)


def fresh_provenance(root, design):
    live = second.verified(root/PRIOR_LIVE,design["source_terminal_manifest_sha256"])
    review = second.verified((root/PRIOR_LIVE).with_name("terminal-review.json"),live["files"]["terminal-review.json"])
    host = second.verified(root/HOST_WINDOW,design["protected_host_window_manifest_sha256"])
    readiness = second.verified((root/HOST_WINDOW).with_name("review.json"),host["files"]["review.json"])
    if (review["plan_sha256"] != design["source_pair_sha256"] or review["technical_pair_pass"] is not False
            or [r["frames"] for r in review["arms"]] != [900,841]
            or review["arms"][1]["unknown_usage_cloud_reservation"]!=11875
            or readiness["protected_window_pass"] is not True or readiness["guard_process_exited"] is not True):
        raise PermissionError("Prior pair terminal or protected host check changed")


def inputs(root, *, fresh=False):
    from scripts.prepare_g6_holdout import generate_units
    if fresh:
        design = second.verified(root/FRESH_DESIGN, FRESH_DESIGN_SHA)
        fresh_provenance(root,design)
        parent, digest, unit_id = DEST, design["source_pair_sha256"], FRESH_UNIT
    else:
        design = second.verified(root/DESIGN, DESIGN_SHA)
        parent, digest, unit_id = second.DISPATCH_DEST, BASE_SHA, UNIT
    source = second.verified(root/parent, digest)
    folder = (root/parent).parent
    old = second.verified(folder/source["split"], source["split_sha256"])
    index = second.verified(folder/source["exposure_index"], source["exposure_index_sha256"])
    additional=list(old["units"])
    if not fresh:  # Pair 0001's sealed exposure index already includes the fixture.
        additional.append(fixture.fixture_inputs(root)[0])
    for field, key in (("target_fingerprints","target_fingerprint"),("context_fingerprints","context_fingerprints")):
        seen=set(index[field])
        for u in additional:
            value=u[key]
            seen.update(value if isinstance(value,list) else [value])
        index[field]=sorted(seen)
    units,rejected=generate_units(capacity=1,seed=design["seed"],bounds=old["prior"],
            excluded_targets=set(index["target_fingerprints"]+index["holdout_target_fingerprints"]),
            excluded_contexts=set(index["context_fingerprints"]+index["holdout_context_fingerprints"]))
    if rejected:
        raise PermissionError("First registered draw overlaps prior exposure; no replacement")
    u,=units
    user="controlled-"+unit_id
    split=dict(old,seed=design["seed"],units=[dict(unit_id=unit_id,user_id=user,**{k:u[k] for k in
        ("adaptation_initial","evaluation_initial","target_fingerprint","context_fingerprints")})])
    targets=dict(targets_by_unit={unit_id:{user:u["simulated_target"]}})
    templates={s["arm"]:s for s in source["slots"]}
    slots=[]
    for arm in ARMS:
        s=deepcopy(templates[arm])
        s.update(unit_id=unit_id,slot_id=unit_id+"__"+arm,evaluation_initial=u["evaluation_initial"])
        s["public_execution"].update(initial=u["adaptation_initial"],users=[user])
        slots.append(s)
    return source,slots,split,index,targets


def admission(root, *, fresh=False):
    rates=second.verified(root/second.RATES,second.RATES_SHA)["rates"]["undiscounted"]
    return dict(protocol_sha256=FRESH_DESIGN_SHA if fresh else DESIGN_SHA,rate_card_sha256=second.RATES_SHA,
                max_dispatch_usd="40.00",max_dispatch_usd_per_arm="20.00",
                conditional_upper_usd=second.price_bound(CAPS,2048,rates),
                settlement_hard_limit=False,formal_N=None)


def validate(root,path,plan,split,index,targets):
    from .g6_cloud_contract import sha
    fresh=path==root/FRESH_DEST
    source,slots,fixed_split,fixed_index,fixed_targets=inputs(root,fresh=fresh)
    if (path not in (root/DEST,root/FRESH_DEST) or plan["slots"]!=slots or plan["budgets"]!=CAPS
            or (split,index,targets)!=(fixed_split,fixed_index,fixed_targets)
            or any(plan[k]!=source[k] for k in ("binding","candidate","holdout_manifest","stop_policy"))
            or plan["admission"]!=admission(root,fresh=fresh) or plan["presend"]!=identity(root)
            or sha(root/INTEGRATION)!=INTEGRATION_SHA):
        raise PermissionError("Real pre-send technical pair schedule, inputs or budget changed")


def prepare(root, *, fresh=False):
    from . import g6_cloud_contract as c
    from . import g6_r4_unstarted as supplement
    path=root/(FRESH_DEST if fresh else DEST)
    # The historical second-unit index already covers the archive. Fail closed
    # on unreviewed local plans instead of silently drawing past a collision.
    known={second.DEST,second.DISPATCH_DEST,supplement.DEST,OFFLINE}
    if fresh:
        known.add(DEST)
    if {p.relative_to(root) for p in (root/"docs").rglob("development-plan.json")}!=known:
        raise PermissionError("New or missing development exposure; review before drawing")
    seal=second.verified(root/INTEGRATION,INTEGRATION_SHA)
    old_sources=second.verified(root/OFFLINE,seal["plan_sha256"])["source_sha256"]
    sources=c.source_hashes()
    entry_changes={"src/responsivegpt/application/g6_presend_pair.py",
                   "src/responsivegpt/application/g6_cloud_contract.py",
                   "src/responsivegpt/application/g6_cloud_runtime.py",
                   "src/responsivegpt/interface/g6_cloud_development.py"}
    if fresh:
        design=second.verified(root/FRESH_DESIGN,FRESH_DESIGN_SHA)
        old_sources=second.verified(root/DEST,design["source_pair_sha256"])["source_sha256"]
        entry_changes.remove("src/responsivegpt/application/g6_cloud_runtime.py")
    if any(old_sources.get(k)!=sources.get(k) for k in (old_sources.keys()|sources.keys())-entry_changes):
        raise PermissionError("Unreviewed method or metric drift since the offline integration")
    terminal=second.verified(root/OFFLINE.with_name("offline-status.json"),seal["raw"][str(OFFLINE.with_name("offline-status.json"))])
    if terminal["status"]!="OFFLINE_QUALIFIED" or len(terminal["results"])!=5:
        raise PermissionError("Five-arm qualification is not complete")
    source,slots,split,index,targets=inputs(root,fresh=fresh)
    plan=dict(schema_version=c.VERSION,scope=SCOPE,status="PREPARED_NO_INFERENCE",real_model_calls_authorized=False,
              execution_path=str(path),source_sha256=sources,presend=identity(root),admission=admission(root,fresh=fresh),
              slots=slots,budgets=CAPS,**{k:source[k] for k in ("binding","candidate","holdout_manifest","stop_policy")})
    validate(root,path,plan,split,index,targets)
    path.parent.mkdir(exist_ok=False)
    for key,name,data in (("split","development-split.json",split),("exposure_index","exposure-index.json",index),
                          ("targets","evaluation-inputs.json",targets)):
        dest=path.with_name(name)
        atomic_json(dest,data)
        dest.chmod(0o400 if key=="targets" else 0o444)
        plan[key],plan[key+"_sha256"]=name,c.sha(dest)
    atomic_json(path,plan)
    path.chmod(0o444)
    c.validate_plan(path)
    with path.with_name("run-manifest.csv").open("x",newline="") as out:
        writer=csv.writer(out)
        writer.writerow(("order","slot_id","arm","adaptation_frames","frozen_frames","max_attempts","max_tokens","max_wall_s","dispatch_cap_usd","status","raw_result"))
        for n,s in enumerate(slots,1):
            writer.writerow((n,s["slot_id"],s["arm"],600,300,600,2000000,1800,20,"PENDING_NEW_APPROVAL","runs/"+s["slot_id"]))
    report=dict(status="PREPARED_PENDING_NEW_APPROVAL",plan_sha256=c.sha(path),slots=2,budgets=CAPS,admission=plan["admission"],model_calls=0)
    atomic_json(path.with_name("authorization-request.json"),report)
    return report


def slot_acceptance(root, summary, score, cost):
    """Gate a completed slot on observable sends, not an inferred provider charge."""
    checks=dict(complete=summary.get("technical_complete") is True and summary.get("source_frames")==900,
        frozen=summary.get("frozen_state_checks")==300 and summary.get("frozen_store_unchanged") is True
               and score.get("safety",{}).get("observed_frames")==300 and score.get("integrity_errors")==[],
        ledger=cost["unresolved_requests"]==0 and cost["unknown_usage_requests"]==0
               and cost["attempts"]<=600 and cost["known_tokens"]+cost["reserved_tokens"]<=2000000)
    roles={}
    with closing(sqlite3.connect((root/"requests.sqlite").resolve().as_uri()+"?mode=ro",uri=True)) as db:
        rows=db.execute("SELECT attempt_id,context,state,usage_status FROM attempts WHERE model='gpt-5.2'").fetchall()
        sent=Counter(r[0] for r in db.execute("SELECT attempt_id FROM events WHERE state='dispatch_started'"))
        checks["cloud_accounting"]=bool(rows) and all(
            state=="parsed" and usage=="known" and sent[i]==1 and ctx in ("reactive","planning","preference")
            for i,ctx,state,usage in rows)
        checks["planning_observed"]=any(ctx=="planning" for _,ctx,_,_ in rows)
        try:
            second.check_reserved_spend(db)
            checks["spend_cap"]=True
        except PermissionError:
            checks["spend_cap"]=False
    for role in ("fast","slow"):
        ids=Counter(i for i,ctx,_,_ in rows if (ctx=="reactive")==(role=="fast"))
        path=root/f"g6-connection-{role}.jsonl"
        log=[json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []
        starts=Counter(e["attempt_id"] for e in log if e["phase"]=="sdk_send" and e["event"]=="started")
        http=Counter(e["attempt_id"] for e in log if e["phase"]=="http11_exchange" and e["event"]=="started")
        checks[role]=bool(ids) and starts==http==ids and all(e["role"]==role for e in log)
        roles[role]=sum(starts.values())
    path=root/"g6-presend-dials.jsonl"
    dials=[json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []
    by_id={}
    for event in dials:
        by_id.setdefault(event["attempt_id"],[]).append((event["dial"],event["event"]))
    no_retry=[(0,"resolve_started"),(0,"resolve_completed"),(1,"dial_started"),(1,"tcp_connected")]
    recovered=no_retry[:-1]+[(1,"tcp_timeout_before_stream"),(2,"dial_started"),(2,"tcp_connected")]
    checks["pre_send"]=all(seq in (no_retry,recovered) for seq in by_id.values()) and (
        set(by_id)<=set(i for i,_,_,_ in rows) and all(
            any(i in by_id for i,ctx,_,_ in rows if (ctx=="reactive")==fast) for fast in (True,False)))
    return dict(technical_pass=all(checks.values()),checks=checks,sdk_sends=roles,
                recovered_connections=sum(seq==recovered for seq in by_id.values()),scientific_support="NOT_EVALUATED")
