"""Read all previous sealed bundles and the new unused candidate pool."""
import hashlib,json,sys
from pathlib import Path
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[2]
def sha(path):
    h=hashlib.sha256()
    with path.open('rb') as f:
        for block in iter(lambda:f.read(1024*1024),b''):h.update(block)
    return h.hexdigest()
old=json.loads((ROOT/'docs/verification/20261108_g6_development_v2/immutable-inputs.json').read_text())
expected={p:v['sha256'] for p,v in old['manifests'].items()}
expected['docs/verification/20261108_g6_development_v2/manifest.json']='a44a809fb47353dd5a45ebec37f2132c32b8b21128efac1e238fce333c67d28a'
expected['docs/plans/20261108_g6_holdout_pool_v1/manifest.json']='174e21f207236f724325b9734c923b522bbbd08975c7800d31715913b1bb7cc2'
verified={}
for name,want in expected.items():
    path=ROOT/name;assert sha(path)==want,name
    members=json.loads(path.read_text())['files']
    for child,digest in members.items():assert sha(path.parent/child)==digest,(name,child)
    verified[name]=dict(sha256=want,files=len(members))
result=dict(result='PASS',command=sys.argv,manifests=verified,files_verified=sum(v['files'] for v in verified.values()),
    previous_bundles=17,previous_members=78504,new_unused_pool_bundles=1,new_pool_members=259)
(HERE/'immutable-inputs.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n')
print({'result':'PASS','manifests':len(verified),'members':result['files_verified']})
