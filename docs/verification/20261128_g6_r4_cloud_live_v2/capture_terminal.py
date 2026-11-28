"""Capture the terminal run directory byte-for-byte without editing it."""
import hashlib
import json
from pathlib import Path
import shutil

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
source = ROOT/'docs/plans/20261127_g6_r4_cloud_development_v2'
batch = json.loads((source/'batch-status.json').read_text())
assert all(row['status'] != 'STARTED_WITHOUT_FINAL_STATUS' for row in batch['runs'])
assert all(row['status'] not in ('NOT_STARTED','STARTED_WITHOUT_FINAL_STATUS') for row in batch['runs'])
files = sorted(path for path in source.rglob('*') if path.is_file())
assert not any(path.is_symlink() for path in files)
target = HERE/'raw'
shutil.copytree(source, target)
fingerprints = {}
for path in files:
    name = str(path.relative_to(source))
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    assert hashlib.sha256((target/name).read_bytes()).hexdigest() == digest
    fingerprints[name] = digest
(HERE/'raw-source-sha256.json').write_text(json.dumps(dict(
    source_path=str(source.relative_to(ROOT)), files=fingerprints), indent=2)+'\n')
print(json.dumps(dict(files=len(fingerprints), raw=str(target.relative_to(ROOT)))))
