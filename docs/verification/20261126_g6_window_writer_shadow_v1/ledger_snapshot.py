"""Export a committed SQLite view including WAL and independently reconcile request rows."""
import gzip
import hashlib
import json
from pathlib import Path
import shutil
import sqlite3
import tempfile


def export_ledger(ledger, output):
    with tempfile.TemporaryDirectory() as tmp:
        path=Path(tmp)/"snapshot.sqlite"
        target=sqlite3.connect(path)
        try:
            ledger.db.backup(target)
            target.execute("PRAGMA journal_mode=DELETE")
        finally:
            target.close()
        with path.open("rb") as src, output.open("xb") as dst:
            with gzip.GzipFile(fileobj=dst,mode="wb",mtime=0) as packed:
                shutil.copyfileobj(src,packed)
    if reconcile(output,ledger.run_id,ledger.identity_hash)!=ledger.summary():
        raise ValueError("Archived ledger differs from live request rows")


def reconcile(path, run_id, identity_hash):
    with tempfile.TemporaryDirectory() as tmp:
        data=Path(tmp)/"snapshot.sqlite"
        with gzip.open(path,"rb") as src, data.open("xb") as dst:
            shutil.copyfileobj(src,dst)
        db=sqlite3.connect(data.as_uri()+"?immutable=1",uri=True)
        db.row_factory=sqlite3.Row
        try:
            if db.execute("PRAGMA quick_check").fetchone()[0]!="ok" or [tuple(r) for r in db.execute("SELECT run_id,identity_hash FROM owner")]!=[(run_id,identity_hash)]:
                raise ValueError("Invalid archived request ledger identity/integrity")
            rows=db.execute("SELECT state,reservation,usage,usage_status,response,response_sha256 FROM attempts")
            summary=dict.fromkeys(("attempts","successes","failures","known_tokens","total_tokens","prompt_tokens","completion_tokens",
                                   "cached_tokens","reserved_tokens","unknown_requests","unresolved_requests","protocol_failures"),0)
            for row in rows:
                state=row["state"]
                summary["attempts"]+=1
                summary["successes"]+=row["response"] is not None
                if row["response"] is not None and hashlib.sha256(row["response"].encode()).hexdigest()!=row["response_sha256"]:
                    raise ValueError("Stored response digest differs")
                summary["unresolved_requests"]+=state in ("prepared","dispatch_started","unknown")
                summary["failures"]+=state=="unknown"
                summary["protocol_failures"]+=state=="invalid_response"
                if row["usage_status"]=="known":
                    usage=json.loads(row["usage"])
                    for field in ("total_tokens","prompt_tokens","completion_tokens","cached_tokens"):
                        summary[field]+=usage[field]
                    summary["known_tokens"]+=usage["total_tokens"]
                else:
                    summary["unknown_requests"]+=1
                    summary["reserved_tokens"]+=row["reservation"]
            return summary
        finally:
            db.close()
