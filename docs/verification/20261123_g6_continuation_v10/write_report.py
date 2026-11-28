"""Render reconciled engineering proof and preserve prior supervisor failure."""
import hashlib
import json
from pathlib import Path

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[2]
def read(name):return json.loads((HERE/name).read_text())

test=read('offline-final/result.json')
raw=read('raw-content-review.json')
compatibility=read('compatibility-review.json')
native=read('native-group-exit-review.json')
plan=read('plan-review.json')
assert test['success'] and test['run']==628
assert test['failures']==test['errors']==test['skipped']==test['blocked_socket_attempts']==0
assert raw['reintegrated_frames']==4500 and raw['withheld_frozen_feedback']==20
assert len(compatibility['fixtures'])==5 and len(native['records'])==2
before=read('before/acceptance-registry.json')
checks=[]
for stage in before['stages'][:6]:
    hashes={}
    for row in stage.get('evidence_records',[]):hashes.update(row.get('code_sha256',{}))
    assert all(hashlib.sha256((ROOT/name).read_bytes()).hexdigest()==digest for name,digest in hashes.items())
    checks.append(dict(stage=stage['id'],source_files_unchanged=len(hashes)))
(HERE/'g0-g5-source-review.json').write_text(json.dumps(dict(result='PASS',stages=checks),indent=2)+'\n')
(HERE/'README.md').write_text(f'''# G6 v10 进程组收尾修复与27未启动槽准备

当前真实推理调用0，清单尚未授权或启动。原v9首槽runner完成900帧/300冻结评价、456请求全部有响应，无新增云端未决；父监督收尾EPERM使整批停止，原终态和27未启动槽保存在../20261123_g6_cloud_live_v9/README.md，没有改写历史标签。

## 根因证据与修复边界

本机已复现Z-only进程组的killpg(group,0)返回EPERM，waitpid回收后为ESRCH。Apple XNU killpg1过滤SZOMB并在无可发信号成员时返回EPERM：[官方源码](https://github.com/apple-oss-distributions/xnu/blob/main/bsd/kern/kern_sig.c#L1612-L1621)。原错误瞬间未保存成员清单，退出尾声竞态为与源码及本机复现一致的解释，不把所有EPERM解释为僵尸。

修复增加最多2秒的组退出等待，只有后续ESRCH才能确认消失；持续EPERM或实际组残留仍停批。TERM/KILL遇到退出竞态也需验证消失，不吞掉真实权限拒绝。子进程实际退出码和失败阶段一并保存，避免成功退出码被监督错误覆盖。原持续AC/至少20%电量策略保留。两个G6源文件改动，学习方法、共同控制器、指标、仿真器、目标、反馈和模型参数均未变。

## 实际验收

628/628断网测试通过，0 failure/error/skip、0真实网络调用。新增7项反例覆盖：瞬时EPERM后确证组消失；持续权限拒绝和真实存活不被当作退出；真实信号拒绝继续报错；KILL遇到Z组须等待证实；父监督失败保留子进程退出码0与失败阶段；仅27未启动槽和累计预算；禁止重发原900帧槽。

本机原生脚本顺序验证两组真实Z进程，在父进程延迟回收后约{native['records'][0]['elapsed_seconds']:.3f}秒和{native['records'][1]['elapsed_seconds']:.3f}秒通过退出核验，未调用模型或网络。每次父进程均回收自己的子进程，记录在native-group-exit-review.json。

五臂SDK/HTTP边界替身4500物理帧重积分、{raw['raw_response_sha256_verified']}原始响应hash、1500冻结状态核验、20条评价反馈withheld均复核。五臂数值轨迹与封存v9准备证据一致；保留其中部分识别终点，不由替身推断真实语言效果。原G0—G5各登记源码摘要逐项未变。

## 精确清单、预算与资格

清单SHA-256：`{plan['plan_sha256']}`，仅原27个NOT_STARTED_BATCH_STOP槽，新ID以__v10结尾。原七单位及21场景上下文、划分、目标、曝光输入字节不变，新增目标0。原首槽900帧不重跑，原三个未决请求不重发。

本清单上限16200次尝试、54000000 known+reserved tokens、48600秒（13.5小时）；串行一槽、两个执行进程。累计最高18886次、61903717 tokens、57768.121秒，仍在原21000次/70000000 tokens/63000秒预算内。原四个监督失败/中断槽保持原标签，七单位保留在分母及缺失区间。保守口径配对最多6/6/5/7只是假设全部新槽完成且observed后的上限，不是实际结果。

DEV01/02/03/07按当前源码工程返验；DEV04/05/06 HOLD，G6 IN_PROGRESS，正式N和安全margin待定，正式协议未冻结，G7未启动，C1—C5 NOT_EVALUATED。原v9单次授权已消耗，本清单等待新的精确哈希授权，之后由标准authorize→execute入口执行。
''')
print(json.dumps(dict(tests=628,native_groups=2,slots=27,physical_frames=4500,real_model_calls=0)))
