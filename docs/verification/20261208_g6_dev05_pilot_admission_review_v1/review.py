"""Read-only, as-of engineering decision for the two already registered DEV-05 units."""
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import sys
from unittest.mock import patch

from responsivegpt.interface import g6_cloud_development as native
from scripts.audit_g6_dev05_evaluator_handoff import guard
from scripts.g6_dev05_research_entry import match, supervisor

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
AS_OF = "2026-12-08T00:03:13+08:00"


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def pinned(ref):
    raw = (ROOT/ref["path"]).read_bytes()
    require(hashlib.sha256(raw).hexdigest()==ref["sha256"], "changed receipt: "+ref["path"])
    return raw


def book_markers():
    # Inspect only names under this checkout's runs/. Never open books, keys, or target files.
    def failed(exc):
        raise exc
    hits = []
    for parent,dirs,files in os.walk(ROOT/"runs",followlinks=False,onerror=failed):
        dirs[:] = [n for n in dirs if not n.startswith(".") and n not in ("owner","private_cache","evaluator-private")]
        hits.extend(str((Path(parent)/n).relative_to(ROOT)) for n in files
                    if n in ("dev05-money-policy.json","dev05-money.sqlite"))
    return sorted(hits)


def review():
    old = {"path":str((HERE/"before/DEV-05.json.txt").relative_to(ROOT)),
           "sha256":"04dc1e5000fc5806f6e6203715306c03e310069e4a4282dab6347781d73bb31a"}
    e = json.loads(pinned(old))
    design,display,pref,w = [json.loads(pinned(e[k])) for k in
        ("pilot_design","account_display_v1","funding_preference_v1","start_window_v1")]
    draw = json.loads(pinned(e["offline_preparation"]["receipt"]))
    manifest = e["five_isolated_v1"]
    hashes = {p:h for h,p in (line.split("  ",1) for line in pinned(manifest).decode().splitlines())}
    p = str(Path(manifest["path"]).with_name("matrix.json"))
    matrix = json.loads(pinned(dict(path=p,sha256=hashes[p])))
    roster = match.ev.public_catalog()
    arms = design["order_within_each_unit"]
    require(draw["indices"]==[1,2] and draw["redraws"]==0 and len(roster)==10 and
            [row["arm"] for row in roster.values()]==arms*2,"public draw drift")
    require([row["arm"] for row in matrix["rows"]]==arms and matrix["source_frames"]==4500 and
            matrix["new_qualified_pairs"]==matrix["research_slots"]==matrix["external_requests"]==0,
            "offline provenance changed")
    denied = []
    with patch.object(native,"slot_config",side_effect=AssertionError("unexpected config access")) as lookup:
        for sid in roster:
            try:
                native.execute_slot(None,None,sid)
            except PermissionError as exc:
                require(str(exc)=="DEV-05 native selection is offline only; no dispatch","different first refusal")
                denied.append(sid)
            else:
                raise AssertionError("ordinary research slot not refused")
        lookup.assert_not_called()
    require(tuple(roster)[:5]==supervisor.isolated_slots(supervisor.FIVE_ISOLATED),"changed substitute scope")
    window = w["machine_window"]
    need = design["limits_not_permission"]["entire_pilot"]["wall_s"]
    start,end,now = map(datetime.fromisoformat,(window["start"],window["end"],AS_OF))
    require(need==(end-start).total_seconds()==18000 and not window["rolling"] and now>end,"reassess window")
    markers = book_markers()
    require(not markers,"new local money records require manual authenticity and coverage review")
    require(pref["selected_option"]=="A" and pref["live_caps_usd"] is None and
            w["active_batch_authorization"] is None and e["dispatchable"] is False and
            e["units_executed"]==0 and e["formal_N"] is None,"registered authority changed")
    return dict(as_of=AS_OF,decision="NO_GO_NO_DISPATCH",criterion="DEV-05",criterion_status="HOLD",
        production_path=dict(status="BLOCKED",ordinary_denied_before_slot_config=denied,
            supervised_scope=matrix["workload"],qualified_public_substitute_arms=5,
            note="Current supervised entry requires an offline claim, fixture power guard, local clients and a public substitute."),
        batch_authority=dict(status="NOT_EVIDENCED_IN_REVIEWED_RECORDS",
            reviewed="Pinned active DEV-05 receipts and money artifact names in local runs/ (excluding private folders); not a live account or external signer check.",
            local_money_markers=markers,preferred_caps_usd=pref["preferred_caps_usd"],production_release_verified=False,
            funded_cap_verified=False,live_balance_usd=None,display_rates_are_not_covered_funds=display["display_verified"]),
        machine_window=dict(status="EXPIRED_NO_REPLACEMENT_REGISTERED",start=window["start"],end=window["end"],
                            required_seconds=need,registered_remaining_seconds=0),
        offline_qualification_closed=True,new_draws=0,new_frame_runs=0,external_requests=0,research_slots_started=0,
        new_qualified_pairs=0,formal_N=None,scientific_support="NOT_EVALUATED")


if __name__=="__main__":
    sys.addaudithook(guard)
    print(json.dumps(review(),sort_keys=True,indent=2))
