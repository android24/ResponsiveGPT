"""Seal final W4 evidence once; no edits to earlier accepted snapshots."""
from datetime import datetime
import hashlib
import json
from pathlib import Path
from zoneinfo import ZoneInfo

HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[3]
assert not (HERE/'manifest.json').exists()
def sha(path):
 h=hashlib.sha256()
 with path.open('rb') as f:
  for chunk in iter(lambda:f.read(1048576),b''):h.update(chunk)
 return h.hexdigest()
registration=json.loads((HERE/'registration-verification.json').read_text())
assert registration['result']=='PASS' and registration['verified_findings']==10
assert all(registration['stage_status'][g]=='PASS' for g in ('G0','G1','G2','G3'))
assert all(registration['stage_status'][g]=='NOT_STARTED' for g in ('G4','G5','G6','G7','G8'))
for name,want in registration['registration_hashes'].items():assert sha(ROOT/name)==want,name
before=json.loads((HERE/'before.json').read_text())
for name,want in before['files'].items():assert sha(HERE/'before'/name)==want,name
final=json.loads((HERE/'final7/result.json').read_text())
assert final['success'] and final['run']==463
for name,want in final['source_sha256'].items():assert sha(ROOT/name)==want and sha(HERE/'source_snapshot'/name)==want,name
for name,saved in registration['immutable_inputs'].items():
 p=ROOT/name;assert sha(p)==saved['sha256']
 for child,wanted in json.loads(p.read_text())['files'].items():assert sha(p.parent/child)==wanted,(name,child)
relocation=json.loads((HERE/'relocation-verification.json').read_text());assert relocation['result']=='PASS'
for batch in relocation['relocations']:
 root=ROOT/batch['retained_root']
 for name,wanted in batch['files'].items():assert sha(root/name)==wanted,name
failed=HERE/'replay_failed_identity_v1';review=json.loads((failed/'content-review.json').read_text())
assert review['result']=='FAIL_NOT_ACCEPTED' and sha(failed/'raw-evidence.tar.gz')==review['archive_sha256']
assert review['all_raw_members_verified']==len(json.loads((failed/'raw-member-sha256.json').read_text()))
intermediate=HERE/'state_intermediate_v1'
intermediate_review=json.loads((intermediate/'content-review.json').read_text())
assert intermediate_review['result']=='INTERMEDIATE_PASS_NOT_FINAL_G3'
assert sha(intermediate/'raw-evidence.tar.gz')==intermediate_review['archive_sha256']
assert intermediate_review['members_verified']==len(json.loads((intermediate/'raw-member-sha256.json').read_text()))
for gate in json.loads((HERE/'gates-after.json').read_text()):
 assert gate['exit_code']==gate['expected_exit_code'] and not json.loads(gate['stdout'])['errors']
prefdoc=ROOT/'docs/plans/20261028_execution/preference-contract.md'
(HERE/'preference-contract-final.md').write_bytes(prefdoc.read_bytes())
commands=[
 {'command':['/opt/anaconda3/bin/python',str(HERE/'prepare.py')],'exit_code':0,
  'scope':'Before-G3 gate, baseline/immutable hashes, G2 and eight findings invalidated before shared source changes.'},
 {'command':['/opt/anaconda3/bin/python',str(HERE/'retain_dependencies_and_witness.py')],'exit_code':0,
  'scope':'Record missing baseline read dependency by sealed G2 hash, retain original harness failure, reproduce before bug and current zero-save fix.'},
 {'command':['/opt/anaconda3/bin/python',str(HERE/'retain_failed_replay.py')],'exit_code':0,
  'scope':'Full failed first replay/source identity refusal, exact captured source, raw members and archive independently verified; never counted as PASS.'},
 {'command':['/opt/anaconda3/bin/python',str(HERE/'verify_dimension_matrix.py')],'exit_code':0,
  'scope':'Independent frozen parameter/unit reference; all six signed coordinate changes visible in actual fast/planning/RAG inputs, original SQLite and prompts retained.'},
 {'command':['/opt/anaconda3/bin/python',str(HERE/'retain_resources.py')],'exit_code':0,
  'scope':'Two closed stress batches copied byte-identically; original roots retained. G2 has unchanged executable dependencies and its original source snapshot; G3 stress uses final source.'},
 {'command':['/opt/anaconda3/bin/python',str(HERE/'verify_g2_dependency_scope.py')],'exit_code':0,
  'scope':'116 executable G2 dependency files unchanged after late G3-only protocol pinning; original G2 source retained without relabeling or resuming under new full source.'},
 {'command':['/opt/anaconda3/bin/python',str(HERE/'retain_intermediate_state.py')],'exit_code':0,
  'scope':'Old state stress/source preserved as intermediate; raw archive members independently verified, not final G3 evidence.'},
 *[{'command':['/opt/anaconda3/bin/python',str(HERE/'protocol_restart_witness.py'),str(HERE/batch)],'exit_code':0,
    'scope':'Explicit pre-fix, intermediate and final restart-ordering witness; each result retains actual component source identity.'}
   for batch in ('protocol_restart_before','protocol_restart_after','protocol_restart_final')],
 {'command':['/opt/anaconda3/bin/python',str(HERE/'review_and_register.py')],'exit_code':0,
  'stdout':'W4/G3 PASS; G2 revalidated; 463 offline tests, 10/17 findings, next G4/W5',
  'scope':'Substantive source/raw evidence review, original seven G3 and five G2 criteria, registration and expected gate results.'},
 {'command':['/opt/anaconda3/bin/python',str(HERE/'seal.py')],'exit_code':0,
  'scope':'Recheck source/raw/immutable/document hashes, seal complete recursive evidence and readonly permissions.'},
]
(HERE/'control-commands.json').write_text(json.dumps({'cwd':str(ROOT),'environment':{'PYTHONDONTWRITEBYTECODE':'1','PYTHONPATH':'src:.'},
 'commands':commands,'other_commands':'commands.json contains every unit/stress attempt; gates-before/after contain actual argv, raw stdout/stderr and exit codes. Child argv/PIDs in raw stress artifacts and tests. No real network or paid calls.'},ensure_ascii=False,indent=2)+'\n')
files={str(p.relative_to(HERE)):sha(p) for p in sorted(HERE.rglob('*')) if p.is_file() and p!=HERE/'manifest.json'}
manifest={'schema_version':1,'evidence_id':'20261107_remediation_W4_v1','sealed_at':datetime.now(ZoneInfo('Asia/Shanghai')).isoformat(),
 'hash_algorithm':'SHA-256','scope':'All W4 evidence, baseline/final source, failed test iterations, failed source-drift replay archive and verified raw members, final two stress batches, real SQLite crash/CAS files, raw prompts and nested manifests. Exclude only this top-level manifest; future work uses a new directory.','files':files}
(HERE/'manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+'\n')
for p in HERE.rglob('*'):
 if p.is_file():p.chmod(0o444)
for p in sorted((p for p in HERE.rglob('*') if p.is_dir()),key=lambda p:len(p.parts),reverse=True):p.chmod(0o555)
HERE.chmod(0o555)
for name,want in files.items():assert sha(HERE/name)==want,name
print(json.dumps({'result':'SEALED','files':len(files),'manifest_sha256':sha(HERE/'manifest.json'),'tests':463,
 'G2':'PASS','G3':'PASS','verified_findings':10,'architecture_controls_verified':0,'next':'G4/W5'}))
