import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
PRIOR = ROOT / "docs/verification/20261125_g6_decision_v1/input-integrity.json"
OUTPUT = Path(__file__).resolve().parent / "input-integrity.json"

prior = json.loads(PRIOR.read_text())["current_source_sha256"]
current = {
    key: hashlib.sha256((ROOT / key).read_bytes()).hexdigest()
    for key in prior
    if (ROOT / key).is_file()
}
missing = sorted(set(prior) - set(current))
changed = sorted(key for key in set(prior) & set(current) if prior[key] != current[key])
result = {
    "prior_source_count": len(prior),
    "current_source_count": len(current),
    "unchanged_count": len(set(prior) & set(current)) - len(changed),
    "changed": changed,
    "missing": missing,
    "status": "MATCH" if not changed and not missing else "DIFFERENCE",
}
OUTPUT.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
print(json.dumps(result, ensure_ascii=False, indent=2))
