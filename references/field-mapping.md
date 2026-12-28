# 字段字典与数据接入

所有 CSV 使用 UTF-8 编码（支持 UTF-8 BOM）。表头支持英文规范键与常见中文别名。空白金额按 0 处理，带 `¥` 与千分位逗号的值可解析。

## 公共字段

| 字段 | 中文别名 | 说明 |
|---|---|---|
| channel | 渠道、销售渠道、平台 | 美团外卖、饿了么、抖音团购、小程序、堂食等 |
| store_id / store_name | 门店编码、门店名称 | 门店唯一标识与名称 |
| order_id | 平台订单号、渠道订单号、订单号 | 渠道侧订单号 |
| pos_order_id | POS订单号、POS单号 | POS 侧订单号 |
| external_order_id | 外部订单号、POS关联单号 | POS 中记录的渠道单号，用于 L1 匹配 |
| trade_time | 下单时间、交易时间 | 支持 `YYYY-MM-DD HH:MM:SS` 等常见格式 |
| settlement_method | 结算方式、支付方式 | 平台月结、即时提现、自有渠道、扫码收款等 |
| phone_tail | 手机号后四位、手机尾号 | L2 复合匹配辅助键 |
| order_type | 订单类型、单据类型 | 含 refund、退款、冲正时进入退款门禁 |

## 金额字段

| 字段 | 中文别名 | 角色 |
|---|---|---|
| item_gross | 菜品原价 | 商品，POS 权威 |
| packaging_fee | 包装费 | 价外费 |
| delivery_fee | 配送费 | 价外费，默认在纯收层剔除代收代付部分 |
| freight_fee | 运费 | 价外费，默认在纯收层剔除代收代付部分 |
| customer_paid | 顾客实付 | 支付，渠道权威 |
| platform_subsidy | 平台补贴 | 平台承担对价，渠道权威 |
| merchant_promo | 商家优惠 | 商家承担折扣 |
| red_packet | 红包 | 可拆分，支持 `red_packet_merchant` / `red_packet_platform` |
| festival_activity | 节日庆典活动 | 可拆分，支持 `festival_merchant` / `festival_platform` |
| voucher | 代金券 | 可拆分，支持 `voucher_merchant` / `voucher_platform` |
| discount_coupon | 折扣券 | 可拆分，支持 `discount_coupon_merchant` / `discount_coupon_platform` |
| member_points | 会员积分抵扣 | 商家承担，POS 权威 |
| member_discount | 会员折扣 | 商家承担，POS 权威 |
| tax_amount | 税金 | 含税模式下由应收与税率推算并比对 |
| platform_service_fee | 平台服务费 | 平台扣费 |
| withdrawal_fee | 取现手续费 | 平台扣费 |
| other_deduction | 其他平台扣款 | 平台扣费 |
| settle_amount | 结算单金额 | 结算层比对，来自结算单 CSV |
| bank_amount | 到账金额 | 资金层比对，来自资金流水 CSV |

## 行项目 CSV

渠道明细 `channel_items_template.csv` 与 POS 明细 `pos_items_template.csv` 均使用 `order_id` 或 `pos_order_id`、`line_id`、`sku_id`、`sku_name`、`qty`、`unit_price`、`line_gross`。引擎优先按 POS 明细行生成逐条对账；POS 明细缺失时用渠道明细，两者都缺失时生成「未拆分明细」占位行并留痕。

## 规则配置

`settlement_rules_template.json` 关键键：
- `tolerance_amount` 默认 `0.02` 元。
- `match_time_window_seconds` 默认 `180` 秒。
- `tax_rate` 默认 `0.06`，`tax_inclusive` 默认 `true`。
- `passthrough_extras` 默认 `["delivery_fee", "freight_fee"]`，可删去以把配送费计入纯收。
- `default_bearer` 对每个可拆分字段取 `merchant`、`platform` 或 0 到 1 的平台承担比例。
- `subsidy_direction` 默认 `add`；外卖 POS 结账单按 `deduct` 配置，见 `accounting-identity.md`。

## POS 结账单「结算信息」解析示例

脱敏示范数据 `assets/demo/demo_source_anon.csv` 保留真实报表结构中的平台结算片段，例如：

`美团外卖补贴2.20，美团外卖服务费5.54，美团外卖商家优惠17.20，美团外卖21.96`

对应解析为 `platform_subsidy=2.20`、`platform_service_fee=5.54`、`merchant_promo=17.20`、`settle_amount=21.96`，`item_gross=46.90`。部分导出使用英文逗号、个别结算金额为负（退款冲正），解析器需同时兼容 `，` 与 `,` 及负号。品牌、门店、操作人、客位、菜品与原单号在示范数据中已全部移除。
