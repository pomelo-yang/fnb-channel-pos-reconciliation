#!/usr/bin/env python3
"""Channel order vs POS reconciliation with per-order, per-line matching and audit trail.

Pure Python 3 standard library. Input headers use canonical English keys with
common Chinese aliases. Outputs include order-level and line-level results,
exception ledger, correction audit, channel summary and four-format reports.
"""

import argparse
import csv
import json
import sys
from collections import Counter, defaultdict
from datetime import datetime
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from settlement_rules import (  # noqa: E402
    D, DEFAULT_RULES, FIELD_CATALOG, SPLIT_FIELDS,
    allocate_by_ratio, compute_order_amounts, load_rules, q2, f2,
)
import export_report  # noqa: E402

ALIASES = {
    "channel": ["channel", "渠道", "销售渠道", "平台", "平台名称"],
    "store_id": ["store_id", "门店ID", "门店编码", "门店编号", "shop_id"],
    "store_name": ["store_name", "门店名称", "门店"],
    "order_id": ["order_id", "channel_order_id", "平台订单号", "渠道订单号", "订单号", "订单编号"],
    "pos_order_id": ["pos_order_id", "POS订单号", "POS单号", "pos_no"],
    "external_order_id": ["external_order_id", "外部订单号", "POS关联单号", "渠道单号"],
    "trade_time": ["trade_time", "order_time", "下单时间", "交易时间", "订单时间", "结算时间"],
    "settlement_method": ["settlement_method", "结算方式", "支付方式", "收款方式"],
    "phone_tail": ["phone_tail", "手机号后四位", "手机尾号", "会员尾号"],
    "order_type": ["order_type", "订单类型", "单据类型"],
    "line_id": ["line_id", "行号", "明细行号"],
    "sku_id": ["sku_id", "菜品编码", "SKU", "商品编码", "商品ID"],
    "sku_name": ["sku_name", "菜品名称", "商品名称", "品名"],
    "qty": ["qty", "数量", "份数"],
    "unit_price": ["unit_price", "单价", "售价"],
    "line_gross": ["line_gross", "行原价", "行小计", "明细金额"],
}
for _key, _label, _role, _auth in FIELD_CATALOG:
    ALIASES.setdefault(_key, [_key, _label])
    for _suffix in ("_merchant", "_platform"):
        ALIASES.setdefault(_key + _suffix, [_key + _suffix, _label + ("商家承担" if _suffix == "_merchant" else "平台承担")])
ALIASES.update({
    "festival_activity_merchant": ["festival_activity_merchant", "festival_merchant", "节日庆典商家承担", "节日活动商家承担"],
    "festival_activity_platform": ["festival_activity_platform", "festival_platform", "节日庆典平台承担", "节日活动平台承担"],
    "settle_amount": ["settle_amount", "结算单金额", "平台结算金额", "应结金额"],
    "bank_amount": ["bank_amount", "到账金额", "提现到账", "银行入账"],
})


def read_csv(path):
    if not path or not Path(path).exists():
        return []
    with Path(path).open("r", encoding="utf-8-sig", newline="") as fh:
        raw = list(csv.DictReader(fh))
    out = []
    for row in raw:
        norm = {}
        lower = {str(k).strip().lower(): v for k, v in row.items() if k is not None}
        for canonical, names in ALIASES.items():
            hit = None
            for n in names:
                if n in row:
                    hit = row[n]
                    break
                if n.lower() in lower:
                    hit = lower[n.lower()]
                    break
            if hit is not None:
                norm[canonical] = hit
        norm["_raw"] = row
        out.append(norm)
    return out


def write_csv(path, rows, fields):
    with Path(path).open("w", encoding="utf-8-sig", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=fields, extrasaction="ignore")
        w.writeheader()
        for r in rows:
            w.writerow({k: ("" if r.get(k) is None else r.get(k)) for k in fields})


