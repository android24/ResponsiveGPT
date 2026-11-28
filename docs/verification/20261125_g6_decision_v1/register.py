"""Register a real G6 no-go decision without changing acceptance standards."""
from copy import deepcopy
from datetime import datetime,timedelta,timezone
import hashlib,json
from pathlib import Path
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[2]
BASE=ROOT/'docs/plans/20261028_execution';PLAN=ROOT/'docs/plans/20261125_g6_decision_v1'
def read(p):return json.loads(p.read_text())
def ref(p):return dict(path=str(p.relative_to(ROOT)),sha256=hashlib.sha256(p.read_bytes()).hexdigest())

path=BASE/'acceptance-registry.json';registry=read(path);before=read(HERE/'before/acceptance-registry.json')
assert registry['stages'][:6]==before['stages'][:6] and registry['stages'][7:]==before['stages'][7:]
assert registry['scientific_claims']==before['scientific_claims']
for name in ('acceptance-criteria.csv','protocol-freeze.json'):assert (BASE/name).read_bytes()==(HERE/'before'/name).read_bytes()
g6=registry['stages'][6];assert g6['status']=='IN_PROGRESS'
assert g6['pending_cloud_development']==before['stages'][6]['pending_cloud_development']
now=datetime.now(timezone(timedelta(hours=8))).isoformat()
seal=HERE/'manifest.json'
if not seal.exists():
    assert read(HERE/'verification.json')['status']=='PASS_DEVELOPMENT_DECISION_GUARDS'
    assert read(HERE/'reproducibility-review.json')['status']=='IDENTICAL_OFFLINE_RECOMPUTATION'
    assert 'current_development_decision' not in g6
    g6['evidence_history'].append(dict(archived_at=now,reason='v11 post-development decision review; prior G6 record values preserved',
        evidence_records=deepcopy(g6['evidence_records'])))
    artifacts=[ref(HERE/name) for name in ('README.md','analysis.json','feedback-chain-diagnostic.json',
        'safety-frame-audit.json','source-review.json','holdout-integrity.json','verification.json',
        'reproducibility-review.json','phase7-validation.md','commands.jsonl')]
    artifacts.extend(ref(PLAN/name) for name in ('README.md','development-decision.json','protocol-draft-v3.json'))
    notes={
      'DEV-04':'HOLD. Candidate delta 0.035 and four-comparison/eight-bound family retained. Draft v3 consistently uses paired p10-p01 safety difference with alpha/16 internal tails; no positive simulator margin justified, zero margin only a non-adopted policy candidate. Three actual model hard-violation frames retained separately from zero observed collisions.',
      'DEV-05':'HOLD. Full original seven-unit cohort retained; complete pairs 4/3/2/5, all preference identification intervals cross zero. Conditional SD-upper precision sizes 26/1864/137196/696 are sensitivities only, not unconditional formal N or authorization. Current evidence NO_GO formal execution.',
      'DEV-06':'HOLD. Non-executable v3 draft updates actual same-version evidence, source/model identity and recorded exposure 24 targets/65 contexts with no candidate overlap. Active freeze unchanged; no formal N, config/run manifest or new call authorization. 259 pool members verified unchanged.',
      'DEV-07':'PASS for engineering development and go/no-go recording only. All 35 original statuses retained; 8848 historical members and 24510 physical frames audited. Current method is NO_GO to formal testing on this evidence. 49 feedback chains reproduce current gate; 3/6 complete Full runs had no persistent update, all six retained following margin. Next work is versioned identifiability/window design review, not an unrecorded parameter adjustment.'}
    for row in g6['evidence_records']:
        cid=row['criterion_id']
        if cid not in notes:continue
        row['artifacts'].extend(artifacts)
        row.update(assessed_at=now,reviewed_by='Codex sealed-development recomputation, raw feedback/safety and non-executable protocol consistency review',notes=notes[cid])
        assert row['result']==('PASS' if cid=='DEV-07' else 'HOLD')
    g6['current_development_decision']=dict(status='NO_GO_FORMAL_CURRENT_EVIDENCE',
        decision=ref(PLAN/'development-decision.json'),protocol_draft=ref(PLAN/'protocol-draft-v3.json'),
        plan=ref(PLAN/'README.md'),analysis=ref(HERE/'analysis.json'),formal_N=None,
        formal_protocol_frozen=False,new_model_calls=0,source_changes=0,
        next_work_package='R1 versioned feedback identifiability and behavior-window design review')
    with (BASE/'README.md').open('a') as stream:
        stream.write('\n2026-11-25 G6 [开发去留与正式可行性评审](../../verification/20261125_g6_decision_v1/README.md)：35槽及8848封存成员复核，49反馈和24510物理帧复算；当前证据NO_GO进入正式实验。6个完整Full中3个无持久更新，25条零即时动作差与门控一致；保留3个模型硬违例。新[v3非执行草案及R1—R4工作包](../20261125_g6_decision_v1/README.md)已准备，活动冻结不变，新增模型调用0。DEV04/05/06继续HOLD。\n')
    with (BASE/'execution-log.md').open('a') as stream:
        stream.write('\n2026-11-25 G6开发决策：NO_GO_FORMAL_CURRENT_EVIDENCE。35槽、七单位全部保留；24510物理帧、49反馈、8848历史成员核验，4关键输出二次复算hash相同。候选delta=.035和主比较不变；v3统一配对安全风险差与当前曝光24/65，不选择正margin、不填正式N、不生成正式run ID。当前源码222文件未改，既有门禁不越级。下一项R1反馈可辨识性与行为窗口版本化设计审查。新增模型调用0。\n')
else:
    item=ref(seal);assert 'evidence_manifest' not in g6['current_development_decision']
    g6['current_development_decision']['evidence_manifest']=item
    g6['current_development_decision']['plan_manifest']=ref(PLAN/'manifest.json')
    g6['development_evidence_bundles'].append(dict(**item,members=read(seal)['file_count'],scope='G6 current-evidence no-go, 35-slot raw feedback/safety diagnostics and non-executable v3 protocol consistency'))
    for row in g6['evidence_records']:
        if row['criterion_id'] in ('DEV-04','DEV-05','DEV-06','DEV-07'):row['artifacts'].append(item)
    with (BASE/'execution-log.md').open('a') as stream:
        stream.write('\nG6开发去留评审已封存：'+item['path']+'，SHA-256 '+item['sha256']+'。旧计划、旧封存、活动freeze及正式科学状态保持原样。\n')
registry['updated_at']=now;path.write_text(json.dumps(registry,ensure_ascii=False,indent=2)+'\n')
print(json.dumps(dict(G6=g6['status'],decision=g6['current_development_decision']['status'],sealed=seal.exists(),new_model_calls=0)))
