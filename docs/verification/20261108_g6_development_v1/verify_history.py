"""Verify all fifteen prior sealed manifests and their actual bytes, read only."""
from pathlib import Path
import hashlib
import json
import sys
HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]

def sha(path):
    h = hashlib.sha256()
    with path.open('rb') as handle:
        for block in iter(lambda:handle.read(1024*1024), b''):
            h.update(block)
    return h.hexdigest()

old = json.loads((ROOT/'docs/verification/20261108_env_flow_recheck_v1/immutable-inputs.json').read_text())
expected = {p:v['sha256'] for p,v in old['manifests'].items()}
expected['docs/verification/20261108_env_flow_recheck_v1/manifest.json'] = '41475a780f3789c25d8d123f77872ce97c52ddca08f26223a995270607be1d05'
verified = {}
for name, want in expected.items():
    manifest = ROOT/name
    assert sha(manifest) == want, name
    members = json.loads(manifest.read_text())['files']
    for child, digest in members.items():
        assert sha(manifest.parent/child) == digest, (name, child)
    verified[name] = dict(sha256=want, files=len(members))
result = dict(result='PASS', command=sys.argv, manifests=verified,
              files_verified=sum(v['files'] for v in verified.values()))
(HERE/'immutable-inputs.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n')
print({'result':'PASS','manifests':len(verified),'members':result['files_verified']})
