# 财务复核清单与红线

## 每日对账前

1. 确认渠道导出口径为「已完成订单」并含退款单，时间区间与 POS 营业日一致，注意跨日单。
2. 确认门店编码映射表、税率、代收代付配送费口径、`default_bearer` 与当期促销协议一致。
3. 保存原始 CSV 只读快照，禁止直接在平台导出文件上改数。

## 对账后必查

| 检查项 | 依据 | 通过标准 |
|---|---|---|
| 行项目闭合 | `reconciliation_detail.csv` 与 `order_matched.csv` | 逐单应收、纯收、净收差值 ≤ 0.01 元 |
| 恒等式 | `identity_gap` | 全部为 0.00 |
| 单边单 | `UNMATCHED_CHANNEL` / `UNMATCHED_POS` | 逐笔查明原因并留责任人 |
| 超容差与字段冲突 | `FIELD_CONFLICT` / `AMOUNT_DIFF_OVER_TOLERANCE` | 人工确认后签字，禁止自动抹平 |
| 平台补贴 | `platform_subsidy` 与平台活动结算单 | 补贴金额与活动规则、结算单一致 |
| 服务费与手续费 | `platform_service_fee`、`withdrawal_fee` | 费率与合同一致，结算单已核验 |
| 税金 | `tax_amount` 与开票汇总 | 税率、价税分离与发票金额栏一致 |
| 自动校正 | `correction_audit.csv` | 每条规则可解释，无超出授权范围的自动写账 |

## 红线

- 平台补贴计入含税销售对价，不得以「顾客实付」直接作为增值税销售额。
- 商家折扣须与销售额在同一张发票金额栏分别注明，方可按折扣后金额计税。
- 服务费的收入与净额列报需按控制权判断，并与税务报送口径分开复核。
- 会员积分尚未兑换部分涉及合同负债与递延收入，单笔订单折扣之外须另设台账。
- 退款、冲正、跨期返点、平台质量扣款须走独立凭证流程，不并入正向销售自动配比。

## 官方信源

- 财政部《企业会计准则第14号——收入》 https://kjs.mof.gov.cn/zt/kjzzss/kuaijizhunzeshishi/201709/t20170907_2694006.htm
- 财政部等四部门财会〔2023〕29号 https://www.mof.gov.cn/gkml/caizhengwengao/wg2023/wg202312/202402/t20240208_3928616.htm
- 国家税务总局互联网平台企业涉税信息报送政策口径 https://ningbo.chinatax.gov.cn/xwdt/ztzl/2023nsfyhzc/pxfd/art/2026/art_c30f69931a904f1da2c701a199841106.html
- 国家税务总局 12366 答复 https://12366.chinatax.gov.cn/nszx/onlinemessage/detail?id=a1c1a2074e694a72811b99fb8ebe1097
