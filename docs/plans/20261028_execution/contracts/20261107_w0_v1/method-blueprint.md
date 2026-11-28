# 方法蓝图与因果职责

输入是当前单车道交通观测、不可变有效快照、公共支持证据和已到达的受控反馈；输出是当前动作提案/最终执行值与经验证的状态更新。隐藏模拟目标只属于反馈器/评价器。系统不训练模型。

```
RunIdentity/SelectionManifest
  -> current observation -> declared risk/feasible set
  -> effective user snapshot -> fast proposal -> fixed controller -> common check -> env.step
                                                       -> immutable decision/outcome
decision + arrived feedback -> slow evidence proposal -> deterministic validator
  -> single transactional committer -> next snapshot
requests -> durable attempt/reservation/response ledger (separate from business rollback)
```

风险模型只决定可行性/局部对比，不直接写长期偏好；快层只提当前动作；慢风险规划只能给短建议；慢偏好提案须引用反馈且通过相同提交器；RAG是固定支持不是独立创新对象。没有因果职责的额外反思/训练模块不启用。

可选方案处理：直接触发更新是待修错误，不作强基线；纯单反馈有界更新保留为透明对照；所有高风险禁学会丢掉明确偏好，拒绝采用；增量场景偏移仅作显式临时状态，不偷偷覆盖基础。选择有界pending共识是可证伪候选，不宣称最优。

实际已有入口与拟接入模块分开列在enabled-call-chain.json；当前业务源码不符合本合同，W0不声称已接通。方法细节见method-spec-frozen.md，接口见schemas，风险/评价边界分别见对应契约。
