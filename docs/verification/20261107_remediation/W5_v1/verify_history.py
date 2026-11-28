from pathlib import Path
import json,hashlib,os
ROOT=Path.cwd();HERE=ROOT/'docs/verification/20261107_remediation/W5_v1'
def sha(path):
 h=hashlib.sha256()
 with path.open('rb') as f:
  for b in iter(lambda:f.read(1024*1024),b''):h.update(b)
 return h.hexdigest()
W4=ROOT/'docs/verification/20261107_remediation/W4_v1'
expected=json.loads((W4/'before.json').read_text())['immutable_manifests']
expected['docs/verification/20261107_remediation/W4_v1/manifest.json']='50e2121eabf02badc1a3411be714354d427b51799e9adb3c639424c955ffb5d7'
records={}
for name,want in expected.items():
 p=ROOT/name;assert sha(p)==want,name
 files=json.loads(p.read_text())['files']
 for child,digest in files.items():assert sha(p.parent/child)==digest,(name,child)
 records[name]={'manifest_sha256':want,'files_verified':len(files)}
print({'verified_manifests':len(records),'verified_files':sum(v['files_verified'] for v in records.values())})
(HERE/'immutable-inputs.json').write_text(json.dumps({'result':'PASS','command':['python3',str(Path(__file__).relative_to(ROOT))],'manifests':records},indent=2)+'\n')
