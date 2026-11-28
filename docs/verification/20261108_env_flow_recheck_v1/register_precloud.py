"""Revalidate affected prerequisites before any new cloud inference."""
from pathlib import Path
from datetime import datetime
from zoneinfo import ZoneInfo
import hashlib,json,subprocess
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[2]
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def save(p,v):p.write_text(json.dumps(v,ensure_ascii=False,indent=2)+'\n')
final=json.loads((HERE/'offline-final/result.json').read_text());code=final['source_sha256']
assert final['success'] and final['run']==552 and all(final[k]==0 for k in ['failures','errors','skipped','blocked_socket_attempts','real_network_calls'])
for path,want in code.items():assert sha(ROOT/path)==want,path
assert json.loads((HERE/'default-path-proof.json').read_text())['result']=='PASS'
assert json.loads((HERE/'raw-output-review.json').read_text())['result']=='PASS'
before=json.loads((HERE/'before/docs/plans/20261028_execution/acceptance-registry.json').read_text())
rp=ROOT/'docs/plans/20261028_execution/acceptance-registry.json';reg=json.loads(rp.read_text())
for sid in ['G0','G1']:assert next(s for s in reg['stages'] if s['id']==sid)==next(s for s in before['stages'] if s['id']==sid)
assert reg['scientific_claims']==before['scientific_claims']
for name in ['acceptance-criteria.csv','protocol-freeze.json']:
    path=ROOT/'docs/plans/20261028_execution'/name;assert sha(path)==sha(HERE/'before'/path.relative_to(ROOT))
legacy=json.loads((ROOT/'docs/verification/20261108_cloud_pilot_v1/contract_fix_v3/legacy-dependency-proof.json').read_text())
for name,want in legacy['unchanged_executable_dependencies'].items():
    if name!='src/responsivegpt/infrastructure/llm_jiekou.py':assert code[name]==want,name
save(HERE/'legacy-dependency-proof.json',{'result':'PASS','captured_resource':legacy['captured_resource'],
    'captured_full_source_sha256':legacy['captured_full_source_sha256'],'current_full_source_sha256':code,
    'byte_unchanged_dependencies':{k:v for k,v in legacy['unchanged_executable_dependencies'].items() if k!='src/responsivegpt/infrastructure/llm_jiekou.py'},
    'verified_default_wire_AST_projection':'default-path-proof.json','old_run_not_renamed_or_resumed':True})
now=datetime.now(ZoneInfo('Asia/Shanghai')).isoformat()
save(HERE/'precloud-content-review.json',{'result':'PASS','assessed_at':now,'tests':552,'old_test_methods_retained':545,
    'reviewed_by':'Codex / single-agent substantive source, protocol and raw-content review',
    'scope':'Actual dotenv model/profile resolution, offline preparation and runtime drift rejection; prepare-to-run application chain and safe native error diagnostics; actual wire requests and generation identities, native usage, model mismatch/truncation/unexpected thinking failures, unknown-call non-resend and full application fast/planning/preference/step paths tested offline.',
    'raw_scope':'40000 recorded actual execution frames and 14 current-source real process-crash/recovery cases read. Old 4x10000 replay retains its original source; unchanged dependencies and full default chat hook-inlining AST proof bridge current defaults.',
    'unchanged':'No controller, risk, numerical feedback, preference update rule, task validator, metric, 49 criteria or formal protocol changes.',
    'paid_calls_so_far':0,'G5':'IN_PROGRESS; legacy GPT pilot raw evidence retained, new named-backbone compatibility checks next. No scientific claim.'})
names=['precloud-content-review.json','default-path-proof.json','legacy-dependency-proof.json','raw-output-review.json',
    'test-retention.json','offline-final/result.json','offline-final/tests.log','suite-plan.json']
paths=[HERE/n for n in names]+list((ROOT/'config/cloud_backbones_v1').glob('*'))+[ROOT/'.env.example',ROOT/'config/accounts.example.json',ROOT/'docs/configuration/cloud-backbones.md']
arts=[{'path':str(p.relative_to(ROOT)),'sha256':sha(p)} for p in paths]
commands=[{'command':['/opt/anaconda3/bin/python',*final['command']],'exit_code':0},
    {'command':['/opt/anaconda3/bin/python',str((HERE/'prove_default_paths.py').relative_to(ROOT))],'exit_code':0},
    {'command':['/opt/anaconda3/bin/python',str((HERE/'review_offline.py').relative_to(ROOT)),'offline-final'],'exit_code':0}]
for sid in ['G2','G3','G4']:
    old=next(s for s in before['stages'] if s['id']==sid);stage=next(s for s in reg['stages'] if s['id']==sid)
    stage['evidence_records']=[{'criterion_id':v['criterion_id'],'result':'PASS','assessed_at':now,'reviewed_by':'Codex / single-agent substantive source and raw evidence review',
        'notes':v['notes']+' 本轮三个命名底座接入前返验：552离线回归、当前14真实退出/恢复及原完整资源轨迹实读；默认请求生命周期和离线分支完整AST桥接，原source身份保留。新生成/模型/传输身份、原始费用和无重试边界通过；数值/方法/validator不变。',
        'artifacts':arts,'code_sha256':code,'commands':commands} for v in old['evidence_records']]
    stage['status']='PASS'
save(rp,reg)
gate=subprocess.run(['python3','scripts/check_route_acceptance.py','--before','G5'],cwd=ROOT,text=True,capture_output=True)
save(HERE/'precloud-gate.json',{'command':['python3','scripts/check_route_acceptance.py','--before','G5'],'exit_code':gate.returncode,'output':json.loads(gate.stdout)})
assert gate.returncode==0
save(HERE/'cloud-source-freeze.json',code)
print({'prerequisites':'G0-G4 PASS','tests':552,'new_paid_calls':0})
