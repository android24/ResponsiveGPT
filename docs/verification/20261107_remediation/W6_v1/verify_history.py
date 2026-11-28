"""Read and hash every member of all previously sealed evidence packages."""
from pathlib import Path
import hashlib,json
ROOT=Path(__file__).resolve().parents[4];HERE=Path(__file__).resolve().parent
def sha(path):
    h=hashlib.sha256()
    with path.open('rb') as f:
        for b in iter(lambda:f.read(1024*1024),b''):h.update(b)
    return h.hexdigest()
records={}
for name,want in json.loads((HERE/'before.json').read_text())['immutable_manifests'].items():
    p=ROOT/name;assert sha(p)==want,name
    files=json.loads(p.read_text())['files']
    for child,digest in files.items():assert sha(p.parent/child)==digest,(name,child)
    records[name]={'manifest_sha256':want,'files_verified':len(files)}
for name in ['acceptance-criteria.csv','protocol-freeze.json']:
    p=ROOT/'docs/plans/20261028_execution'/name
    assert sha(p)==sha(HERE/'before'/p.relative_to(ROOT)),name
result={'result':'PASS','command':['python3',str(Path(__file__).relative_to(ROOT))],
        'manifests':records,'verified_files':sum(r['files_verified'] for r in records.values()),
        'original_49_criteria_and_protocol_unchanged':True}
(HERE/'immutable-inputs.json').write_text(json.dumps(result,indent=2)+'\n')
print({k:v for k,v in result.items() if k!='manifests'})
