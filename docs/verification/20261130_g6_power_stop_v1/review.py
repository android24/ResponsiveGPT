"""Reconcile the sealed terminal state with local, sanitized OS evidence. No OS-log access required."""
from datetime import datetime,timedelta
from hashlib import sha256
import json
from pathlib import Path
import sys
from zoneinfo import ZoneInfo

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[2]
sys.path.insert(0,str(ROOT))
from scripts.g6_power_trace import history

LIVE=HERE.parent/"20261129_g6_presend_real_pair_live_v1"
RUN=ROOT/"docs/plans/20261129_g6_presend_real_pair_v1"
LIVE_SHA="157158d01b9799d7f3a2c28ebec0e4e2a5a491ae38f9bc93bdb6c4a24b6c1102"


def digest(path):
    with path.open("rb") as f:
        h=sha256()
        for block in iter(lambda:f.read(1024*1024),b""):
            h.update(block)
        return h.hexdigest()


def read(path):
    return json.loads(path.read_bytes())


def check(ok, msg):
    if not ok: raise ValueError(msg)


def review():
    manifest=LIVE/"manifest.json"
    check(digest(manifest)==LIVE_SHA,"historical terminal manifest")
    seal=read(manifest)
    for group,base in (("files",LIVE),("raw",ROOT)):
        for key,h in seal[group].items(): check(digest(base/key)==h,"changed historical artifact: "+key)
    plan=read(RUN/"development-plan.json")
    for key,h in plan["source_sha256"].items(): check(digest(ROOT/key)==h,"changed execution source: "+key)
    start=read(RUN/"batch-started.json")
    state=read(RUN/"batch-status.json")
    terminal=read(LIVE/"terminal-review.json")
    a=datetime.fromtimestamp(start["started_epoch_s"],ZoneInfo("Asia/Shanghai"))
    b=a+timedelta(seconds=plan["budgets"]["max_wall_time_s"])
    stop=a+timedelta(seconds=state["wall_elapsed_s"])
    pm=read(HERE/"pmset.json")
    check([datetime.fromisoformat(pm[k]) for k in ("start","end")]==[a,b],"OS export time bounds")
    # The stored input contains only power vocabulary, not the settings table or raw system messages.
    terms=read(HERE/"powerd-terms.json")
    msgs=(json.dumps(dict(timestamp=e["at"],category="pmSettings",processImagePath="/powerd",
                          eventMessage=" ".join(e["tokens"]))) for e in terms)
    changes=history(msgs,"powerd",a,b)
    def near(rows):
        return [e for e in rows if abs((stop-datetime.fromisoformat(e["at"])).total_seconds())<=2]
    notifications=near(changes["records"])
    samples=near(pm["records"])
    fixed=state["runs"][1]
    reason=fixed.get("reason")
    corroborated=(reason=="G6 requires AC Power and battery reserve at least 20%"
        and len(notifications)==1 and notifications[0]["source"]=="BATT"
        and bool(samples) and all(e["source"]=="BATT" and e["battery_percent"]>=20 for e in samples))
    observed=[json.loads(s) for s in (HERE/"current-samples.jsonl").read_text().splitlines()]
    check(observed and observed[-1].get("result") in ("SAMPLED_AC_ONLY","UNSAFE","UNVERIFIABLE","OBSERVATION_GAP"),
          "incomplete live observer log")
    actual=observed[:-1]
    times=[datetime.fromisoformat(e["at"]) for e in actual]
    return dict(status="BATTERY_SOURCE_CORROBORATED" if corroborated else "INSUFFICIENT_OR_CONFLICTING_EVIDENCE",
        scope="read-only power incident audit, not G6 admission",prior_seal=LIVE_SHA,
        verified_files=len(seal["files"]),verified_raw=len(seal["raw"]),verified_execution_sources=len(plan["source_sha256"]),
        start=a.isoformat(),initial_power=start["power_guard"]["initial_power"],
        projected_batch_terminal=stop.isoformat(),window_end=b.isoformat(),supervisor_reason=reason,
        pmset_observations=pm["records"],powerd_changes=changes["records"],unmatched_powerd=changes["unmatched_messages"],
        notification_to_projected_terminal_s=(round((stop-datetime.fromisoformat(notifications[0]["at"])).total_seconds(),6)
                                              if corroborated else None),
        command_cause_resolved=corroborated,physical_cause="UNKNOWN",duration_on_battery="NOT_ESTABLISHED",
        current_sample=dict(result=observed[-1]["result"],samples=len(actual),start=times[0].isoformat(),
            end=times[-1].isoformat(),max_observation_gap_s=max(((y-x).total_seconds() for x,y in zip(times,times[1:])),default=None)),
        previous_frames=[r["frames"] for r in terminal["arms"]],
        fixed_unresolved_cloud_tokens=terminal["arms"][1]["unknown_usage_cloud_reservation"],
        original_technical_pair_pass=terminal["technical_pair_pass"],cloud_requests_this_audit=0,
        continuous_ac_guaranteed=False,authorize_or_resume=False,scientific_support="NOT_EVALUATED")


if __name__=="__main__":
    print(json.dumps(review(),indent=2))
