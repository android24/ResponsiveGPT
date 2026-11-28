"""Read all sixteen prior immutable bundles; do not write in any old directory."""
from pathlib import Path
import hashlib,json,sys
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[2]
def sha(p):
    h=hashlib.sha256()
    with p.open('rb') as f:
        for block in iter(lambda:f.read(1024*1024),b''):h.update(block)
    return h.hexdigest()
old=json.loads((ROOT/'docs/verification/20261108_g6_development_v1/immutable-inputs.json').read_text())
expected={p:v['sha256'] for p,v in old['manifests'].items()}
expected['docs/verification/20261108_g6_development_v1/manifest.json']='ef3422ac1bf144137a64c06a93055b284d3b148c273bbc5a1f74c90e178057ef'
verified={}
for path,want in expected.items():
    p=ROOT/path;assert sha(p)==want
    files=json.loads(p.read_text())['files']
    for child,digest in files.items():assert sha(p.parent/child)==digest,(path,child)
    verified[path]=dict(sha256=want,files=len(files))
record=dict(result='PASS',command=sys.argv,manifests=verified,files_verified=sum(v['files'] for v in verified.values()))
(HERE/'immutable-inputs.json').write_text(json.dumps(record,ensure_ascii=False,indent=2)+'\n')
print({'result':'PASS','manifests':len(verified),'members':record['files_verified']})
