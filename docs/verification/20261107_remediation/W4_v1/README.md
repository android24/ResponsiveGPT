# W4 / G3 偏好与反馈状态机验收

G3原七条标准全部PASS，受影响G2原五条已返验PASS。最终463项离线回归（424原测试逐方法/断言保留+39新增）0失败/错误/跳过、0真实网络。新关闭F02/F06，并重验原八项，累计10/17；F03/F05/F11仅局部通过，七项缺陷及六项架构控制仍未终验。下一项G4/W5，未实施或验收G4。

接口与调用图见 [当前偏好契约](../../../plans/20261028_execution/preference-contract.md)。新增类型、唯一SQLite提交器、临时意图、不可变快照、真实快/慢/RAG应用入口及外部先评分后反馈协调器。旧service推理不再重置driver_type或保存画像，风险/裸字符串/模型tuning无写权限；合法事件仍可通过提交器更新并进入实际提示及建议。旧JSON只读迁移/新路径导出，新数据库为单一权威。兼容的旧learner工具不再接入推理写状态链。

实读原始证据：相反跟车反馈只改2.0→1.9/2.1，快/慢prompt和检索查询包含相同user/version/effective hash；临时值在到达前和到期时均恢复2.0，永久hash/version不变。六个真实进程退出断点只留下完整旧版或新版；重启后各只消费一次。两个实际进程同源版本仅一个提交，另一个stale_proposal。只读DB/JSON/用户记忆及实际冻结CLI/session没有学习写入。在线入口实际调用外部评分器，先fsync评分证据，再摄取反馈；回放不重复评分或学习，模型请求不含隐藏目标。

| 离线压力批次 | 并发 | 每run范围 | 最高RSS MiB | 最高输出 MiB |
|---|---:|---|---:|---:|
| 完整旧重放调用链返验，含完成后再恢复 | 4 | 10000源帧，A/B/A/B，真实CSV/快慢/RAG/账本/日志/绘图 | 935.7 | 487.46 |
| 新G3状态/会话入口补充压力 | 4 | 每store两主体轮流，10000源观测、2000总决策tick | 95.8 | 74.98 |

两批均在1024 MiB RSS/512 MiB输出界内；组合cache<=256，主runner历史<=64，反馈pending每维<=32。第二批是状态/调用接线压力，包含每主体1000次决策及100条受控反馈；不声称双主体同步驾驶或实际实时吞吐。外部传输均确定性替身，socket禁止。完整runner在响应落盘后真实退出并安全恢复，完成run再次恢复新增0发送；逐请求体hash和响应hash与账本核对，CSV/JSON逐源帧全集复核。

源码边界透明区分：成功G2批次保留其当时234文件源码；之后发现在线重启默认参数会丢失协议门禁，已在StateStore/PreferenceCommitter中持久绑定协议和更新规则，增加一个新测试文件。G2完整调用链的116个静态传递导入文件与最终源码逐hash一致，这两处G3修改均不在该链中；见G2-dependency-scope.json。旧完整run不再用新全源码恢复，不改其身份或历史结果。最终463回归、重跑的新状态压力和六方向用例均使用完整最终235文件源码。旧状态压力仅作为intermediate归档，未冒充新实现。

失败保留：focused1暴露SQL占位符数目错误；full1新增冻结CLI夹具缺identity-aligned census；均修复且没有改旧断言。第一轮长runner的四路初始运行均完成，但验证期间新增在线模块使完成后恢复拒绝源码身份漂移，整轮记FAIL，不计PASS。全部原字节、初始232文件源码及失败记录压缩封存于replay_failed_identity_v1，成员逐一SHA-256核验；随后冻结当时234文件重放源码重跑成功。后续G3协议绑定问题有before/final反例和单独返验，不改旧run的身份或结果。既有G2/W0—W3/审计/计划封存内容未改。

actual命令见commands.json/control-commands.json，源码身份和相对本轮before的差异见source-identity.json/source-delta.patch，旧测试保留见test-retention.json，内容结论及原始实读见content-review.json/raw-output-review.json。临时执行根到保留根的原字节迁移映射见relocation-verification.json；原绝对路径不改写。首轮基线见证遗漏了只读prompt JSON依赖，后从已封存G2快照按原hash补齐并单独记录；原F02在before复现、after变为零save。

本轮工程PASS不证明偏好机制的科学收益。透明提案适配器不是LLM偏好推理；局部控制对比需W5可信重算，真实控制器/动作执行在W6。旧CLI的--use_profile_learner参数不能冒充新方法已接通；使用当前PreferenceSession与类型化提交入口。正式协议/预算仍未冻结，完整候选方法及控制器implemented仍false，C1—C5仍NOT_EVALUATED。没有真实API/付费/训练/正式实验/真人标注/NAS写入。
