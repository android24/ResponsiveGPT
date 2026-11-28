"""Verify review registration and seal a new, immutable local evidence bundle."""

import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
from datetime import datetime, timezone

ROOT = Path(__file__).resolve().parents[3]
OUT = Path(__file__).resolve().parent
PLAN = ROOT / "docs/plans/20261028_execution"


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def load(path):
    return json.loads(Path(path).read_text())


def save(name, value):
    with (OUT / name).open("x", encoding="utf-8") as stream:
        json.dump(value, stream, ensure_ascii=False, indent=2, allow_nan=False)
        stream.write("\n")


def main():
    if (OUT / "manifest.json").exists() or (OUT / "registration-verification.json").exists():
        raise SystemExit("Review is already sealed; use a new review directory")
    before = load(OUT / "registry-before.json")
    current = load(PLAN / "acceptance-registry.json")
    assert before["stages"] == current["stages"]
    assert before["scientific_claims"] == current["scientific_claims"]
    assert before["criteria_sha256"] == current["criteria_sha256"]
    assert current["completion_audits"][:-1] == before["completion_audits"]
    record = current["completion_audits"][-1]
    assert record["audit_id"] == OUT.name and record["result"] == "NO_STAGE_PROMOTION"
    for artifact in record["artifacts"]:
        assert digest(ROOT / artifact["path"]) == artifact["sha256"]
    provenance = load(OUT / "input-provenance.json")
    assert digest(OUT / "registry-before.json") == provenance[str((PLAN / "acceptance-registry.json").relative_to(ROOT))]
    old_log = (OUT / "execution-log-before.md").read_text()
    assert (PLAN / "execution-log.md").read_text().startswith(old_log)
    assert digest(OUT / "execution-log-before.md") == provenance[str((PLAN / "execution-log.md").relative_to(ROOT))]
    for path, expected in provenance.items():
        if Path(path).name not in {"acceptance-registry.json", "execution-log.md"}:
            assert digest(ROOT / path) == expected, path
    protected = load(OUT / "protected-before.json")
    for path, expected in protected.items():
        assert digest(ROOT / path) == expected, path
    identity = load(OUT / "source-identity.json")
    for group in ("source_sha256", "test_sha256"):
        for path, expected in identity[group].items():
            assert digest(ROOT / path) == expected, path
    commands = [{"argv": [sys.executable, *sys.argv], "cwd": str(ROOT)}]
    for argv in ([sys.executable, "scripts/check_route_acceptance.py"],
                 ["git", "diff", "--check"], ["git", "log", "-1", "--format=%H"],
                 ["git", "status", "--short", "--untracked-files=all"]):
        completed = subprocess.run(argv, cwd=ROOT, text=True, capture_output=True)
        commands.append({"argv": argv, "cwd": str(ROOT), "returncode": completed.returncode,
                         "stdout": completed.stdout, "stderr": completed.stderr})
        assert completed.returncode == 0, completed.stdout + completed.stderr
    reference = ROOT / "docs/reference/20261102_legacy_workflows"
    missing_links = []
    for document in (ROOT / "README.md", ROOT / "src/responsivegpt/experiments/README.md",
                     reference / "README.md", OUT / "README.md"):
        for target in re.findall(r"\]\(([^)]+)\)", document.read_text()):
            destination = document.parent / target.split("#")[0]
            if destination == OUT / "manifest.json":
                continue
            if "://" not in target and not destination.exists():
                missing_links.append({"document": str(document), "target": target})
    assert not missing_links, missing_links
    save("registration-verification.json", {
        "result": "PASS", "scope": "Review integrity only; no scientific or implementation stage promotion",
        "commands": commands, "stage_records_unchanged": True,
        "scientific_claims_unchanged": True, "sealed_files_unchanged": len(protected),
        "registry_after_sha256": digest(PLAN / "acceptance-registry.json"),
        "execution_log_after_sha256": digest(PLAN / "execution-log.md"),
        "missing_local_links": missing_links,
    })
    artifacts = [p for p in OUT.iterdir() if p.is_file()]
    artifacts += list(reference.iterdir())
    save("manifest.json", {
        "schema_version": 1, "audit_id": OUT.name,
        "sealed_at_utc": datetime.now(timezone.utc).isoformat(),
        "scope": "New review bundle and historical documentation snapshots; old evidence untouched",
        "artifacts": [{"path": str(p.relative_to(ROOT)), "sha256": digest(p)}
                      for p in sorted(artifacts) if p.is_file()],
        "live_entry_hashes_at_seal": {str(p.relative_to(ROOT)): digest(p) for p in
                                    (ROOT / "README.md", ROOT / "src/responsivegpt/experiments/README.md")},
    })
    print(json.dumps({"review_integrity": "PASS", "stage_promotion": False,
                      "sealed_artifacts": len(artifacts), "protected_files_unchanged": len(protected)}))


if __name__ == "__main__":
    main()
