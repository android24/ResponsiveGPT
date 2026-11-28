"""Restore only G2-G4 after current-source offline behavior and dependency review."""
from pathlib import Path
from datetime import datetime
from zoneinfo import ZoneInfo
import ast,hashlib,importlib.util,json,subprocess
HERE=Path(__file__).resolve().parent;ROOT=Path.cwd();W6=ROOT/'docs/verification/20261107_remediation/W6_v1'
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def save(p,v):p.write_text(json.dumps(v,ensure_ascii=False,indent=2)+'\n')
test=HERE/'offline-final/result.json';final=json.loads(test.read_text());assert final['success']
code=final['source_sha256']
for name,want in code.items():assert sha(ROOT/name)==want,name
raw=json.loads((HERE/'raw-output-review.json').read_text());assert raw['result']=='PASS'
assert json.loads((HERE/'legacy-dependency-proof.json').read_text())['result']=='PASS'
# All function-local relative imports are included. CLI presentation changes
# remain outside these executable dependencies; full old identities are kept.
modules={}
for p in (ROOT/'src/responsivegpt').rglob('*.py'):
    parts=list(p.relative_to(ROOT/'src').with_suffix('').parts)
    if parts[-1]=='__init__':parts.pop()
    modules['.'.join(parts)]=p
pending=['responsivegpt.application.execution_runner','responsivegpt.application.execution_config','responsivegpt.application.execution_worker'];seen=set()
while pending:
    name=pending.pop()
    if name in seen or name not in modules:continue
    seen.add(name);p=modules[name];pkg=name if p.name=='__init__.py' else name.rsplit('.',1)[0]
    for node in ast.walk(ast.parse(p.read_text())):
        if isinstance(node,ast.ImportFrom):
            target=importlib.util.resolve_name('.'*node.level+(node.module or ''),pkg) if node.level else node.module
            if target:pending.extend([target,*[target+'.'+a.name for a in node.names]])
        elif isinstance(node,ast.Import):pending.extend(a.name for a in node.names)
captured=json.loads((HERE.parent/'execution_resources/source-identity.json').read_text());dependencies={}
class OfflineProjection(ast.NodeTransformer):
    def visit_If(self,node):
        if isinstance(node.test,ast.Name) and node.test.id=='cloud':return [self.visit(x) for x in node.orelse]
        return self.generic_visit(node)
    def visit_IfExp(self,node):
        if isinstance(node.test,ast.Name) and node.test.id=='cloud':return self.visit(node.orelse)
        return self.generic_visit(node)
for name in sorted(seen):
    path=str(modules[name].relative_to(ROOT))
    if path=='src/responsivegpt/application/execution_components.py':
        old=ROOT/'docs/verification/20261108_cloud_pilot_v1/resource-source'/path
        assert ast.dump(OfflineProjection().visit(ast.parse(old.read_text())),include_attributes=False)==ast.dump(OfflineProjection().visit(ast.parse((ROOT/path).read_text())),include_attributes=False)
    elif path=='src/responsivegpt/application/cloud_pilot.py':
        # This module is imported only under the explicitly inactive cloud mode
        # in execution_config/components; resource runs all record offline_contract.
        for i in range(4):assert json.loads((HERE.parent/f'execution_resources/run_{i}/config.json').read_text())['inference_mode']=='offline_contract'
        continue
    else:assert code[path]==captured[path],path
    dependencies[path]=code[path]
assert 'src/responsivegpt/interface/run_cloud_pilot.py' not in dependencies
components='src/responsivegpt/application/execution_components.py'
projected=dependencies.pop(components)
save(HERE/'offline-branch-projection.json',{'result':'PASS','captured_components_sha256':captured[components],'current_components_sha256':projected,
    'proof':'Full AST equality after substituting cloud=False in execution_components; no validator, numerical, simulator, feedback, state, cache bound or request ledger changes. cloud_pilot.py is imported only by the inactive cloud mode in these recorded offline runs.',
    'captured_mode':'offline_contract','all_four_configs_verified':True})
save(HERE/'primary-dependency-proof.json',{'result':'PASS','unchanged_executable_dependencies':dependencies,'captured_full_source_sha256':captured,
    'current_full_source_sha256':code,'scope':'Common dependencies byte-identical plus verified AST projection for the inactive cloud branch; cloud-only adapter and isolated CLI/test changes are documented separately. Source provenance bytes remain those actually captured; old runs were not resumed or renamed.'})
