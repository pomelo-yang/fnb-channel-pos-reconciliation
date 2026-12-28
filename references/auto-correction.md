# 自动补充与校正协议

核心约束：只补确定性与容差内的项，所有动作留痕可回滚，异常不自动写账。

## 规则层级

| 规则号 | 触发条件 | 处理 |
|---|---|---|
| FILL_FROM_AUTHORITY | 权威源有值、另一侧为空 | 补齐合并记录，记录来源与 HIGH 置信度 |
| CORRECT_WITHIN_TOLERANCE | 两侧均有值、差额 ≤ 容差 | 采用权威源值，记录原值与新值 |
| DERIVE_MISSING_CUSTOMER_PAID | 恒等式断裂且顾客实付为空、平台补贴有值 | 反推顾客实付 = 应收 − 平台补贴 |
| DERIVE_MISSING_PLATFORM_SUBSIDY | 恒等式断裂且平台补贴为空、顾客实付有值 | 反推平台补贴 = 应收 − 顾客实付 |
| DERIVE_TAX | 税金为空且含税规则可推算 | 按应收与税率推算，置信度 MEDIUM |
| SPLIT_BEARER | 红包、节日庆典、代金券、折扣券无显式承担方拆分 | 按 `default_bearer` 拆分，记录规则来源 |
| ALLOCATE_LINES | 订单层金额需落到行项目 | 按行原价占比分摊，尾差计入末行 |

## 审计台账字段

`correction_audit.csv` 每行包含 `order_id、rule_id、field、old_value、new_value、source、confidence、applied、operator、timestamp`。原始输入文件只读，永不覆写，因此可按 `rule_id` 与 `applied=YES` 逐条回滚重算。

## 闭合不变量

1. 每条订单的明细行应收、纯收、净收之和，等于订单层对应金额，误差不超过 1 分。
2. 各渠道汇总等于该渠道订单之和，全渠道汇总等于全部订单之和。
3. 自动补齐不得改变 `item_gross` 的 POS 权威值。
4. 自动推导平台补贴或顾客实付后，恒等式 gap 必须归零，否则升级为 `IDENTITY_BREAK`。
5. 异常台账中的单据仍参与汇总展示，但状态标记 `PENDING_MANUAL`，禁止直接过账。

## 尾差处理

按比例分摊时四舍五入到分，累计尾差落在最后一行，确保闭合。尾差属于数值表示误差，不计为业务差异；若尾差超过 1 分，说明权重或总额异常，须检查行项目原价。
