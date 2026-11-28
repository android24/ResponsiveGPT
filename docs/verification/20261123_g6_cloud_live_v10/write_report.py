"""Write only reconciled actual coverage, resource totals and conditional variance."""
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent

def read(name):
    return json.loads((HERE/name).read_text())

live = read('live-content-review.json')
cum = read('cumulative-content-review.json')
variance = read('variance-review.json')
owner = read('raw/batch-started.json')
start = datetime.fromtimestamp(owner['started_epoch_s'],timezone(timedelta(hours=8)))
end = start + timedelta(seconds=live['elapsed_seconds'])
totals = live['totals']
table = ['| 单位 | 方法 | v10终态 | 帧 | 冻结终点 |','| --- | --- | --- | ---: | --- |']
for record in live['records']:
    trace = record.get('trajectory',{})
    table.append(f"| {record['unit_id']} | `{record['arm']}` | {record['batch_status']} | {trace.get('frames',0)} | {trace.get('frozen',{}).get('status','缺失')} |")
statistics = ['| 对照 | 实际完整观察配对 | 样本SD | 条件同时SD上界 | 条件精度N |',
              '| --- | ---: | ---: | ---: | ---: |']
def number(value):
    return f'{value:.6f}' if value is not None else '无法计算'
for arm, row in variance['comparisons'].items():
    statistics.append(f"| `{arm}` | {row['observed_complete_pairs']}/7 | {number(row['reference_sample_sd'])} | {number(row['conditional_simultaneous_95_sd_upper'])} | {row['complete_pair_conditional_precision_n']} |")
text = [
    '# G6 v10 原27未启动槽真实续批与累计开发复核','',
    f'实际开始 {start.isoformat()}，结束 {end.isoformat()}。当前批次终态：{live["statuses"]}。'
    f'原七单位35逻辑槽累计终态：{cum["statuses"]}。所有实际槽ID及v7/v8/v9/v10身份分列保存。','',
    f'v10实际执行{totals.get("executed_frames",0)}物理帧，{totals.get("attempts",0)}次尝试（云端{totals.get("chat_attempts",0)}、本机{totals.get("local_attempts",0)}）；'
    f'{totals.get("known_total_tokens",0)}已知tokens、{totals.get("reserved_tokens",0)}预留tokens、{live["elapsed_seconds"]:.3f}秒。'
    f'未决记录{totals.get("unresolved_requests",0)}项；原始响应哈希、物理重积分及冻结状态由review_live.py和reconcile_v10.py逐项复核。','',
    f'累计{cum["totals"].get("attempts",0)}次尝试、{cum["totals"].get("known_total_tokens",0)}已知tokens、'
    f'{cum["totals"].get("reserved_tokens",0)}预留tokens、{cum["elapsed_seconds"]:.3f}秒；保留全部历史未决与缺失。'
    '原累计上限21000次、70000000 known+reserved tokens、63000秒。','',
    '## 实际v10覆盖','',*table,'',
    '## 原七单位方差与缺失','',
    '差值为Full减对照。下表只给技术完成且冻结终点observed的配对参考统计；原七单位都保留识别区间，未按结果补样。'
    '条件SD上界采用独立单位、近似正态假设及四比较同时校正；条件精度N不是正式N。'
    '代码变化限G6供电/授权/入口、有界进程组收尾和诊断，原方法与指标源码及输入字节桥接另有封存证据；未将历史版本改名为v9。','',
    *statistics,'',
    f'五臂技术完整单位：{cum["method_equivalent_five_arm_units"]}。正式N：待定。'
    '安全margin尚无可直接迁移的权威数值依据，正式协议未冻结。G6 IN_PROGRESS，DEV04/05/06 HOLD，G7未启动，科学C1—C5 NOT_EVALUATED。','']
(HERE/'README.md').write_text('\n'.join(text))
print(json.dumps(dict(v10=live['statuses'],cumulative=cum['statuses'],complete_five_arm_units=cum['method_equivalent_five_arm_units'])))
