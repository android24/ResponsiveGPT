"""Supply unchanged read-only baseline data dependency and reproduce original F02."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[3]
name='src/responsivegpt/application/dilu_upstream_prompts.json'
prior=ROOT/'docs/verification/20261107_remediation/G2_closure_v1'
wanted=json.loads((prior/'before.json').read_text())['files'][name]
source=prior/'before'/name
assert hashlib.sha256(source.read_bytes()).hexdigest()==wanted
assert hashlib.sha256((ROOT/name).read_bytes()).hexdigest()==wanted
target=HERE/'before'/name;shutil.copyfile(source,target)
(HERE/'baseline-read-dependency.json').write_text(json.dumps({'path':name,'sha256':wanted,
    'provenance':str(source.relative_to(ROOT)),'reason':'The initial Python baseline capture omitted this unchanged import-time prompt JSON; copied byte-for-byte from the previously sealed G2 baseline, separately recorded without rewriting before.json.'},indent=2)+'\n')
records=[]
for label,source in [('before',HERE/'before/src'),('after',ROOT/'src')]:
    cmd=[sys.executable,str(HERE/'baseline_witness.py')]
    environment={'PYTHONPATH':str(source),'PYTHONDONTWRITEBYTECODE':'1'}
    result=subprocess.run(cmd,env={**os.environ,**environment},capture_output=True,text=True,cwd=ROOT)
    assert result.returncode==0,result.stderr
    records.append({'label':label,'command':cmd,'environment':environment,'exit_code':result.returncode,
                    'stdout':result.stdout,'stderr':result.stderr,'observed':json.loads(result.stdout)})
assert records[0]['observed']['stored_profile_changed'] and records[0]['observed']['save_calls']==1
assert not records[1]['observed']['stored_profile_changed'] and records[1]['observed']['save_calls']==0
(HERE/'baseline-witness.json').write_text(json.dumps({'initial_harness_attempt':{
    'exit_code':1,'scope':'Baseline harness dependency error, not a business verdict',
    'reason':'FileNotFoundError importing saved baseline: dilu_upstream_prompts.json absent; unchanged sealed dependency supplied with separate provenance.'},'reproductions':records},ensure_ascii=False,indent=2)+'\n')
print('Original F02 reproduced on saved baseline; current source stores no change and makes zero saves')
