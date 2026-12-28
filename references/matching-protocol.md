# 三级匹配协议与异常门禁

## 匹配层级

| 层级 | 条件 | 置信度 | 适用 |
|---|---|---|---|
| L1_EXTERNAL_ID | 渠道 `order_id` 等于 POS `external_order_id` | HIGH | 绝大多数平台单，优先使用 |
| L2_COMPOSITE | 同 `store_id`、同 `channel`、`trade_time` 在 `match_time_window_seconds` 内、可比应收在容差内、`phone_tail` 一致时优先 | MEDIUM | POS 未写外部单号、渠道单号格式变更 |
| 未匹配 | 以上均不成立 | 无 | 进入单边单台账 |

L2 只做一对一消费，已匹配的 POS 单不会重复占用。跨日单与时间窗冲突时，优先扩大窗口复核，再考虑手工映射，不放宽金额容差。

## 字段权威源

| 字段 | 权威源 | 理由 |
|---|---|---|
| 菜品原价、会员积分、会员折扣 | POS | 商品与会员体系由门店系统产生 |
| 顾客实付、平台补贴、平台优惠、平台服务费 | 渠道 | 结算与补贴由平台记账 |
| 取现手续费、其他平台扣款、结算单金额 | 结算单或资金流水 | 以对账单为准 |
| 税金 | 规则推算并比对票面 | 税率配置与价税分离口径 |

权威源字段在另一侧缺失时做确定性补齐；两侧都有且差异在容差内时采用权威源并记录原值；超容差时保留权威源值并生成 `FIELD_CONFLICT`，等待人工复核。

## 异常代码

| 代码 | 严重度 | 含义 | 人工动作 |
|---|---|---|---|
| UNMATCHED_CHANNEL | HIGH | 渠道有单、POS 无单 | 查漏单、跨日单、手工补录 |
| UNMATCHED_POS | MEDIUM | POS 有单、渠道无单 | 查堂食现金单或渠道漏传 |
| IDENTITY_BREAK | HIGH | 商品侧与支付侧恒等式断裂 | 核对承担方拆分与补贴字段 |
| FIELD_CONFLICT | HIGH | 同字段两侧差异超容差 | 按权威源复核原始单据 |
| AMOUNT_DIFF_OVER_TOLERANCE | HIGH | 可比应收差异超容差 | 逐项核对优惠与价外费 |
| TAX_CONFLICT | MEDIUM | 票面税金与规则推算不一致 | 核对税率与价税分离 |
| SETTLEMENT_DIFF / CASHFLOW_DIFF | HIGH | 计算净收与结算单或到账不一致 | 核查服务费、手续费、提现批次 |
| NEGATIVE_NET_RECEIPT | HIGH | 净收为负 | 核对过度扣费或退款冲减 |
| REFUND_ORDER | HIGH | 退款或冲正单 | 单独走红冲流程，不并入正向销售 |

所有异常默认状态 `PENDING_MANUAL`，不得在自动流程中写账或抹平。重复订单检测按 `order_id` 与渠道组合进行，重复时标记 `DUPLICATE_ORDER`。
