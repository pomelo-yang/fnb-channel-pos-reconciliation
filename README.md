# 餐饮多渠道订单与 POS 财务对账技能

逐单、逐条对齐销售渠道订单与门店 POS 销售单据，输出应收、纯收、净收与自动补充校正留痕。

## 目录结构

| 路径 | 说明 |
|---|---|
| `SKILL.md` | 技能说明、口径、触发词与快速起步 |
| `scripts/reconcile.py` | 主引擎，匹配、恒等式、分摊、留痕与报告生成 |
| `scripts/settlement_rules.py` | 字段目录、承担方拆分、三层恒等式与分摊算法 |
| `scripts/export_report.py` | 四格式报告导出器，纯标准库 |
| `assets/*_template.csv` | 渠道、POS、行项目、结算单、资金流水标准模板 |
| `assets/settlement_rules_template.json` | 容差、时间窗、税率、代收代付与承担方配置 |
| `assets/sample/` | 覆盖优惠、补贴、服务费、取现手续费与异常的演示数据 |
| `assets/demo/` | 单店单日三平台脱敏虚拟示范数据、脱敏源单据与 `deduct` 口径规则 |
| `references/` | 会计恒等式、匹配协议、自动校正协议、字段字典、复核清单 |

## 安装

把整个目录复制到 `~/.workbuddy/skills/fnb-channel-pos-reconciliation`。全部脚本为 Python 3 标准库实现，PDF 导出需本机 Microsoft Edge（可通过 `--formats html,docx,pptx` 跳过 PDF）。

## 演示验证

```bash
python assets/sample/build_sample.py
python scripts/reconcile.py \
  --channel-orders assets/sample/channel_orders_sample.csv \
  --pos-orders assets/sample/pos_orders_sample.csv \
  --pos-items assets/sample/pos_items_sample.csv \
  --settlement assets/sample/settlement_sample.csv \
  --cashflow assets/sample/cashflow_sample.csv \
  --out-dir ./_selftest
```

样例包含 7 笔渠道单、7 笔 POS 单，结果为匹配 6 笔、明细行 11 条、自动补充校正 1 条（反推平台补贴）、异常 4 项（单边单 2 项、字段冲突与金额差 2 项），行项目汇总与订单层三层金额逐单闭合。

脱敏虚拟示范数据位于 `assets/demo/`，来源于历史上传的单店单日 POS 结账单，保留美团外卖、淘宝闪购外卖、京东外卖平台与全部结算数字，隐藏品牌、公司、店名、操作人、客位、菜品和原单号。运行方式见 `SKILL.md`。该组数据采用 `subsidy_direction=deduct`，匹配 11 笔、明细 22 行、异常 2 项、自动补充与容差校正各 1 条，净收与平台结算金额闭合。

## 关键设计

- 收入口径与资金口径分离。默认 `subsidy_direction=add` 下平台补贴计入含税销售对价，商家折扣冲减销售额；部分外卖 POS 结账单采用 `deduct`，平台补贴从商家结算基数扣减。平台服务费与取现手续费进入资金扣减层，不直接冲减收入总额。
- 自动补充只处理确定性推导与容差内校正；所有动作留审计痕迹，异常强制人工门禁。
- CSV 表头支持英文规范键与常见中文别名，方便直接对接平台与 POS 导出文件。
