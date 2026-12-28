---
name: fnb-channel-pos-reconciliation
slug: fnb-channel-pos-reconciliation
displayName: 餐饮多渠道订单与POS财务对账
description: 把外卖平台、团购、小程序等各销售渠道的订单明细与汇总，逐单逐条匹配门店 POS 销售记录，输出应收、纯收、净收以及对账差异台账。覆盖结算方式、红包、商家优惠、平台补贴、平台服务费、取现手续费、节日庆典活动、会员积分、会员折扣、代金券、折扣券、包装费、配送费、运费、税金等字段，内置承担方拆分、三级匹配、确定性自动补充与校正留痕、人工门禁，并可导出 PDF、Word、PPT、HTML 报告。触发词：财务对账、渠道对账、POS 对账、订单核对、应收实收匹配、纯收净收、平台结算核对、平台补贴核算、服务费核对、差异台账、把订单做成对账报告。
summary: 多渠道订单明细与汇总逐单逐条对齐 POS｜应收、纯收、净收三层恒等式｜承担方自动拆分与尾差分摊｜确定性补充校正加审计留痕｜异常人工门禁与四格式报告
version: 1.0.0
author: WorkBuddy 用户
license: MIT
agent_created: true
tags: [财务对账, 餐饮, 门店经营, 渠道对账, POS对账, 应收实收, 平台补贴, 结算核对, 审计留痕, 商业运营, 报告导出, PDF, Word, PPT, HTML]
---

# 餐饮多渠道订单与 POS 财务对账

把各销售渠道的订单明细与汇总，逐单、逐条记录与门店 POS 销售单据对应，完成应收与实收（纯收、净收）匹配，并给出可回溯的自动补充或校正协议。

## 核心三层口径

| 层级 | 恒等式 | 财务含义 |
|---|---|---|
| 应收 | 菜品原价 + 包装/配送/运费 − 商家承担优惠 = 顾客实付 + 平台补贴 | 含税销售对价，与收入报送口径一致 |
| 纯收 | 应收 − 平台代收代付且不属于商家的价外费 | 商家结算基数，未扣平台服务费与手续费 |
| 净收 | 纯收 − 平台服务费 − 取现手续费 − 其他平台扣款 | 实际可提现或到账金额 |

商家承担优惠包括商家优惠、商家红包、商家庆典让利、会员积分、会员折扣、商家券、商家折扣券。平台承担补贴包括平台补贴、平台红包、平台庆典补贴、平台券。承担方按 explicit split 列或规则配置拆分。税金在含税模式下按应收与税率反算，单列披露，不重复改动应收。

## 自动补充与校正协议

分三级执行，任何自动动作都写入 `correction_audit.csv`。

| 级别 | 规则 | 动作 |
|---|---|---|
| A 确定性补齐 | 权威源单侧缺失、恒等式单边缺失、税金缺失、承担方未拆分、行项目未拆分 | 按权威源补齐；按恒等式反推顾客实付或平台补贴；按原价占比分摊到行，尾差落末行 |
| B 容差内校正 | 同一字段两侧差异不超过容差（默认 ¥0.02） | 采用权威源值，记录原值、新值、规则号与置信度 |
| C 人工门禁 | 单边单、超容差、恒等式断裂、字段冲突、负净收、退款冲正、结算或到账差异 | 写入 `exception_ledger.csv`，禁止自动写账 |

## 三级匹配

1. `L1_EXTERNAL_ID` 渠道单号与 POS 外部单号精确匹配。
2. `L2_COMPOSITE` 同门店、同渠道、时间窗内（默认 180 秒）、应收金额与容差、手机号尾号复合匹配。
3. 行项目按比例分摊到 POS 菜品明细行，保证每行应收、纯收、净收之和等于订单层数值。

## 快速起步

```bash
python assets/sample/build_sample.py
python scripts/reconcile.py \
  --channel-orders assets/sample/channel_orders_sample.csv \
  --pos-orders assets/sample/pos_orders_sample.csv \
  --pos-items assets/sample/pos_items_sample.csv \
  --settlement assets/sample/settlement_sample.csv \
  --cashflow assets/sample/cashflow_sample.csv \
  --out-dir ./reconciliation_output \
  --formats all
```

仅生成 CSV 与 JSON 时设置 `--formats none`。规则覆盖使用 `--rules assets/settlement_rules_template.json`。

## 输出清单

| 文件 | 内容 |
|---|---|
| `order_matched.csv` | 每单应收、纯收、净收、平台补贴、商家优惠、税金、匹配层级与是否校正 |
| `reconciliation_detail.csv` | 每条菜品明细行的分摊结果与三层金额 |
| `exception_ledger.csv` | 异常代码、严重度、金额、说明与人工动作 |
| `correction_audit.csv` | 规则号、字段、原值、新值、来源、置信度、是否应用、操作人、时间 |
| `channel_summary.csv` | 各销售渠道订单数与金额汇总 |
| `reconciliation_report.html/pdf/docx/pptx` | 四格式交付报告 |

## 口径依据（官方信源）

- 财政部《企业会计准则第14号——收入》第 14、34 条：交易价格不含代第三方收取款项；主要责任人总额法、代理人净额法。https://kjs.mof.gov.cn/zt/kjzzss/kuaijizhunzeshishi/201709/t20170907_2694006.htm
- 财政部等四部门财会〔2023〕29 号：涉及其他方参与销售时按控制权判断总额法或净额法，电商等行业重点关注。https://www.mof.gov.cn/gkml/caizhengwengao/wg2023/wg202312/202402/t20240208_3928616.htm
- 国家税务总局关于互联网平台企业报送涉税信息公告（2025 年第 15 号）政策口径：收入总额不扣除平台补贴与平台佣金服务费；商家补贴属商业折扣。https://ningbo.chinatax.gov.cn/xwdt/ztzl/2023nsfyhzc/pxfd/art/2026/art_c30f69931a904f1da2c701a199841106.html
- 国家税务总局 12366 答复：商业折扣销售额与折扣额须在同一张发票金额栏分别注明。https://12366.chinatax.gov.cn/nszx/onlinemessage/detail?id=a1c1a2074e694a72811b99fb8ebe1097

## 边界声明

工具做规则化核对与留痕，不能替代注册会计师、税务师或主管税务机关的定性判断。平台补贴的发票与税目处理、总额法与净额法选择、跨期收入确认须由财务负责人结合合同实质与当地主管税务机关口径确认。默认税率 6% 仅作餐饮一般纳税人演示，实际使用按主体纳税人类型配置。
