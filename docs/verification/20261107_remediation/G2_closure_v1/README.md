# G2 可靠性收口验收

G2原五条标准全部PASS，下一阶段为G3/W4；未执行或验收G3。424项离线回归（405保留+19新增）全部通过，0失败/错误/跳过、0真实网络调用。F01/F10/F12/F13/F14/F15/F16/F17先失效后按当前源码重验，仍关闭8/17项；六项架构控制仍0/6，未提前关闭F07/F08等后续集成问题。

新增cache_scope、temporal_inputs、runtime_resources，重放身份responsivegpt_replay_g2_v34。规划外层与模型内部缓存都接收user/protocol/profile/KB/temporal作用域；实际fast builder/service相同prompt在A/B隔离、同身份命中，改变协议/知识/画像正确失效。ContextVar嵌套与异常退出恢复原作用域。内存中的PlanningMemory也绑定同一私有身份，画像/用户/知识/协议/有效临时输入改变后旧结论立即失效。builder缓存改为run/private_cache_v1；所有JSON结果缓存、embedding缓存和知识向量memo共享256项LRU，只淘汰本run派生缓存，原始请求/旧全局缓存不动。旧cache_dir参数保留在兼容入口，当前builder实际路径另存config。

--user_id指定公开受控主体；未指定时按run隔离。有user_id的画像应传匹配主体。--feedback_events_jsonl为版本化事件封装，显式受控来源，要求空旧feedback且关闭legacy learner/triggers；当前只接通时间可见性，不实现新偏好学习。source_frame/source_time与wall arrival分开，未来到达不可见，行为反馈须等结束窗，temporary按[arrival,expiry)处理。推理调用间到达的反馈有有界暂存，送达推理不等于学习消费。实际CLI在5Hz的1.2s到达、2.2s到期时只在源帧6—10提供临时输入，错主体被拒，快/慢/RAG各入口均验证。

四进程完整资源验证：实际CLI、CSV序列适配器、builder、快层、规划、RAG、账本、日志和绘图；仅chat/embedding外部传输使用确定性本地替身。A/B/A/B是两个主体跨四个独立完整run，不是共享多用户学习器。每run10000源帧，5Hz、每episode不超过60秒，快层间隔5源帧、规划间隔10源帧。5Hz表示源时轴，不声称真实推理吞吐或实时控制。数据是编码为现有CSV接口的受控双车合成夹具，不是highD实测研究结果。开始屏障和父进程观测确认四进程同时工作；每run逐一核验10000唯一event/frame、完整CSV/JSON与选择manifest、原始响应SHA-256。

| run | 主体 | 源帧 | 峰值RSS MiB | 首次完整输出 MiB | cache峰值 | history峰值 |
|---|---|---:|---:|---:|---:|---:|
| 0 | A | 10000 | 670.2 | 486.6 | 256 | 64 |
| 1 | B | 10000 | 678.8 | 486.6 | 256 | 64 |
| 2 | A | 10000 | 679.3 | 486.6 | 256 | 64 |
| 3 | B | 10000 | 679.4 | 486.6 | 256 | 64 |

已完成run再次恢复的峰值RSS为935.5 MiB，输出为487.18 MiB。全部首次运行及恢复的最高RSS为935.5 MiB；最终保留目录连同观测与日志也逐run重计，均未超过512 MiB。


以上均低于冻结的每run1024 MiB RSS、512 MiB输出上限；history<=64，组合cache<=256且确实发生淘汰。run 0在响应写入后真实退出进程；控制器先确认无未知/未决请求再恢复，保留原始现场，替身发送数与账本attempt逐项一致。已完成run再次恢复新增0提供商替身调用；该次恢复资源也单独核验。全部结果、PID/argv、并发观测、失败和归档见resource_full4及raw-output-review.json。

账本telemetry不再反复读取大prompt；按持久request-event revision刷新。此优化不改账本本身，不把checkpoint导入作为费用退款。原unknown/reservation、故障恢复、响应严格校验及结果资格回归均保留。

逐条标准的内容结论见G2-criterion-review.json和content-review.json；实际命令见commands.json；源码差异以本轮before快照为基线，见source-identity.json/source-delta.patch。红测、full1兼容错误、full2/full3夹具错误、300帧预检和首轮10000帧结束处理内存超限的失败原样保留。绘图改为必要字段投影；无变化的恢复不复制整份日志，需裁剪时仍先归档原字节。未放宽1GiB或512MiB上限。最终回归和10000帧验证使用相同源码哈希；旧审计/计划/W0/W1/W2/W3逐项hash、原49标准、正式协议和G0/G1记录不变。

工程PASS不证明偏好学习、真实驾驶动作或科学效果。新committer/CAS、临时delta合成、有效快照和执行闭环仍在W4—W6；正式协议/预算未冻结，C1—C5仍NOT_EVALUATED。未启动付费模型、训练、正式矩阵、真人标注或NAS写入。后续修改相关调用链必须失效受影响PASS证据、重验G2并在新目录封存。
