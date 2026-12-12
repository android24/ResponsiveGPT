"""Archive-linked invalidation of the four G6 PASS records bound to this change."""
import datetime
import json
from pathlib import Path

here = Path(__file__).resolve().parent
root = here.parents[2]
path = root / "docs/plans/20261028_execution/acceptance-registry.json"
registry = json.loads(path.read_bytes())
g6 = next(s for s in registry["stages"] if s["id"] == "G6")
old = [r for r in g6["evidence_records"] if r["result"] == "PASS"]
if old != json.loads((here/"prior-pass-records.json").read_bytes()) or len(old) != 4:
    raise ValueError("archive the exact active records before invalidation")
when = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=8))).isoformat(timespec="seconds")
g6["evidence_history"].append(dict(archived_at=when, reason="R4 unit 2 native plan admission changes bound files",
    prior_pass_records=str((here/"prior-pass-records.json").relative_to(root))))
for record in old:
    record.update(result="HOLD", assessed_at=when, reviewed_by="Codex change-impact review",
                  notes="Historical PASS preserved; changed G6 entry requires requalification.")
registry["updated_at"] = when
path.write_text(json.dumps(registry, ensure_ascii=False, indent=2) + "\n")
