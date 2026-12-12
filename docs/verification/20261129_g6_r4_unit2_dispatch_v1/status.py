"""Read only sanitized counters from the owned supervisor and its SQLite ledgers."""
from contextlib import closing
from datetime import datetime, timezone
from decimal import Decimal
import json
from pathlib import Path
import sqlite3
import sys

ROOT=Path(__file__).resolve().parents[3]
FOLDER=ROOT/"docs/plans/20261129_g6_r4_unit2_dispatch_v1"


def counts(folder):
    def query(name, sql):
        p=folder/name
        if not p.exists():
            return []
        with closing(sqlite3.connect(p.resolve().as_uri()+"?mode=ro",uri=True,timeout=5)) as db:
            return list(db.execute(sql))
    frames=query("execution.sqlite","select count(*) from phases where phase='outcome'")
    attempts=query("requests.sqlite","select model,state,usage_status,reservation,usage from attempts")
    cloud = [r for r in attempts if r[0]=="gpt-5.2"]
    known = [json.loads(u) for _,_,state,_,u in cloud if state=="known"]
    # Conservative undiscounted estimate; exclude local embedding reservations.
    known_usd=sum(Decimal("1.75")*u["prompt_tokens"]+14*(u["total_tokens"]-u["prompt_tokens"]) for u in known)/1_000_000
    return dict(frames=frames[0][0] if frames else 0,chat=len(cloud),local=len(attempts)-len(cloud),
                cloud_parsed=sum(r[1]=="parsed" for r in cloud),
                unknown_usage_cloud_reservation=sum(r[3] for r in cloud if r[2]!="known"),
                known_cloud_tokens=sum(u["total_tokens"] for u in known),known_cloud_usd_est=round(float(known_usd),6))


def snapshot():
    state=json.loads((FOLDER/"batch-status.json").read_bytes())
    rows=[dict(slot=r["slot_id"],status=r["status"],**counts(FOLDER/"runs"/r["slot_id"])) for r in state["runs"]]
    return dict(at=datetime.now(timezone.utc).isoformat(timespec="seconds"),plan_sha256=state["plan_sha256"],
                pending=state["pending"],last_supervisor_elapsed_s=state["wall_elapsed_s"],rows=rows)


if __name__=="__main__":
    data=json.dumps(snapshot(),indent=2)
    if len(sys.argv)==2:
        with Path(sys.argv[1]).open("x") as out:
            out.write(data+"\n")
    else:
        print(data)
