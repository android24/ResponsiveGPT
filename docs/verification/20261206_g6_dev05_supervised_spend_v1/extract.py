"""Print only accounting columns from the two disposable test databases; no payloads or grants."""
from pathlib import Path
import json
import sqlite3
import sys
from contextlib import closing
from scripts import g6_dev05_disconnected_ports as ports

def extract(folder):
    root = folder/"runs"/ports.SID
    def query(db, sql):
        return [dict(r) for r in db.execute(sql)]
    def opened(path):
        return closing(sqlite3.connect(path.as_uri()+"?mode=ro",uri=True))
    with opened(root/"requests.sqlite") as log, opened(folder/ports.owner.money.BOOK) as book:
        book.row_factory = log.row_factory = sqlite3.Row
        policy = json.loads((folder/ports.owner.money.POLICY).read_bytes())
        return dict(owner=query(log,"SELECT * FROM owner"),stop=query(book,"SELECT stop FROM owner"),
            rates={k:policy[k] for k in ("input_rate","output_rate")},
            charges=query(book,"SELECT * FROM charges"),enrollments=query(book,"SELECT * FROM enrollments"),
            roles=query(book,"SELECT slot,role,run,pid FROM sdk_roles"),
            attempts=query(log,"SELECT attempt_id,logical_key,context,state,reservation,usage_status,usage,model FROM attempts"),
            events=query(log,"SELECT attempt_id,state FROM events WHERE attempt_id IS NOT NULL ORDER BY seq"))

if __name__=="__main__":
    sys.addaudithook(ports.staging.guard)
    print(json.dumps(extract(Path(sys.argv[1]).resolve()),indent=2,sort_keys=True))
