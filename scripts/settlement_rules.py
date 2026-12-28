#!/usr/bin/env python3
"""Field catalog, bearer rules and accounting identities for channel/POS reconciliation."""

from decimal import Decimal, ROUND_HALF_UP

CENT = Decimal("0.01")
ZERO = Decimal("0.00")


def D(value):
    """Parse a decimal value safely, returning 0.00 for blanks."""
    if value is None:
        return ZERO
    s = str(value).strip().replace(",", "").replace("¥", "").replace("￥", "")
    if not s:
        return ZERO
    try:
        return Decimal(s).quantize(CENT, rounding=ROUND_HALF_UP)
    except Exception:
        return ZERO


def q2(value):
    return Decimal(str(value)).quantize(CENT, rounding=ROUND_HALF_UP)


def f2(value):
    return "%.2f" % q2(value)


# Role legend
# discount: merchant-borne reductions (subtract from gross consideration)
# subsidy: platform-borne consideration paid to merchant (add to customer paid)
# extra: customer-facing surcharges (packaging, delivery, freight)
# deduction: platform fees withheld from merchant settlement
# tax: derived from taxable consideration, reported separately under tax-inclusive mode
FIELD_CATALOG = [
    ("item_gross", "菜品原价", "goods", "pos"),
    ("packaging_fee", "包装费", "extra", "channel"),
    ("delivery_fee", "配送费", "extra", "channel"),
    ("freight_fee", "运费", "extra", "channel"),
    ("customer_paid", "顾客实付", "payment", "channel"),
    ("platform_subsidy", "平台补贴", "subsidy", "channel"),
    ("merchant_promo", "商家优惠", "discount", "channel"),
    ("red_packet", "红包", "split_discount", "channel"),
    ("festival_activity", "节日庆典活动", "split_discount", "channel"),
    ("voucher", "代金券", "split_discount", "channel"),
    ("discount_coupon", "折扣券", "split_discount", "channel"),
    ("member_points", "会员积分抵扣", "discount", "pos"),
    ("member_discount", "会员折扣", "discount", "pos"),
    ("tax_amount", "税金", "tax", "rule"),
    ("platform_service_fee", "平台服务费", "deduction", "channel"),
    ("withdrawal_fee", "取现手续费", "deduction", "settlement"),
    ("other_deduction", "其他平台扣款", "deduction", "settlement"),
]

SPLIT_FIELDS = ("red_packet", "festival_activity", "voucher", "discount_coupon")

DEFAULT_RULES = {
    "version": "1.0.0",
    "tolerance_amount": "0.02",
    "match_time_window_seconds": 180,
    "tax_rate": "0.06",
    "tax_inclusive": True,
    "subsidy_direction": "add",
    "passthrough_extras": ["delivery_fee", "freight_fee"],
    "default_bearer": {
        "red_packet": "platform",
        "festival_activity": "merchant",
        "voucher": "merchant",
        "discount_coupon": "merchant",
    },
    "field_authority": {key: auth for key, _, _, auth in FIELD_CATALOG},
    "auto_apply": [
        "DERIVE_MISSING_CUSTOMER_PAID",
        "DERIVE_MISSING_PLATFORM_SUBSIDY",
        "DERIVE_MISSING_TAX",
        "SPLIT_BEARER",
        "ALLOCATE_LINES",
    ],
    "manual_gate": [
        "UNMATCHED_CHANNEL",
        "UNMATCHED_POS",
        "AMOUNT_DIFF_OVER_TOLERANCE",
        "IDENTITY_BREAK",
        "DUPLICATE_ORDER",
        "REFUND_ORDER",
        "NEGATIVE_NET_RECEIPT",
        "TAX_CONFLICT",
    ],
}


def load_rules(path=None):
    import json
    from pathlib import Path
    rules = json.loads(json.dumps(DEFAULT_RULES))
    if path:
        user = json.loads(Path(path).read_text(encoding="utf-8"))
        for key, val in user.items():
            if isinstance(val, dict) and isinstance(rules.get(key), dict):
                rules[key].update(val)
            else:
                rules[key] = val
    rules["tolerance_amount"] = D(rules["tolerance_amount"])
    rules["tax_rate"] = Decimal(str(rules["tax_rate"]))
    return rules


