"""Preserve the source-drift validation failure; never relabel it as PASS."""
import hashlib
import json
from pathlib import Path
import shutil
import tarfile

HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[3]
source=Path('/private/tmp/responsivegpt_w4_replay_resources_v1_20261107')
target=HERE/'replay_failed_identity_v1';target.mkdir(exist_ok=False)
def sha(p):
 h=hashlib.sha256()
 with p.open('rb') as f:
  for chunk in iter(lambda:f.read(1048576),b''):h.update(chunk)
 return h.hexdigest()
assert (source/'failure.json').exists() and not (source/'result.json').exists()
identity=json.loads((source/'validation-manifest.json').read_text())['source_sha256']
for name,wanted in identity.items():
 assert sha(ROOT/name)==wanted,name
 path=source/'source_snapshot'/name;path.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(ROOT/name,path)
for name in ('failure.json','validation-manifest.json'):shutil.copyfile(source/name,target/name)
members={str(p.relative_to(source)):sha(p) for p in sorted(source.rglob('*')) if p.is_file()}
(target/'raw-member-sha256.json').write_text(json.dumps(members,indent=2)+'\n')
with tarfile.open(target/'raw-evidence.tar.gz','w:gz',compresslevel=1) as archive:
 for name in members:archive.add(source/name,arcname=name,recursive=False)
verified={}
with tarfile.open(target/'raw-evidence.tar.gz','r:gz') as archive:
 for member in archive:
  if member.isfile():
   with archive.extractfile(member) as f:
    h=hashlib.sha256()
    for chunk in iter(lambda:f.read(1048576),b''):h.update(chunk)
   verified[member.name]=h.hexdigest()
assert members==verified
(target/'content-review.json').write_text(json.dumps({'result':'FAIL_NOT_ACCEPTED','reason':'Added online module/test files while first replay batch was running. All initial 10000-frame workers completed, but completed-run recovery correctly refused the changed full run/source identity before mutation.',
 'actual_output':str(source),'original_retained':True,'no_identity_or_bound_bypass':True,
 'all_raw_members_verified':len(verified),'archive_sha256':sha(target/'raw-evidence.tar.gz'),
 'source_snapshot_scope':'Exact captured 232-file source; added online files are not relabeled as part of that earlier batch.'},ensure_ascii=False,indent=2)+'\n')
print(json.dumps({'result':'FAILED_ATTEMPT_RETAINED','members':len(verified)}))
