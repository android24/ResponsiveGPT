"""Archive exactly the four evidence records bound to the two changed G6 entry files."""
import hashlib
import json
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
path = ROOT / "docs/plans/20261028_execution/acceptance-registry.json"
before = path.read_bytes()
registry = json.loads(before)
stage = next(s for s in registry["stages"] if s["id"] == "G6")
old = [r for r in stage["evidence_records"] if r["result"] == "PASS"]
assert {r["criterion_id"] for r in old} == {"DEV-01", "DEV-02", "DEV-03", "DEV-07"}
for r in old:
    assert {p for p, h in r["code_sha256"].items() if hashlib.sha256((ROOT/p).read_bytes()).hexdigest() != h} == {
        "src/responsivegpt/application/g6_cloud_contract.py", "src/responsivegpt/interface/g6_cloud_development.py"}
when = datetime.now(ZoneInfo("Asia/Shanghai")).isoformat(timespec="seconds")
archive = HERE / "prior-pass-records.json"
with archive.open("x") as stream:
    json.dump(old, stream, ensure_ascii=False, indent=2)
    stream.write("\n")
stage["evidence_history"].append(dict(archived_at=when, reason="New R4 four-unstarted entry; method unchanged, entry requalification pending.",
                                      prior_pass_records=str(archive.relative_to(ROOT))))
for r in old:
    r.update(result="HOLD", assessed_at=when, reviewed_by="Codex change-impact review",
             notes="Historical engineering PASS archived; supplemental dispatch changes bound entry.")
stage["current_development_decision"]["next_work_package"] = (
    "User waived provider reconciliation as a prerequisite. Preserve unknown usage and original terminal batch. "
    "Separate four-never-started G6-only supplement, no fixed-profile retry or G7; retain original caps and denominator.")
registry["updated_at"] = when
assert before == path.read_bytes()
path.write_text(json.dumps(registry, ensure_ascii=False, indent=2)+"\n")