def split_amounts(row, field, rules):
    """Return (merchant_part, platform_part, split_source)."""
    m_key = field + "_merchant"
    p_key = field + "_platform"
    has_m = str(row.get(m_key) or "").strip() != ""
    has_p = str(row.get(p_key) or "").strip() != ""
    if has_m or has_p:
        m = D(row.get(m_key))
        p = D(row.get(p_key))
        return m, p, "EXPLICIT_SPLIT"
    total = D(row.get(field))
    bearer = rules["default_bearer"].get(field, "merchant")
    if bearer == "platform":
        return ZERO, total, "RULE_SPLIT_PLATFORM"
    if bearer == "merchant":
        return total, ZERO, "RULE_SPLIT_MERCHANT"
    # configurable ratio e.g. 0.5
    try:
        share = Decimal(str(bearer))
        m = q2(total * (1 - share))
        return m, total - m, "RULE_SPLIT_RATIO"
    except Exception:
        return total, ZERO, "RULE_SPLIT_MERCHANT"


def compute_order_amounts(row, rules, from_pos=False):
    """Compute the canonical three-layer amounts for one normalized order row.

    Returns a dict of Decimal values plus split_source notes.
    Identity (tax inclusive):
        receivable = customer_paid + platform_subsidy
                   = item_gross + customer_extras - merchant_discount
        pure_receipt = receivable - passthrough_extras
        net_receipt  = pure_receipt - platform_service_fee - withdrawal_fee - other_deduction
    """
    val = {key: D(row.get(key)) for key, _, _, _ in FIELD_CATALOG}
    notes = {}

    m_disc = val["merchant_promo"] + val["member_points"] + val["member_discount"]
    p_sub = val["platform_subsidy"]
    sub_mode = str(rules.get("subsidy_direction", "add")).lower()
    if sub_mode == "deduct":
        # POS dialect observed in some delivery settlement exports: a platform-funded
        # subsidy reduces the merchant's settlement base rather than being remitted to
        # the merchant, so it enters the receivable deduction side.
        m_disc += p_sub
        notes["subsidy_direction"] = "DEDUCT_FROM_MERCHANT_SETTLEMENT"
    for field in SPLIT_FIELDS:
        m, p, src = split_amounts(row, field, rules)
        m_disc += m
        p_sub += p
        notes[field + "_split"] = src
    extras = val["packaging_fee"] + val["delivery_fee"] + val["freight_fee"]
    passthrough = ZERO
    for key in rules.get("passthrough_extras", []):
        passthrough += val.get(key, ZERO)
        if val.get(key, ZERO):
            notes[key + "_passthrough"] = "EXCLUDED_FROM_PURE_RECEIPT"

    goods_plus_extras = val["item_gross"] + extras - m_disc
    receivable_by_payment = val["customer_paid"] + (ZERO if sub_mode == "deduct" else p_sub)
    receivable_by_goods = goods_plus_extras

    if val["customer_paid"] == ZERO and val["platform_subsidy"] > ZERO:
        notes["derive"] = "CUSTOMER_PAID_ZERO"
    gap = receivable_by_payment - receivable_by_goods
    tax_expected = ZERO
    if rules["tax_inclusive"] and rules["tax_rate"] > 0:
        tax_expected = q2(receivable_by_goods / (1 + rules["tax_rate"]) * rules["tax_rate"])
    if val["tax_amount"] == ZERO and tax_expected > ZERO:
        notes["derive"] = (notes.get("derive", "") + ";DERIVE_TAX").strip(";")

    pure = receivable_by_goods - passthrough
    deductions = val["platform_service_fee"] + val["withdrawal_fee"] + val["other_deduction"]
    net = pure - deductions

    return {
        "item_gross": val["item_gross"],
        "customer_extras": extras,
        "passthrough_extras": passthrough,
        "merchant_discount": m_disc,
        "platform_subsidy": p_sub,
        "customer_paid": val["customer_paid"],
        "receivable_by_payment": receivable_by_payment,
        "receivable_by_goods": receivable_by_goods,
        "receivable": receivable_by_goods,
        "pure_receipt": pure,
        "deductions": deductions,
        "net_receipt": net,
        "tax_amount": val["tax_amount"],
        "tax_expected": tax_expected,
        "platform_service_fee": val["platform_service_fee"],
        "withdrawal_fee": val["withdrawal_fee"],
        "other_deduction": val["other_deduction"],
        "identity_gap": gap,
        "settle_amount": val.get("settle_amount", ZERO),
        "bank_amount": val.get("bank_amount", ZERO),
        "notes": notes,
    }


def allocate_by_ratio(total, weights, label=""):
    """Allocate a Decimal total to line weights with residual cent on the last line."""
    total = q2(total)
    clean = [max(ZERO, q2(w)) for w in weights]
    base = sum(clean)
    if not clean or base == ZERO:
        return [ZERO for _ in weights]
    raw = [total * w / base for w in clean]
    parts = [q2(x) for x in raw]
    diff = q2(total - sum(parts))
    if diff != ZERO:
        parts[-1] = q2(parts[-1] + diff)
    return parts
