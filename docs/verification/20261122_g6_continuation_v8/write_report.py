"""Write the preparation report only after all current offline evidence passes."""
import hashlib
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]

def read(name):
    return json.loads((HERE/name).read_text())

test = read('offline-final/result.json')
raw = read('raw-content-review.json')
plan = read('plan-review.json')
bridge = read('source-bridge.json')
compatibility = read('compatibility-review.json')
assert test['success'] and test['run'] == 618 and test['errors'] == test['failures'] == 0
assert test['blocked_socket_attempts'] == test['real_network_calls'] == 0
assert raw['reintegrated_frames'] == 4500 and len(compatibility['fixtures']) == 5
before = json.loads((HERE/'before/acceptance-registry.json').read_text())
checks = []
for stage in before['stages'][:6]:
    hashes = {}
    for record in stage.get('evidence_records', []):
        hashes.update(record.get('code_sha256', {}))
    assert all(hashlib.sha256((ROOT/name).read_bytes()).hexdigest() == digest
               for name,digest in hashes.items())
    checks.append(dict(stage=stage['id'], source_files_unchanged=len(hashes)))
(HERE/'g0-g5-source-review.json').write_text(json.dumps(dict(result='PASS', stages=checks),indent=2)+'\n')
text = f'''# G6 v8 供电修复与原 29 未启动槽续批准备

当前已完成工程修复、精确清单与离线返验。v8 真实推理调用 0；未生成 authorization.json 或 batch-started.json。原 v7 真实批次及两项未决记录已封存，详见 ../20261122_g6_cloud_live_v7/README.md。

## 修复与实际验收

本次仅改 3 个 G6 运行/门禁源文件，另有一个新测试模块及旧隔离测试的供电替身适配。原学习方法、共同控制器、仿真器、指标、反馈及场景保持原字节。原 G0—G5 各验收项的源码摘要逐项不变；265 文件工程快照仍适用。受影响 G6 PASS 证据先失效为 HOLD，返验通过后按当前源码重新登记。

启动前、每槽前、监督等待及 prepared/dispatch_started 的现有实际请求门禁均验证 AC Power 和至少 20% 电量。不可识别状态、查询失败、掉电或储备不足会拒绝继续派发。原休眠时钟、两项 caffeinate 断言及总预算门禁保留。20% 是针对 v7 低电量事件设置的工程储备，没有把它解释为法规或科学安全阈值。

最终完整断网回归 **618/618 通过、0 failure/error/skip、0 真实网络调用**。新增 6 项测试验证低电量、掉电、未知电源信息、查询超时、未启动槽选择和越界拒绝。五臂真实 SDK/HTTP 边界替身共 **4,500 帧** 物理重积分通过；**{raw['raw_response_sha256_verified']:,}** 份响应哈希、1,500 次冻结状态检查、20 条评价反馈 withheld 均复核。五臂数值轨迹和请求数与封存 v7 替身一致；不由此推断云端模型分布等价或科学效果。

此前两次未通过的全量离线返验均保留：offline-attempt1 的 30 个错误来自启动返验时旧 DEV02/DEV03 源码证据尚未一并失效；offline-attempt2 的 4 个错误来自旧网关隔离测试全局 Popen 替身拦截新供电查询。前者补齐证据失效记录，后者仅在网关/嵌入隔离测试提供健康供电替身，新增故障测试仍验证实际供电解析器与门禁。最终返验使用当前测试源码重新完整执行。

## 续批范围与预算

清单 SHA-256：`{plan['plan_sha256']}`。29 槽全部来自封存 v7 的 `NOT_STARTED_BATCH_STOP`；新槽位以 `__v8` 结尾。原始七单位、21 场景上下文和目标/划分/曝光三份输入文件摘要原样保留，新增独立单位 0，原先两个失败/中断槽不重发。任何结果合并均保留各自代码/协议身份和本次只涉及运行门禁的桥接说明。

每槽 600 次、2,000,000 tokens、1,800 秒；本清单总上限 17,400 次、58,000,000 已用与预留 tokens、52,200 秒（14.5 小时），一槽和两个执行进程。加上原 v7 已消耗，上限 19,619 次、64,704,555 tokens、59,978.346 秒，均未超过原 35 槽授权资源包络。

只有在这 29 槽全部技术完成且终点 observed 时，四比较的可用配对数才可能达到 6/7/6/7；这不是实际结果。当前原 v7 只有 1/1/0/1 个完整配对，无法估计单位间 SD。七单位全部保留在分母及缺失区间中，不按结果补样。正式 N 和安全界限仍待解决，DEV04/05/06 HOLD，G6 IN_PROGRESS，G7 未启动，科学 C1—C5 NOT_EVALUATED。

## 下一步

原 v7 规定主机异常终止整批，且授权单次使用；本清单需新的精确哈希授权文件。获批后标准入口会重新验证供电、云端元数据连通性与本机嵌入，再串行执行 29 槽。执行方案与命令见 ../../plans/20261122_g6_continuation_v8/README.md。
'''
(HERE/'README.md').write_text(text)
print(json.dumps(dict(tests=618, slots=29, source_files_changed=len(bridge['changed_files']),
                      physical_frames=4500, real_model_calls=0)))
