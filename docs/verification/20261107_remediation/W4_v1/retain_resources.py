"""Preserve closed outputs exactly; record actual roots and G2 source equivalence."""
import hashlib
import json
from pathlib import Path
import shutil

HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[3]
def sha(path):
 h=hashlib.sha256()
 with path.open('rb') as stream:
  for chunk in iter(lambda:stream.read(1048576),b''):h.update(chunk)
 return h.hexdigest()
final=json.loads((HERE/'final7/result.json').read_text());assert final['success'] and final['run']==463
for name,want in final['source_sha256'].items():assert sha(ROOT/name)==want,name
relocations=[]
for name,actual in [('replay_resources','/private/tmp/responsivegpt_w4_replay_resources_v2_20261107'),
                    ('state_resources','/private/tmp/responsivegpt_w4_state_resources_v2_20261107')]:
 source=Path(actual);target=HERE/name
 result=json.loads((source/'result.json').read_text());assert result['result']=='PASS'
 assert result['concurrent_observed']==4
 assert not target.exists()
 shutil.copytree(source,target)
 original={str(p.relative_to(source)):sha(p) for p in sorted(source.rglob('*')) if p.is_file()}
 retained={str(p.relative_to(target)):sha(p) for p in sorted(target.rglob('*')) if p.is_file()}
 assert original==retained
 relocations.append({'actual_root':actual,'retained_root':str(target.relative_to(ROOT)),'result':'BYTE_IDENTICAL','original_retained':True,'files':retained})
for name,want in final['source_sha256'].items():
 target=HERE/'source_snapshot'/name;target.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(ROOT/name,target);assert sha(target)==want
captured=json.loads((HERE/'replay_resources/validation-manifest.json').read_text())['source_sha256']
scope=json.loads((HERE/'G2-dependency-scope.json').read_text())
assert scope['result']=='PASS' and captured==scope['captured_full_source_sha256']
assert final['source_sha256']==scope['current_full_source_sha256']
for name,want in scope['static_transitive_imports_including_function_local_imports'].items():assert sha(ROOT/name)==want
assert json.loads((HERE/'state_resources/source-identity.json').read_text())==final['source_sha256']
(HERE/'relocation-verification.json').write_text(json.dumps({'result':'PASS','relocations':relocations,
 'embedded_absolute_paths':'Unmodified actual execution roots. Map the relative suffix to retained_root; actual original fixtures remain available during review.',
 'source_identity':{'G2_executable_dependency_files_byte_identical_to_final':True,'G2_captured_files':len(captured),
 'G2_scope_artifact_sha256':sha(HERE/'G2-dependency-scope.json'),
 'scope':'G2 replay/recovery uses its exact captured source; its 116 executable dependency files are unchanged. Later protocol pinning changes only two G3-only modules plus a new test, all absent from that dependency closure. Final463 tests and the repeated G3 state stress use the complete final235-file source. Older source/state stress preserved separately, never relabeled.'}},ensure_ascii=False,indent=2)+'\n')
print(json.dumps({'result':'RETAINED','batches':2,'raw_files':sum(len(r['files']) for r in relocations),'source_files':len(final['source_sha256'])}))
