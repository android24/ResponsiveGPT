"""Review unchanged prerequisites and render the inference-free v9 proposal."""
import hashlib
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]

def read(name):
    return json.loads((HERE/name).read_text())

test = read('offline-final/result.json')
raw = read('raw-content-review.json')
compatibility = read('compatibility-review.json')
plan = read('plan-review.json')
assert test['success'] and test['run'] == 621
assert test['failures'] == test['errors'] == test['skipped'] == test['blocked_socket_attempts'] == 0
assert raw['reintegrated_frames'] == 4500 and raw['withheld_frozen_feedback'] == 20
assert len(compatibility['fixtures']) == 5
before = read('before/acceptance-registry.json')
checks = []
for stage in before['stages'][:6]:
    hashes = {}
    for entry in stage.get('evidence_records', []):
        hashes.update(entry.get('code_sha256', {}))
    assert all(hashlib.sha256((ROOT/name).read_bytes()).hexdigest() == digest
               for name,digest in hashes.items())
    checks.append(dict(stage=stage['id'], source_files_unchanged=len(hashes)))
(HERE/'g0-g5-source-review.json').write_text(json.dumps(dict(result='PASS', stages=checks), indent=2)+'\n')
(HERE/'README.md').write_text(f'''# G6 v9：28未启动槽准备与清理诊断返验

真实推理调用0。新清单未授权、未启动。原v8真实运行因用户确认的供电切换停止，终态与新旧累计账本见../20261123_g6_cloud_live_v8/README.md。

## 实际改动及验证

本次仅两个G6源文件新增封存v8的28未启动槽精确选择及清理错误的PID、进程组ID、errno、strerror记录。原供电策略、学习方法、共同控制器、指标、仿真器和反馈不变。没有把v8无法追溯的PermissionError原因写成已解决。随后进程清单未发现v8遗留自有工作进程。

最终621/621断网回归通过，0 failure/error/skip、0真实网络调用。五臂替身4500物理帧重积分、{raw['raw_response_sha256_verified']}原始响应hash、1500冻结状态核验、20条评价反馈withheld均复核，数值轨迹与封存v8准备证据完全相同。原G0—G5各登记源码摘要逐项未变。

新增3项反例覆盖：仅28未启动槽且累计预算不越界；拒绝重发已中断槽及重排；主机停止且清理EPERM时保存进程身份和错误码、其余槽继续保持未启动。初次全量回归的1个错误保存在offline-attempt1：旧Popen替身缺pid，与新增诊断接口不匹配；补齐该测试的合成pid后完整重跑。没有改生产代码或清单哈希来绕过失败。

## 范围与预算

清单SHA-256：`{plan['plan_sha256']}`。原七目标、21场景上下文、划分与评价输入字节原样保留。28槽从dev-cloud-v7-0002__transparent_update__v9开始，至dev-cloud-v7-0007__full__v9结束。原三个失败/中断槽保留，不新增目标或按结果补样。原七单位保留在分析分母和缺失区间中。

新清单上限16800次、56000000 known+reserved tokens、50400秒（14小时），串行一槽与两个执行进程。加上v7/v8已消耗，总上限19030次、62733946 tokens、58198.679秒，均在原35槽预算内。仅当28槽全部完成且终点observed时，可用配对覆盖最多6/6/6/7；这不是实际结果。

## 当前门禁及下一步

运行仍要求持续交流供电及电量至少20%；供电信息不可读也停止。执行期间断开/切换供电会按原协议结束整批。20%是工程储备，不是法规或实验安全margin。

原v8单次授权已消耗，新清单等待单次精确哈希授权，标准authorize→execute入口执行。已有三项未决调用不重发。DEV01/02/03/07按当前源码工程返验，DEV04/05/06 HOLD，G6 IN_PROGRESS，正式协议未冻结，G7未启动，科学C1—C5 NOT_EVALUATED。
''')
print(json.dumps(dict(tests=621, slots=28, physical_frames=4500, real_model_calls=0)))