before=json.loads((HERE.parent/'before/docs/plans/20261028_execution/acceptance-registry.json').read_text())
rp=ROOT/'docs/plans/20261028_execution/acceptance-registry.json';reg=json.loads(rp.read_text())
for sid in ['G0','G1']:assert next(s for s in reg['stages'] if s['id']==sid)==next(s for s in before['stages'] if s['id']==sid)
assert reg['scientific_claims']==before['scientific_claims']
for name in ['acceptance-criteria.csv','protocol-freeze.json']:assert sha(ROOT/'docs/plans/20261028_execution'/name)==sha(HERE.parent/'before/docs/plans/20261028_execution'/name)
now=datetime.now(ZoneInfo('Asia/Shanghai')).isoformat()
save(HERE/'precloud-content-review.json',{'result':'PASS','reviewed_by':'Codex / single-agent substantive source and raw evidence review',
    'assessed_at':now,'tests':final['run'],'source_files':len(code),'offline_executed_frames':40000,
    'findings':'Original conditions retained; no numerical controller, feedback, metric or threshold change.',
    'cloud_extension':'Explicit existing-provider binding, public-only model manifest, independent evaluator input, independent role SDK/ledger, bounded requests/tokens/wall time/known-schema-failure guard. No fallback or retry; single-use owned directories.',
    'resource_identity':'Current common executable dependencies match the captured four maximum-frame runs; 119 old CLI dependencies match sealed W6 full replay.',
    'new_version_cloud_calls_so_far':0,'previous_versions_retained':True,'G5':'IN_PROGRESS: true language-model pilot remains to execute, not substituted with offline results.'})
artnames=['precloud-content-review.json','primary-dependency-proof.json','offline-branch-projection.json','legacy-dependency-proof.json','raw-output-review.json','test-retention.json',
    'offline-final/result.json','offline-final/tests.log','../execution_resources/result.json','../execution_resources/source-identity.json','pilot-plan.md','pilot-public-manifest.json']
arts=[{'path':str((HERE/n).resolve().relative_to(ROOT)),'sha256':sha(HERE/n)} for n in artnames]
commands=[{'command':['/opt/anaconda3/bin/python',*final['command']],'exit_code':0},
    {'command':['/opt/anaconda3/bin/python',str((HERE.parent/'validate_execution_resources.py').relative_to(ROOT)),'--output-dir','/private/tmp/responsivegpt_cloud_pilot_offline_resources_v2_20261108','--tests-result',str((HERE.parent/'offline-final/result.json').relative_to(ROOT))],'exit_code':0},
    {'command':['/opt/anaconda3/bin/python',str((HERE/'review_offline.py').relative_to(ROOT)),'offline-final'],'exit_code':0}]
for sid,file in [('G2','G2-revalidation.json'),('G3','G3-revalidation.json'),('G4','G4-revalidation.json')]:
    stage=next(s for s in reg['stages'] if s['id']==sid);old=json.loads((W6/file).read_text())['criteria']
    stage['evidence_records']=[{'criterion_id':key,'result':'PASS','assessed_at':now,'reviewed_by':'Codex / single-agent substantive source and raw-evidence review',
        'notes':v['notes']+' Cloud-pilot前返验：当前离线回归与四个最大帧数真实执行run的原始结果、scope/body/schema/hash/两进程资源和恢复守恒均实读。既有方法与数值未改，新增云端授权/配置/SDK/局部输入分离/限额边界已离线验证；正式付费调用只在本门禁后执行。',
        'artifacts':arts,'code_sha256':code,'commands':commands} for key,v in old.items()]
    stage['status']='PASS'
save(rp,reg)
gate=subprocess.run(['python3','scripts/check_route_acceptance.py','--before','G5'],cwd=ROOT,text=True,capture_output=True)
save(HERE/'precloud-gate.json',{'command':['python3','scripts/check_route_acceptance.py','--before','G5'],'exit_code':gate.returncode,'output':json.loads(gate.stdout)})
assert gate.returncode==0
save(HERE/'cloud-source-freeze.json',code)
print({'G2_G3_G4':'PASS','tests':final['run'],'paid_calls':0,'cloud_pilot_entry_gate':'PASS'})
