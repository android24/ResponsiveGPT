"""Keep pre-protocol-pinning stress bytes as intermediate evidence, not final."""
import hashlib
import json
from pathlib import Path
import shutil
import tarfile
HERE=Path(__file__).resolve().parent
source=Path('/private/tmp/responsivegpt_w4_state_resources_v1_20261107')
replay=Path('/private/tmp/responsivegpt_w4_replay_resources_v2_20261107')
target=HERE/'state_intermediate_v1';target.mkdir(exist_ok=False)
def sha(p):
 h=hashlib.sha256()
 with p.open('rb') as stream:
  for chunk in iter(lambda:stream.read(1048576),b''):h.update(chunk)
 return h.hexdigest()
identity=json.loads((source/'source-identity.json').read_text())
assert identity==json.loads((replay/'validation-manifest.json').read_text())['source_sha256']
for name,wanted in identity.items():
 old=replay/'source_snapshot'/name;assert sha(old)==wanted
 new=source/'source_snapshot'/name;new.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(old,new)
members={str(p.relative_to(source)):sha(p) for p in sorted(source.rglob('*')) if p.is_file()}
with tarfile.open(target/'raw-evidence.tar.gz','w:gz',compresslevel=1) as archive:
 for name in members:archive.add(source/name,arcname=name,recursive=False)
verified={}
with tarfile.open(target/'raw-evidence.tar.gz','r:gz') as archive:
 for member in archive:
  if member.isfile():
   h=hashlib.sha256()
   with archive.extractfile(member) as stream:
    for chunk in iter(lambda:stream.read(1048576),b''):h.update(chunk)
   verified[member.name]=h.hexdigest()
assert members==verified
(target/'raw-member-sha256.json').write_text(json.dumps(members,indent=2)+'\n')
shutil.copy2(source/'result.json',target/'result.json')
(target/'content-review.json').write_text(json.dumps({'result':'INTERMEDIATE_PASS_NOT_FINAL_G3','members_verified':len(verified),
 'archive_sha256':sha(target/'raw-evidence.tar.gz'),'scope':'Pre-protocol-pinning 460-test source; exact raw results/source retained. Final463 source reruns the state/session stress after binding run protocol and update rule.'},indent=2)+'\n')
print(json.dumps({'result':'INTERMEDIATE_RETAINED','members':len(verified)}))
