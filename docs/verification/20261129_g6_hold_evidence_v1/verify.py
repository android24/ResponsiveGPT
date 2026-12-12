"""Read back the independent source tables without using the replay implementation."""
import argparse
from collections import Counter
from contextlib import closing
import hashlib
import json
from pathlib import Path
import sqlite3


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--archive", type=Path, required=True)
    p.add_argument("--output", type=Path, required=True)
    a = p.parse_args()
    record = json.loads((a.output/"as-of.json").read_bytes())
    rows = Counter()
    for rel,h in record["archive_inputs"].items():
        assert hashlib.sha256((a.archive/rel).read_bytes()).hexdigest()==h
    for u in record["units"].values():
        def db(name):
            rel, = (p for p in record["archive_inputs"] if p.endswith("/"+u["slot"]+"/"+name))
            return closing(sqlite3.connect((a.archive/rel).as_uri()+"?mode=ro&immutable=1",uri=True))
        with db("preferences.sqlite") as c:
            feedback = {fid:(json.loads(body),status) for fid,body,status in c.execute(
                "select feedback_id,body,status from feedback where user_id=?",(u["user"],))}
            for event in u["timeline"]:
                body,status=feedback[event["id"]]
                assert (event["arrival_s"],event["dimension"],event["direction"],event["status"])==(
                    body["arrived_at_time_s"],body["dimension"],body["direction"],status)
                rows[status]+=1
            assert len(feedback)==len(u["timeline"])
        with db("requests.sqlite") as c:
            for hold in u["holds"]:
                raw, = c.execute("select request from attempts where attempt_id=?",(hold["attempt"],)).fetchone()
                payload, = (json.loads(m["content"]) for m in json.loads(raw)["messages"] if m["role"]=="user")
                assert payload["input_sha256"]==hold["input_hash"]
                evidence = [v["feedback"]["feedback_id"] for v in payload["task"]["evidence"]]
                visible = {k for k,(v,s) in feedback.items() if v["arrived_at_time_s"]<=hold["time_s"]}
                model_ids = {k for k in visible if feedback[k][0]["dimension"]==hold["dimension"] and feedback[k][1]=="pending"}
                assert evidence==hold["model_evidence_ids"] and set(evidence)==model_ids
                assert visible==set(hold["visible_ids"])
                rows["reviewed"]+=1
    assert rows==dict(held=17,pending=5,no_change=2,reviewed=5)
    print(json.dumps(dict(rows),sort_keys=True))


if __name__=="__main__":
    main()
