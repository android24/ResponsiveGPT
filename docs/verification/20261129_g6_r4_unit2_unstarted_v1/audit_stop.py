from contextlib import closing
import json
import sqlite3
from status import FOLDER, HERE

review = json.loads((HERE/"review.json").read_bytes())
r = review["supplement"][0]
slot = FOLDER/"runs"/r["slot"]
with closing(sqlite3.connect((slot/"requests.sqlite").as_uri()+"?mode=ro", uri=True)) as db:
    row, = db.execute("select attempt_id, model, reservation, context, response is null from attempts where state='unknown'").fetchall()
aid, model, reserve, context, no_response = row
errors = [v for v in map(json.loads, (slot/"g6-transport-errors.jsonl").read_text().splitlines()) if v["attempt_id"] == aid]
phases = [v for role in ("fast", "slow") for v in map(json.loads, (slot/("g6-connection-"+role+".jsonl")).read_text().splitlines()) if v.get("attempt_id") == aid]
assert reserve == r["unknown_usage_cloud_reservation"] and model == "gpt-5.2" and no_response
assert len(errors) == 1 and "ConnectTimeout" in errors[0]["exception_classes"]
assert [(v["phase"],v["event"]) for v in phases] == [
    ("sdk_send","started"),("dns","started"),("dns","completed"),("tcp","started"),("tcp","failed")]
evidence = dict(ledger_context=context, reserved_tokens=reserve, errors=errors, trace=phases,
                reached_tls_or_http=False, provider_charge="unknown", retry_count=0)
with (HERE/"transport.json").open("x") as out:
    print(json.dumps(evidence,indent=2),file=out)
