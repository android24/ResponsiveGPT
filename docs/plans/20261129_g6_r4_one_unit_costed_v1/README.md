# R4 第二个开发单位：有预算的五槽草案，不可执行

用户答复：本次新单位的最高云端支出为 **100 美元**；有连续 **150 分钟**的机器可用时段。没有指定日期、开始时间、币种兑换规则或授权实际调用。没有预约。旧请求保持未决，不重发。本单位专用于开发，不是正式 N 或 G7 留出集。

**成本判断。** 公开未折扣价的条件上界 $92.77 低于 $100，差额 $7.23。这个判断只在已核查的限额、费率和计费假设成立时有效。它不构成账户硬止付。尚未验证实际账户费率、税费或其他扣费能否算入这 $100；若不能落实研究者的金额上限，不得派发。[计价依据](../../verification/20261129_g6_r4_spend_decision_v1/README.md)

**样本和比较。** 固定新命名空间、新开发单位 `dev-cloud-r4-0002`。按原先验一次取首个样本，未运行模型或查看表现。与已登记 35 个开发目标/105 个场景以及预留 256 个目标/768 个场景的指纹无重叠。仅使用已封存的排除索引，未读取正式候选的轨迹、目标值或表现。新的目标和三个场景指纹在 [draft.json](draft.json) 的 `development_exposure` 登记，后续新样本排除它们，不得择优替换。本草案不向代理交付独立模拟偏好真值。

**运行条件。** 固定画像、完整历史、透明更新、模式近邻加透明更新、R4 Full 依次运行。每槽 600/300 帧适配与冻结；上限分别为 600 次总尝试、200 万预算 Token、1,800 秒；整批 3,000 次、1,000 万、9,000 秒。未决或失败即停、保留原分母、无结果也不补样。允许的云端模型、方法身份、程序和旧清单来源已在草案内绑定。

**下一步只做离线准入。** 现有 `g6_cloud_contract.validate_plan` 只接受第一 R4 单位和旧种子。不得改名复用旧槽或放松通用校验。先为本草案的唯一身份设计受限入口，并对旧授权复用、改种子、改槽、超过预算、未决重发做负向验证。再核对可执行的金额止付方式、适用费率和账户边界。手续满足后才生成可执行清单，按其新摘要单独请求授权；本草案的摘要不能用于派发。

## 复算

```sh
env PYTHONDONTWRITEBYTECODE=1 /opt/anaconda3/bin/python docs/plans/20261129_g6_r4_one_unit_costed_v1/prepare_draft.py '/Users/gongfujun/Documents/Obsidian Vault/Papers/202606/ResponsiveGPT/docs/plans/20261127_g6_r4_cloud_development_v2/development-plan.json' docs/plans/20261129_g6_r4_one_unit_costed_v1/draft.json
env PYTHONDONTWRITEBYTECODE=1 /opt/anaconda3/bin/python docs/plans/20261129_g6_r4_one_unit_costed_v1/prepare_draft.py '/Users/gongfujun/Documents/Obsidian Vault/Papers/202606/ResponsiveGPT/docs/plans/20261127_g6_r4_cloud_development_v2/development-plan.json' /private/tmp/responsivegpt-g6-r4-spend-draft-20261129-replay.json
cmp docs/plans/20261129_g6_r4_one_unit_costed_v1/draft.json /private/tmp/responsivegpt-g6-r4-spend-draft-20261129-replay.json
```

两次输出逐字节相同。输出采用仅新建模式。未更改生产代码、原 R4 归档或正式协议。
