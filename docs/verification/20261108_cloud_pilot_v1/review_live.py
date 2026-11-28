"""Read real provider/trajectory/state evidence; do not infer scientific benefit."""
from pathlib import Path
from collections import Counter
import argparse,gzip,hashlib,json,math,sqlite3
BASE=Path(__file__).resolve().parent;ROOT=BASE.parents[2]
parser=argparse.ArgumentParser();parser.add_argument('--experiment-dir',type=Path,default=BASE)
HERE=parser.parse_args().experiment_dir.resolve()
def save(name,value):(HERE/name).write_text(json.dumps(value,ensure_ascii=False,indent=2)+'\n')
def digest(text):return hashlib.sha256(text.encode()).hexdigest()
def rows(path,query):
    db=sqlite3.connect('file:'+str(path)+'?mode=ro',uri=True);db.row_factory=sqlite3.Row
    try:return [dict(r) for r in db.execute(query)]
    finally:db.close()
plan=json.loads((HERE/'pilot-public-manifest.json').read_text());runlog=json.loads((HERE/'pilot-results.json').read_text())
reports=[];tokens=attempts=0
for run in runlog['slots']:
    slot=run['slot'];root=HERE/'runs'/slot;record={'slot':slot,'exit_code':run['exit_code'],'wall_elapsed_s':run['wall_elapsed_s']}
    request_rows=rows(root/'requests.sqlite','SELECT * FROM attempts') if (root/'requests.sqlite').exists() else []
    contexts=Counter();states=Counter();reported=Counter();usage=Counter();native_text=[];known=reserved=0
    secret_canaries=[str(x) for v in json.loads((HERE/'evaluation-inputs.json').read_text())['targets_by_slot'][slot].values() for x in v.values()]
    for req in request_rows:
        contexts[req['context']]+=1;states[req['state']]+=1;usage[req['usage_status']]+=1
        assert all(v not in req['request'] for v in secret_canaries),'Independent target appeared in model request'
        if req['response'] is not None:
            assert digest(req['response'])==req['response_sha256'];response=json.loads(req['response'])
            if response.get('reported_model'):reported[response['reported_model']]+=1
            if req['context']=='reactive':native_text.append(response['provider_response']['choices'][0]['message']['content'])
        if req['usage_status']=='known':known+=json.loads(req['usage'])['total_tokens']
        else:reserved+=req['reservation']
    assert len(request_rows)<=210 and known+reserved<=500000
    attempts+=len(request_rows);tokens+=known+reserved
    trajectory=[];trace=root/'trajectory.jsonl.gz'
    if trace.exists():
        with gzip.open(trace,'rt') as stream:trajectory=[json.loads(line) for line in stream]
    controls=Counter();executions=Counter();collisions=0;interventions=0;bias=[];previous=None;wall_clocks=[]
    for n,v in enumerate(trajectory):
        assert v['source_frame']==n;x=v['execution'];out=x['outcome'];dr=x['decision_result']
        assert dr['final_accel_mps2']==out['executed_accel_mps2']==x['controller']['final_accel_mps2']
        if previous:assert previous['after']==out['before']
        previous=out;executions[dr['execution_status']]+=1;collisions+=out['collision'];interventions+=bool(x['controller']['intervention_reasons'])
        if x['is_decision_tick']:controls[dr['native_status']]+=1;bias.append(x['bias_mps2'])
        view=x['contract_outcome'];a=view['before']['clock']['wall_arrival_s'];b=view['after']['clock']['wall_arrival_s'];assert a<=b
        wall_clocks.append([a,b])
    profiles=rows(root/'preferences.sqlite','SELECT user_id,version,body,content_hash FROM profiles') if (root/'preferences.sqlite').exists() else []
    feedback=rows(root/'preferences.sqlite','SELECT status,count(*) AS n FROM feedback GROUP BY status') if profiles else []
    summary=run.get('summary',{})
    if summary:
        assert not summary['claim_supported'] and summary['formal_result_eligibility']=='PILOT_ONLY'
        assert summary['cost']['known_tokens']==known and summary['cost']['reserved_tokens']==reserved
    slow=rows(root/'slow.sqlite','SELECT kind,status,count(*) AS n FROM tasks GROUP BY kind,status') if (root/'slow.sqlite').exists() else []
    record.update(source_frames=len(trajectory),native_controls=dict(controls),execution_status=dict(executions),collisions=collisions,
        intervened_frames=interventions,bias_range=[min(bias),max(bias)] if bias else None,
        request_contexts=dict(contexts),request_states=dict(states),provider_reported_models=dict(reported),usage_status=dict(usage),
        known_tokens=known,reserved_tokens=reserved,requests=len(request_rows),profiles=profiles,feedback_statuses=feedback,slow_task_statuses=slow,
        independent_windows=summary.get('declared_preference_windows'),technical_complete=summary.get('technical_complete',False),
        evaluation_valid=summary.get('evaluation_valid',False),resource_peaks={k:run[k] for k in ['combined_rss_peak_bytes','output_peak_bytes']})
    reports.append(record)
