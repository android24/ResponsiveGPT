"""Reproduce F14 against W2's read-only code baseline in an isolated process."""
import ast
import contextlib
from dataclasses import replace
import csv
import hashlib
import importlib.util
import io
import json
from pathlib import Path
import socket
import shutil
import sys
from types import SimpleNamespace

HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[3]
OUT=HERE/'baseline_witness_v2'
if OUT.exists():raise RuntimeError('Witness version already exists')
OUT.mkdir()
# Preserve the Python baseline unchanged; only materialize missing static
# package data in this new isolated copy, checked against W1's frozen identity.
materialized=OUT/'materialized_src'
shutil.copytree(HERE/'before/src',materialized)
prompt='src/responsivegpt/application/dilu_upstream_prompts.json'
old=json.loads((ROOT/'docs/verification/20261107_remediation/W1_v1/final/fixtures/builder_identity/config.json').read_text())['comparison_assets']['source_sha256'][prompt]
assert hashlib.sha256((ROOT/prompt).read_bytes()).hexdigest()==old
shutil.copyfile(ROOT/prompt,materialized/'responsivegpt/application/dilu_upstream_prompts.json')
blocked=[]
def deny(*a,**k):blocked.append(True);raise AssertionError('No real network in baseline witness')
socket.socket.connect=deny;socket.socket.connect_ex=deny;socket.create_connection=deny
sys.path.insert(0,str(materialized));sys.dont_write_bytecode=True
sys.modules['run_checks']=SimpleNamespace(HERE=OUT,ROOT=ROOT,block_network=lambda:None,write=lambda *a:None)
path=ROOT/'docs/audits/20261107_independent_code_v1/probes.py'
spec=importlib.util.spec_from_file_location('baseline_probes',path);probes=importlib.util.module_from_spec(spec);spec.loader.exec_module(probes)
tree=ast.parse(path.read_text());node=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=='runner')
source=ast.get_source_segment(path.read_text(),node)
# W1 already requires acquiring an empty directory before populating fixtures.
# No selection, safety, serialization or runner business behavior is modified.
source=source.replace('    logger = RunLogger(run_dir=str(root))\n','').replace('    root.mkdir()\n','    root.mkdir()\n    logger = RunLogger(run_dir=str(root))\n')
namespace=vars(probes).copy();exec(compile(source,str(path)+' [harness ownership adaptation]','exec'),namespace)
(OUT/'adapted_harness.py').write_text(source+'\n')
captured=io.StringIO();result={}
with contextlib.redirect_stdout(captured),contextlib.redirect_stderr(captured):
 try:
  namespace['runner'](OUT/'unknown_vru',options={'dry_run':True})
 except TypeError as exc:result['unknown_vru']={'error_class':type(exc).__name__,'message':str(exc)}
 ego={'id':'ego','class':'car','lane_id':'0','x':0.,'y':0.,'vx':20.,'vy':0.}
 observed=probes.scene(traffic_observation={'ego':ego,'vehicles':[dict(ego,id='other',x=50.)]})
 namespace['runner'](OUT/'observed_vru',options={'dry_run':True},frames=[observed])
 rows=list(csv.reader((OUT/'observed_vru/frame_metrics.csv').open()))
 result['csv']={'header_length':len(rows[0]),'row_length':len(rows[1]),'misaligned_row':dict(zip(rows[0],rows[1]))}
assert result['unknown_vru']['error_class']=='TypeError'
assert result['csv']['header_length']==43 and result['csv']['row_length']==40
assert not blocked
result.update(scope='Baseline W1 code; original audit helper with only directory acquisition moved before fixture writes',real_network_calls=0,
 baseline_source_identity='before.json',original_probe_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
 command=[sys.executable,str(Path(__file__).resolve())])
(OUT/'stdout.log').write_text(captured.getvalue());(OUT/'result.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n')
print(json.dumps({'reproduced':['dry_run_unknown_vru','dry_run_csv'],'real_network_calls':0}))
