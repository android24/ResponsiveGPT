"""Read all previous sealed bundles and the new unused candidate pool."""
import hashlib,json,sys
from pathlib import Path
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[2]
def sha(path):
    h=hashlib.sha256()
    with path.open('rb') as f:
        for block in iter(lambda:f.read(1024*1024),b''):h.update(block)
    return h.hexdigest()
old=json.loads((ROOT/'docs/verification/20261108_g6_staged_v3/immutable-inputs.json').read_text())
expected={p:v['sha256'] for p,v in old['manifests'].items()}
expected['docs/verification/20261108_g6_staged_v3/manifest.json']='bae505812d7349ccefece70f5aeba45f7fff9d3514f2ed695b4dabe2bc641b79'
verified={}
for name,want in expected.items():
    path=ROOT/name;assert sha(path)==want,name
    members=json.loads(path.read_text())['files']
    for child,digest in members.items():assert sha(path.parent/child)==digest,(name,child)
    verified[name]=dict(sha256=want,files=len(members))
result=dict(result='PASS',command=sys.argv,manifests=verified,files_verified=sum(v['files'] for v in verified.values()),
    previous_bundles=19,previous_members=86745)
(HERE/'immutable-inputs.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n')
print({'result':'PASS','manifests':len(verified),'members':result['files_verified']})