assert attempts<=420 and tokens<=1000000
# Credentials are never part of request/response payloads or saved settings.
import sys
sys.path[:0]=[str(ROOT/'src')]
from responsivegpt.infrastructure.account_config import load_private_env
key=load_private_env().get('JIEKOU_API_KEY')
if key:
    for p in (HERE/'runs').rglob('*'):
        if p.is_file():assert key.encode() not in p.read_bytes(),'Credential found in raw experiment output'
complete=len(reports)==2 and all(v['technical_complete'] for v in reports)
record={'result':'REVIEWED','planned_slots':2,'completed_slots':sum(v['technical_complete'] for v in reports),
    'SIM_06_candidate':'PASS' if complete else 'HOLD','real_cloud_integration':True,'claim_supported':False,
    'aggregate_attempts':attempts,'aggregate_known_plus_reserved_tokens':tokens,'secret_values_saved':False,'independent_targets_in_requests':False,
    'runs':reports,'scope':'Integration pilot only; two development-exposed controlled episodes, no effect estimate or formal safety guarantee.'}
save('live-content-review.json',record)
lines=['# 真实云端集成 pilot 结果','',f'计划2个episode，技术完成{record["completed_slots"]}/2；真实调用使用已有{plan["binding"]["chat_model"]}与实际本机embedding。',
    '',f'累计推理attempt {attempts}；已知用量与保守reservation合计 {tokens} token（不是美元账单）。无自动重试或模型fallback。','',
    '| run | 源帧 | 原生控制状态 | 碰撞 | 约束干预帧 | 云端报告模型 | 已知token | 保留token | wall秒 |',
    '|---|---:|---|---:|---:|---|---:|---:|---:|']
for r in reports:lines.append(f'| {r["slot"]} | {r["source_frames"]} | {r["native_controls"]} | {r["collisions"]} | {r["intervened_frames"]} | {r["provider_reported_models"]} | {r["known_tokens"]} | {r["reserved_tokens"]} | {r["wall_elapsed_s"]:.1f} |')
lines+=['','源时间在IO等待期间暂停，wall时间不能解释为实时控制能力。独立目标、评分和受控反馈不是真人反馈或模型自评分。所有无效/held/过期/删失和中断保留。','',
    '这两例只为后续开发验证接口、费用、语言输出遵约与状态更新链路。C1—C5仍未评价；不能据此声称方法优越、安全非劣或结构化机制有效。后续G6应先完成匹配对照、开发样本与规模评估，再冻结效应阈值、安全margin和正式留出。']
(HERE/'RESULTS.md').write_text('\n'.join(lines)+'\n')
print(json.dumps({'review':'COMPLETE','completed_slots':record['completed_slots'],'attempts':attempts,'known_plus_reserved_tokens':tokens,'SIM_06_candidate':record['SIM_06_candidate'],'scientific_claim_supported':False}))
