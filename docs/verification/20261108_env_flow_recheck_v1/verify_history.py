"""Read every member of the fourteen pre-existing immutable evidence bundles."""
from pathlib import Path
import hashlib,json,sys
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[2]
W6=ROOT/'docs/verification/20261107_remediation/W6_v1'
W7=ROOT/'docs/verification/20261108_remediation/W7_v1'
def sha(p):
    h=hashlib.sha256()
    with p.open('rb') as f:
        for b in iter(lambda:f.read(1024*1024),b''):h.update(b)
    return h.hexdigest()
expected=json.loads((W6/'before.json').read_text())['immutable_manifests']
expected[str((W6/'manifest.json').relative_to(ROOT))]='9d37efcd7208324cd190de44a86cc0a57c2d5e16c7090f34679a062297fa83ec'
expected[str((W7/'manifest.json').relative_to(ROOT))]='3477e3fa03ac3ea57cd6c6b0646c5a432df1885ed309d5944b7fa8421907dc87'
expected['docs/verification/20261108_cloud_pilot_v1/manifest.json']='a38d7ff2a2763320533f2d2d35e689810f1a1e0bf4746f02ed3746f556819894'
expected['docs/plans/20261108_backbone_generalization_assessment_v1/manifest.json']='26ff4d093abba9926cf5c888fabd5a4c1c39b26c4276991530a457d20d12afd8'
expected['docs/verification/20261108_multimodel_integration_v1/manifest.json']='3987d6de4a4f141ade00357254fef97e48114e94df7801ab55b6274776c2ac02'
verified={}
for name,want in expected.items():
    p=ROOT/name;assert sha(p)==want,name
    files=json.loads(p.read_text())['files']
    for child,digest in files.items():assert sha(p.parent/child)==digest,(name,child)
    verified[name]={'sha256':want,'files':len(files)}
result={'result':'PASS','command':sys.argv,'manifests':verified,'files_verified':sum(v['files'] for v in verified.values())}
(HERE/'immutable-inputs.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n')
print({'result':'PASS','manifests':len(verified),'members':result['files_verified']})