def parse_time(value):
    s = str(value or "").strip()
    if not s:
        return None
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S", "%Y/%m/%d %H:%M:%S",
                "%Y-%m-%d %H:%M", "%Y/%m/%d %H:%M", "%Y-%m-%d"):
        try:
            return datetime.strptime(s[:19], fmt)
        except ValueError:
            continue
    return None


def is_refund(row):
    typ = str(row.get("order_type") or "").strip().lower()
    oid = str(row.get("order_id") or row.get("pos_order_id") or "").lower()
    return ("refund" in typ or "退款" in typ or "冲正" in typ
            or oid.startswith("refund") or oid.startswith("退"))


def audit_add(audit, order_id, rule_id, field, old, new, source, confidence, applied):
    audit.append({
        "order_id": order_id,
        "rule_id": rule_id,
        "field": field,
        "old_value": f2(old) if isinstance(old, (int, float)) or hasattr(old, "quantize") else (old or ""),
        "new_value": f2(new) if isinstance(new, (int, float)) or hasattr(new, "quantize") else (new or ""),
        "source": source,
        "confidence": confidence,
        "applied": "YES" if applied else "NO",
        "operator": "system",
        "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    })


def exception_add(exc, order_id, code, severity, channel, store_id, amount, detail, action):
    exc.append({
        "order_id": order_id,
        "code": code,
        "severity": severity,
        "channel": channel,
        "store_id": store_id,
        "amount": f2(amount) if hasattr(amount, "quantize") else (amount or ""),
        "detail": detail,
        "action": action,
        "status": "PENDING_MANUAL",
    })


ZERO = D("0.00")


def apply_field_correction(merged, c_row, p_row, field, rules, audit, exceptions, ctx):
    """Merge channel and POS fields by authority; log fills and gate conflicts."""
    authority = rules["field_authority"].get(field, "channel")
    a_val = D((c_row if authority == "channel" else p_row).get(field))
    b_val = D((p_row if authority == "channel" else c_row).get(field))
    tol = rules["tolerance_amount"]
    oid = ctx["order_id"]
    if a_val == ZERO and b_val == ZERO:
        return
    if a_val == ZERO and b_val != ZERO:
        if field in ("platform_service_fee", "withdrawal_fee", "other_deduction", "settle_amount", "bank_amount"):
            return
        merged[field] = f2(b_val)
        audit_add(audit, oid, "FILL_FROM_AUTHORITY", field, "0.00", b_val,
                  "%s fallback" % ("pos" if authority == "channel" else "channel"), "HIGH", True)
        return
    merged[field] = f2(a_val)
    if b_val == ZERO:
        return
    if a_val != b_val and abs(a_val - b_val) <= tol:
        audit_add(audit, oid, "CORRECT_WITHIN_TOLERANCE", field, b_val, a_val,
                  "%s authoritative" % authority, "HIGH", True)
    elif a_val != b_val:
        exception_add(exceptions, oid, "FIELD_CONFLICT", "HIGH", ctx["channel"], ctx["store_id"],
                      abs(a_val - b_val), "%s 渠道 %s 与 POS %s 差异超容差 %s" % (
                          field, f2(D(c_row.get(field))), f2(D(p_row.get(field))), f2(tol)),
                      "按权威源 %s 复核原始单据" % authority)


def normalize_identity(row, rules, audit, exceptions, ctx):
    """Deterministically derive one missing payment component when the identity breaks."""
    oid = ctx["order_id"]
    c = compute_order_amounts(row, rules)
    gap = c["identity_gap"]
    tol = rules["tolerance_amount"]
    if abs(gap) <= tol:
        return c, False
    paid_zero = c["customer_paid"] == ZERO
    sub_zero = c["platform_subsidy"] == ZERO
    if paid_zero and not sub_zero:
        derived = q2(c["receivable_by_goods"] - c["platform_subsidy"])
        if derived >= ZERO:
            row["customer_paid"] = f2(derived)
            audit_add(audit, oid, "DERIVE_MISSING_CUSTOMER_PAID", "customer_paid",
                      "0.00", derived, "ACCOUNTING_IDENTITY", "HIGH", True)
            c = compute_order_amounts(row, rules)
            return c, True
    if sub_zero and not paid_zero:
        derived = q2(c["receivable_by_goods"] - c["customer_paid"])
        if derived >= ZERO:
            row["platform_subsidy"] = f2(derived)
            audit_add(audit, oid, "DERIVE_MISSING_PLATFORM_SUBSIDY", "platform_subsidy",
                      "0.00", derived, "ACCOUNTING_IDENTITY", "HIGH", True)
            c = compute_order_amounts(row, rules)
            return c, True
    exception_add(exceptions, oid, "IDENTITY_BREAK", "HIGH", ctx["channel"], ctx["store_id"],
                  gap, "商品原价+价外费-商家优惠 与 顾客实付+平台补贴 相差 %s" % f2(gap),
                  "核对平台补贴、商家优惠与承担方拆分")
    return c, False


def match_orders(ch_rows, pos_rows, rules):
    """Three-tier matching: exact order id, composite key, then line-level candidates."""
    pos_by_id = {}
    pos_by_ext = defaultdict(list)
    for p in pos_rows:
        pid = str(p.get("pos_order_id") or "").strip()
        ext = str(p.get("external_order_id") or "").strip()
        if pid:
            pos_by_id[pid] = p
        if ext:
            pos_by_ext[ext].append(p)

    used_pos = set()
    pairs = []
    exceptions = []
    audit = []
    tol = rules["tolerance_amount"]
    window = int(rules["match_time_window_seconds"])

    for c in ch_rows:
        oid = str(c.get("order_id") or "").strip()
        ctx = {"order_id": oid, "channel": c.get("channel", ""), "store_id": c.get("store_id", "")}
        if is_refund(c):
            exception_add(exceptions, oid, "REFUND_ORDER", "HIGH", ctx["channel"], ctx["store_id"],
                          c.get("customer_paid", ""), "退款或冲正单据，需单独走红冲流程", "人工核销原单并确认红字凭证")
            continue
        c_amt = compute_order_amounts(c, rules)
        match = None
        level = ""
        # L1 exact external order id
        candidates = pos_by_ext.get(oid, [])
        for cand in candidates:
            key = str(cand.get("pos_order_id") or "")
            if key not in used_pos:
                match, level = cand, "L1_EXTERNAL_ID"
                break
        # L2 composite key
        if match is None:
            ct = parse_time(c.get("trade_time"))
            for p in pos_rows:
                key = str(p.get("pos_order_id") or "")
                if key in used_pos or str(p.get("store_id", "")) != str(c.get("store_id", "")):
                    continue
                if str(p.get("channel", "")) and str(c.get("channel", "")) and p.get("channel") != c.get("channel"):
                    continue
                pt = parse_time(p.get("trade_time"))
                if ct and pt and abs((ct - pt).total_seconds()) > window:
                    continue
                p_amt = compute_order_amounts(p, rules)
                if abs(p_amt["receivable"] - c_amt["receivable"]) > tol:
                    continue
                if c.get("phone_tail") and p.get("phone_tail") and c["phone_tail"] != p["phone_tail"]:
                    continue
                match, level = p, "L2_COMPOSITE"
                break
        if match is None:
            exception_add(exceptions, oid, "UNMATCHED_CHANNEL", "HIGH", ctx["channel"], ctx["store_id"],
                          c_amt["receivable"], "渠道单在 POS 中未找到匹配订单", "核查漏单、跨日单或手工补录 POS")
            continue
        used_pos.add(str(match.get("pos_order_id") or ""))
        merged = dict(c)
        authority_fields = ["item_gross", "customer_paid", "platform_subsidy", "merchant_promo",
                            "member_points", "member_discount"] + list(SPLIT_FIELDS)
        for field in authority_fields:
            apply_field_correction(merged, c, match, field, rules, audit, exceptions, ctx)
        for field in SPLIT_FIELDS:
            for suffix in ("_merchant", "_platform"):
                key = field + suffix
                if str(merged.get(key) or "").strip() == "" and str(match.get(key) or "").strip() != "":
                    merged[key] = match[key]
        c_amt, derived = normalize_identity(merged, rules, audit, exceptions, ctx)
        # Compare only fields POS actually carries, avoiding false positives from channel-only promos.
        plus_fields = ["item_gross", "packaging_fee", "delivery_fee", "freight_fee"]
        minus_fields = ["merchant_promo", "member_points", "member_discount"]

        shared_fields = plus_fields + minus_fields + [f + "_merchant" for f in SPLIT_FIELDS]
        pos_cmp = ZERO
        merged_cmp = ZERO
        for k in shared_fields:
            if str(match.get(k) or "").strip() == "":
                continue
            sign = Decimal("-1") if (k in minus_fields or k.endswith("_merchant")) else Decimal("1")
            pos_cmp += sign * D(match.get(k))
            merged_cmp += sign * D(merged.get(k))
        if abs(pos_cmp - merged_cmp) > tol:
            exception_add(exceptions, oid, "AMOUNT_DIFF_OVER_TOLERANCE", "HIGH", ctx["channel"],
                          ctx["store_id"], abs(pos_cmp - merged_cmp),
                          "POS 可比应收 %s 与合并应收 %s 超容差" % (f2(pos_cmp), f2(merged_cmp)),
                          "按 POS 原单与平台结算单逐项核对")
        c_amt["tax_amount"] = c_amt["tax_amount"] or c_amt["tax_expected"]
        if c_amt["tax_amount"] != ZERO and c_amt["tax_expected"] != ZERO and abs(c_amt["tax_amount"] - c_amt["tax_expected"]) > tol:
            exception_add(exceptions, oid, "TAX_CONFLICT", "MEDIUM", ctx["channel"], ctx["store_id"],
                          abs(c_amt["tax_amount"] - c_amt["tax_expected"]),
                          "票面税金 %s 与按税率推算 %s 不一致" % (f2(c_amt["tax_amount"]), f2(c_amt["tax_expected"])),
                          "核对税率配置与价税分离口径")
        elif c_amt["tax_amount"] == ZERO and c_amt["tax_expected"] > ZERO:
            c_amt["tax_amount"] = c_amt["tax_expected"]
            audit_add(audit, oid, "DERIVE_TAX", "tax_amount", "0.00", c_amt["tax_expected"],
                      "TAX_RATE_RULE", "MEDIUM", True)
        for field in ("platform_service_fee", "withdrawal_fee", "other_deduction"):
            a = D(c.get(field)) or D(match.get(field))
            c_amt[field] = a
        c_amt["deductions"] = c_amt["platform_service_fee"] + c_amt["withdrawal_fee"] + c_amt["other_deduction"]
        c_amt["net_receipt"] = q2(c_amt["pure_receipt"] - c_amt["deductions"])
        if c_amt["net_receipt"] < ZERO:
            exception_add(exceptions, oid, "NEGATIVE_NET_RECEIPT", "HIGH", ctx["channel"], ctx["store_id"],
                          c_amt["net_receipt"], "净收为负，存在过度扣费或退款冲减", "人工确认平台扣费明细")
        pairs.append({
            "level": level, "channel": c, "pos": match, "merged": merged, "amounts": c_amt,
            "order_id": oid, "derived": derived,
        })

    for p in pos_rows:
        key = str(p.get("pos_order_id") or "")
        if key not in used_pos and not is_refund(p):
            p_amt = compute_order_amounts(p, rules)
            exception_add(exceptions, key, "UNMATCHED_POS", "MEDIUM", p.get("channel", ""),
                          p.get("store_id", ""), p_amt["receivable"],
                          "POS 单在渠道流水中未找到匹配订单", "核查堂食、现金或渠道漏传")
    return pairs, exceptions, audit


def line_records(pairs, ch_items, pos_items, rules, audit, exceptions):
    """Build per-line reconciliation records with proportional allocation."""
    items_by_channel = defaultdict(list)
    items_by_pos = defaultdict(list)
    for it in ch_items:
        items_by_channel[str(it.get("order_id") or "")].append(it)
    for it in pos_items:
        items_by_pos[str(it.get("pos_order_id") or it.get("order_id") or "")].append(it)

    detail = []
    for pair in pairs:
        oid = pair["order_id"]
        pos_id = str(pair["pos"].get("pos_order_id") or "")
        lines = items_by_pos.get(pos_id) or items_by_channel.get(oid)
        a = pair["amounts"]
        if not lines:
            lines = [{"sku_id": "UNSPECIFIED", "sku_name": "未拆分明细", "qty": "1",
                      "unit_price": f2(a["item_gross"]), "line_gross": f2(a["item_gross"])}]
            audit_add(audit, oid, "FILL_LINE_PLACEHOLDER", "line_gross", "0.00", a["item_gross"],
                      "ORDER_HEADER", "LOW", True)
        weights = [D(it.get("line_gross")) or (D(it.get("qty")) * D(it.get("unit_price"))) for it in lines]
        if sum(weights) == ZERO:
            weights = [D("1") for _ in lines]
        alloc = {
            "merchant_discount": allocate_by_ratio(a["merchant_discount"], weights),
            "platform_subsidy": allocate_by_ratio(a["platform_subsidy"], weights),
            "customer_extras": allocate_by_ratio(a["customer_extras"], weights),
            "passthrough_extras": allocate_by_ratio(a["passthrough_extras"], weights),
            "tax_amount": allocate_by_ratio(a["tax_amount"], weights),
            "deductions": allocate_by_ratio(a["deductions"], weights),
        }
        for idx, it in enumerate(lines):
            gross = weights[idx]
            rec = {
                "channel": pair["channel"].get("channel", ""),
                "store_id": pair["channel"].get("store_id", ""),
                "order_id": oid,
                "pos_order_id": pos_id,
                "line_id": it.get("line_id", idx + 1),
                "sku_id": it.get("sku_id", ""),
                "sku_name": it.get("sku_name", ""),
                "qty": it.get("qty", ""),
                "unit_price": f2(it.get("unit_price")) if it.get("unit_price") else "",
                "line_gross": f2(gross),
                "match_level": pair["level"],
                "settlement_method": pair["channel"].get("settlement_method", ""),
                "merchant_discount": f2(alloc["merchant_discount"][idx]),
                "platform_subsidy": f2(alloc["platform_subsidy"][idx]),
                "customer_extras": f2(alloc["customer_extras"][idx]),
                "line_receivable": f2(gross + alloc["customer_extras"][idx]
                                      - alloc["merchant_discount"][idx]),
                "line_pure_receipt": f2(gross + alloc["customer_extras"][idx]
                                        - alloc["merchant_discount"][idx]
                                        - alloc["passthrough_extras"][idx]),
                "line_deductions": f2(alloc["deductions"][idx]),
                "line_net_receipt": f2(gross + alloc["customer_extras"][idx]
                                       - alloc["merchant_discount"][idx]
                                       - alloc["passthrough_extras"][idx] - alloc["deductions"][idx]),
                "tax_amount": f2(alloc["tax_amount"][idx]),
            }
            detail.append(rec)
        audit_add(audit, oid, "ALLOCATE_LINES", "line_items", "0", str(len(lines)),
                  "PROPORTIONAL_BY_LINE_GROSS", "HIGH", True)
    return detail


def build_summary(pairs, exceptions, audit, detail, rules):
    order_rows = []
    for pair in pairs:
        c, a = pair["channel"], pair["amounts"]
        order_rows.append({
            "channel": c.get("channel", ""),
            "store_id": c.get("store_id", ""),
            "store_name": c.get("store_name", ""),
            "order_id": pair["order_id"],
            "pos_order_id": pair["pos"].get("pos_order_id", ""),
            "trade_time": c.get("trade_time", ""),
            "settlement_method": c.get("settlement_method", ""),
            "match_level": pair["level"],
            "item_gross": f2(a["item_gross"]),
            "customer_extras": f2(a["customer_extras"]),
            "merchant_discount": f2(a["merchant_discount"]),
            "platform_subsidy": f2(a["platform_subsidy"]),
            "customer_paid": f2(a["customer_paid"]),
            "receivable": f2(a["receivable"]),
            "pure_receipt": f2(a["pure_receipt"]),
            "platform_service_fee": f2(a["platform_service_fee"]),
            "withdrawal_fee": f2(a["withdrawal_fee"]),
            "other_deduction": f2(a["other_deduction"]),
            "net_receipt": f2(a["net_receipt"]),
            "tax_amount": f2(a["tax_amount"]),
            "identity_gap": f2(a["identity_gap"]),
            "auto_corrected": "YES" if any(x["order_id"] == pair["order_id"] and x["applied"] == "YES" for x in audit) else "NO",
        })
    ch_summary = defaultdict(lambda: Counter())
    for r in order_rows:
        s = ch_summary[r["channel"] or "UNKNOWN"]
        s["orders"] += 1
        for k in ("item_gross", "merchant_discount", "platform_subsidy", "receivable",
                  "pure_receipt", "platform_service_fee", "withdrawal_fee", "net_receipt", "tax_amount"):
            s[k] += D(r[k])
    channel_rows = []
    for name, s in sorted(ch_summary.items()):
        row = {"channel": name, "orders": s["orders"]}
        for k in ("item_gross", "merchant_discount", "platform_subsidy", "receivable",
                  "pure_receipt", "platform_service_fee", "withdrawal_fee", "net_receipt", "tax_amount"):
            row[k] = f2(s[k])
        channel_rows.append(row)
    return order_rows, channel_rows


def settlement_check(pairs, settlement_rows, cashflow_rows, exceptions, audit, rules):
    if not settlement_rows and not cashflow_rows:
        return
    settle_by_id = {str(r.get("order_id") or ""): r for r in settlement_rows}
    cash_by_id = {str(r.get("order_id") or ""): r for r in cashflow_rows}
    tol = rules["tolerance_amount"]
    for pair in pairs:
        oid = pair["order_id"]
        a = pair["amounts"]
        s = settle_by_id.get(oid)
        if s:
            s_amt = D(s.get("settle_amount"))
            if s_amt and abs(s_amt - a["net_receipt"]) > tol:
                exception_add(exceptions, oid, "SETTLEMENT_DIFF", "HIGH",
                              pair["channel"].get("channel", ""), pair["channel"].get("store_id", ""),
                              abs(s_amt - a["net_receipt"]),
                              "平台结算单 %s 与计算净收 %s 不一致" % (f2(s_amt), f2(a["net_receipt"])),
                              "核对服务费、取现手续费与活动扣款")
            elif s_amt:
                audit_add(audit, oid, "SETTLEMENT_VERIFIED", "net_receipt", f2(a["net_receipt"]),
                          f2(s_amt), "PLATFORM_SETTLEMENT", "HIGH", True)
        b = cash_by_id.get(oid)
        if b:
            b_amt = D(b.get("bank_amount"))
            target = D(s.get("settle_amount")) if s else a["net_receipt"]
            if b_amt and abs(b_amt - target) > tol:
                exception_add(exceptions, oid, "CASHFLOW_DIFF", "HIGH",
                              pair["channel"].get("channel", ""), pair["channel"].get("store_id", ""),
                              abs(b_amt - target), "银行到账 %s 与结算金额 %s 不一致" % (f2(b_amt), f2(target)),
                              "核查提现批次、手续费与跨日到账")


def write_report_json(out_dir, summary, order_rows, channel_rows, exceptions, audit, rules):
    counts = Counter(e["code"] for e in exceptions)
    applied = sum(1 for a in audit if a["applied"] == "YES"
                  and a["rule_id"] not in ("ALLOCATE_LINES", "SETTLEMENT_VERIFIED"))
    total_rec = sum((D(r["receivable"]) for r in order_rows), D("0"))
    total_pure = sum((D(r["pure_receipt"]) for r in order_rows), D("0"))
    total_net = sum((D(r["net_receipt"]) for r in order_rows), D("0"))
    total_sub = sum((D(r["platform_subsidy"]) for r in order_rows), D("0"))
    total_disc = sum((D(r["merchant_discount"]) for r in order_rows), D("0"))
    total_fee = sum((D(r["platform_service_fee"]) + D(r["withdrawal_fee"]) for r in order_rows), D("0"))
    report = {
        "title": "餐饮多渠道订单与 POS 财务对账报告",
        "subtitle": "匹配订单 %d 笔 | 异常 %d 项 | 自动补充校正 %d 条 | 容差 ¥%s" % (
            len(order_rows), len(exceptions), applied, f2(rules["tolerance_amount"])),
        "footer": "餐饮多渠道订单与 POS 财务对账技能 · 结构化交付报告",
        "workflow": "channel_pos_reconciliation",
        "format": "multi_channel",
        "calibration_status": "rule_based_reconciliation",
        "disclaimer": "平台补贴计入含税销售对价，商家折扣冲减销售额，平台服务费与取现手续费按费用或资金扣减处理；"
                      "自动补充与校正均写入审计台账，异常单据须人工确认后方可入账。",
        "sections": [
            {
                "title": "对账总览",
                "kpis": [
                    {"label": "匹配订单", "value": "%d 笔" % len(order_rows), "note": "含三级匹配"},
                    {"label": "应收合计", "value": "¥ %s" % f2(total_rec), "note": "含税销售对价"},
                    {"label": "纯收合计", "value": "¥ %s" % f2(total_pure), "note": "扣除非商家代付"},
                    {"label": "净收合计", "value": "¥ %s" % f2(total_net), "note": "扣除平台费与手续费"},
                ],
                "bullets": [
                    "商家承担优惠合计 ¥%s，平台补贴合计 ¥%s。" % (f2(total_disc), f2(total_sub)),
                    "平台服务费与取现手续费合计 ¥%s。" % f2(total_fee),
                    "自动补充或校正 %d 条（另有 %d 条分摊与结算核验留痕），全部可回溯；待人工处理异常 %d 项。" % (
                        applied, len(audit) - applied, len(exceptions)),
                ],
                "notes": ["收入口径与资金口径分离，详见 references/accounting-identity.md。"],
            },
            {
                "title": "销售渠道明细与汇总",
                "table": {
                    "headers": ["渠道", "订单数", "菜品原价", "商家优惠", "平台补贴", "应收", "纯收", "平台服务费", "取现手续费", "净收", "税金"],
                    "rows": [[r["channel"], r["orders"], r["item_gross"], r["merchant_discount"],
                              r["platform_subsidy"], r["receivable"], r["pure_receipt"],
                              r["platform_service_fee"], r["withdrawal_fee"], r["net_receipt"], r["tax_amount"]]
                             for r in channel_rows],
                },
            },
            {
                "title": "异常分布与人工门禁",
                "bullets": ["%s：%d 项" % (k, v) for k, v in counts.most_common()] or ["无异常单据。"],
                "paragraphs": ["所有 UNMATCHED、超容差、负净收、身份恒等式断裂与退款单据均进入异常台账，禁止自动写账。"],
            },
            {
                "title": "自动补充与校正规则",
                "bullets": [
                    "确定性补齐：单侧缺失字段按权威源补齐，恒等式单边缺失时反推顾客实付或平台补贴。",
                    "按比例分摊：行项目按原价占比分摊优惠、补贴、价外费、税金与平台扣费，尾差计入末行保证闭合。",
                    "留痕可回滚：每条校正记录规则号、原值、新值、来源、置信度与操作人。",
                ],
            },
        ],
    }
    path = out_dir / "reconciliation_report.json"
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def main():
    parser = argparse.ArgumentParser(description="Reconcile channel orders against POS orders and line items")
    parser.add_argument("--channel-orders", required=True, help="Channel order header CSV")
    parser.add_argument("--pos-orders", required=True, help="POS order header CSV")
    parser.add_argument("--channel-items", help="Channel line items CSV")
    parser.add_argument("--pos-items", help="POS line items CSV")
    parser.add_argument("--settlement", help="Platform settlement statement CSV")
    parser.add_argument("--cashflow", help="Bank/withdrawal cashflow CSV")
    parser.add_argument("--rules", help="Rules JSON overriding defaults")
    parser.add_argument("--out-dir", default="./reconciliation_output")
    parser.add_argument("--formats", default="all", help="Report formats: html,pdf,docx,pptx or all")
    args = parser.parse_args()

    rules = load_rules(args.rules)
    out_dir = Path(args.out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    ch_rows = read_csv(args.channel_orders)
    pos_rows = read_csv(args.pos_orders)
    ch_items = read_csv(args.channel_items)
    pos_items = read_csv(args.pos_items)
    settlement_rows = read_csv(args.settlement)
    cashflow_rows = read_csv(args.cashflow)

    pairs, exceptions, audit = match_orders(ch_rows, pos_rows, rules)
    settlement_check(pairs, settlement_rows, cashflow_rows, exceptions, audit, rules)
    detail = line_records(pairs, ch_items, pos_items, rules, audit, exceptions)
    order_rows, channel_rows = build_summary(pairs, exceptions, audit, detail, rules)

    order_fields = ["channel", "store_id", "store_name", "order_id", "pos_order_id", "trade_time",
                    "settlement_method", "match_level", "item_gross", "customer_extras",
                    "merchant_discount", "platform_subsidy", "customer_paid", "receivable",
                    "pure_receipt", "platform_service_fee", "withdrawal_fee", "other_deduction",
                    "net_receipt", "tax_amount", "identity_gap", "auto_corrected"]
    detail_fields = ["channel", "store_id", "order_id", "pos_order_id", "line_id", "sku_id", "sku_name",
                     "qty", "unit_price", "line_gross", "match_level", "settlement_method",
                     "merchant_discount", "platform_subsidy", "customer_extras", "line_receivable",
                     "line_pure_receipt", "line_deductions", "line_net_receipt", "tax_amount"]
    exc_fields = ["order_id", "code", "severity", "channel", "store_id", "amount", "detail", "action", "status"]
    audit_fields = ["order_id", "rule_id", "field", "old_value", "new_value", "source",
                    "confidence", "applied", "operator", "timestamp"]
    ch_fields = ["channel", "orders", "item_gross", "merchant_discount", "platform_subsidy",
                 "receivable", "pure_receipt", "platform_service_fee", "withdrawal_fee",
                 "net_receipt", "tax_amount"]

    write_csv(out_dir / "order_matched.csv", order_rows, order_fields)
    write_csv(out_dir / "reconciliation_detail.csv", detail, detail_fields)
    write_csv(out_dir / "exception_ledger.csv", exceptions, exc_fields)
    write_csv(out_dir / "correction_audit.csv", audit, audit_fields)
    write_csv(out_dir / "channel_summary.csv", channel_rows, ch_fields)

    report_path = write_report_json(out_dir, None, order_rows, channel_rows, exceptions, audit, rules)
    summary = {
        "matched_orders": len(order_rows),
        "line_records": len(detail),
        "exceptions": len(exceptions),
        "correction_audit_rows": len(audit),
        "output_dir": str(out_dir),
    }
    if args.formats and args.formats.lower() != "none":
        report_data = json.loads(report_path.read_text(encoding="utf-8"))
        sys.argv = ["export_report.py", "--input", str(report_path),
                    "--formats", args.formats, "--out-dir", str(out_dir),
                    "--basename", "reconciliation_report"]
        rc = export_report.main()
        if rc != 0:
            return rc
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
