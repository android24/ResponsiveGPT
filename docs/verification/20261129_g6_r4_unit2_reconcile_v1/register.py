"""Seal new evidence and mechanically update the four previously qualified records."""
from datetime import datetime
import json
from pathlib import Path
import subprocess
from audit import HERE, ROOT, SOURCE, SHANGHAI, audit, check, digest


def read(p):
    return json.loads(p.read_bytes())


def main():
    offline = audit()
    check(offline == read(HERE/"offline.json"), "terminal data changed")
    eng = read(HERE/"engineering.json")
    check(len(eng["results"]) == 5 and all(r["matched_frames"] == 900 and r["frozen_checks"] == 300
          for r in eng["results"].values()) and eng["real_pairs"] == 0
          and eng["pre_draw_exclusions_recomputed"], "engineering evidence incomplete")
    tests = (HERE/"regression.log").read_text()
    check("Ran 48 tests" in tests and tests.rstrip().endswith("OK"), "regressions")
    reg = ROOT/"docs/plans/20261028_execution/acceptance-registry.json"
    registry_hash = digest(reg)
    registry = read(reg)
    stage = next(r for r in registry["stages"] if r["id"] == "G6")
    prior = read(SOURCE/"prior-pass-records.json")
    notes = {
        "DEV-01":"Five historical mechanical arms matched all 4500 actions/physics/risk rows, frozen ledgers and send roles. No paid pairs.",
        "DEV-02":"Recomputed the paid unit's originally committed target and three contexts against prior exposure and reserved holdout exclusions; no replacement draw.",
        "DEV-03":"All five fixture frozen scores matched the sealed baseline, with 1500 frozen checks; targeted calibration, risk and missingness regressions passed.",
        "DEV-07":"Both fixture attempts and the actual terminal 385-frame failure are retained. One unresolved cloud reservation and four never-started slots. Engineering-only, no formal efficacy claim."}
    check(set(notes) == {r["criterion_id"] for r in prior}, "prior records mismatch")
    implementation = read(SOURCE/"manifest.json")["implementation"]
    for old in prior:
        changed = {k for k,v in old["code_sha256"].items() if digest(ROOT/k) != v}
        check(changed == {k for k in implementation if k.startswith("src/")}, "unreviewed source drift")
    now = datetime.now(SHANGHAI).isoformat(timespec="seconds")
    def members(folder, relative_to):
        return {str(p.relative_to(relative_to)):digest(p) for p in sorted(folder.rglob("*"))
                if p.is_file() and "__pycache__" not in p.parts and p.name != ".DS_Store"}
    manifest = HERE/"manifest.json"
    scope = "Read-only R4 unit2 terminal reconciliation, three unauthenticated HEADs and zero external inference; legacy offline engineering requalification only. Charge unresolved."
    body = dict(scope=scope,base_commit=subprocess.check_output(["git","rev-parse","HEAD"],text=True,cwd=ROOT).strip(),
                implementation=implementation,files=members(HERE,HERE),raw=members(ROOT/"runs/g6_r4_unit2_reconcile_v1",ROOT))
    historical_bridge = "docs/verification/20261128_g6_r4_transport_v1/bridge.py"
    body["fixture_entry"] = {historical_bridge:digest(ROOT/historical_bridge)}
    with manifest.open("x") as stream:
        json.dump(body,stream,indent=2)
        stream.write("\n")
    link = dict(path=str(manifest.relative_to(ROOT)),sha256=digest(manifest))
    for old in prior:
        cid = old["criterion_id"]
        active = next(r for r in stage["evidence_records"] if r["criterion_id"] == cid)
        check(active["result"] == "HOLD" and old["result"] == "PASS", cid)
        active.update(old, result="PASS", notes=notes[cid], assessed_at=now,
                      reviewed_by="Codex offline differential and paid stop review",
                      artifacts=old["artifacts"]+[link],code_sha256=old["code_sha256"]|implementation)
    stage["development_evidence_bundles"].append(dict(**link,members=len(body["files"]),scope=scope))
    stage["current_development_decision"]["next_work_package"] = (
        "Local TCP-stop audit and four engineering requalifications complete. Await redacted provider-side evidence for the 16:40:04-09 Asia/Shanghai GPT-5.2 attempt. Retain unresolved reservation, stopped unit and 0/4 pairs. Do not retry, resume, substitute a sample, or enter G7.")
    registry["updated_at"] = now
    check(digest(reg) == registry_hash, "registry changed concurrently")
    reg.write_text(json.dumps(registry,indent=2,ensure_ascii=False)+"\n")
    print(link)


if __name__ == "__main__":
    main()
