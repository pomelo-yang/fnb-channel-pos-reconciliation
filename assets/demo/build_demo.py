#!/usr/bin/env python3
"""Build the anonymized demonstration dataset from demo_source_anon.csv.

Source: one store, one business day (2026-12-18), 12 settlement records extracted
from a historical POS settlement export. Brand, store name, operator, seat,
dish names, phone numbers and original order numbers were removed before
saving demo_source_anon.csv. Platform names and all settlement figures are kept.

Demonstration-only fields (not present in the source report):
  - settlement_method, withdrawal_fee, phone_tail are illustrative.
  - D02 omits channel customer_paid (tests A-level identity derivation).
  - D06 shifts channel merchant_promo by +0.01 (tests B-level tolerance correction).
  - D12 is POS-only and D13 is channel-only (tests C-level manual gates).
"""

import csv
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

HERE = Path(__file__).resolve().parent
CENT = Decimal("0.01")

HEADER = [
    "channel", "store_id", "store_name", "order_id", "pos_order_id",
    "external_order_id", "trade_time", "settlement_method", "phone_tail",
    "order_type", "item_gross", "packaging_fee", "delivery_fee", "freight_fee",
    "customer_paid", "platform_subsidy", "merchant_promo", "red_packet",
    "red_packet_merchant", "red_packet_platform", "festival_activity",
    "festival_merchant", "festival_platform", "voucher", "voucher_merchant",
    "voucher_platform", "discount_coupon", "discount_coupon_merchant",
    "discount_coupon_platform", "member_points", "member_discount",
    "tax_amount", "platform_service_fee", "withdrawal_fee", "other_deduction",
    "settle_amount", "bank_amount",
]


def q2(value):
    return Decimal(str(value)).quantize(CENT, rounding=ROUND_HALF_UP)


def f2(value):
    return "%.2f" % q2(value)


def blank():
    return {k: "" for k in HEADER}


def write_csv(path, header, rows):
    with open(path, "w", encoding="utf-8-sig", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=header)
        w.writeheader()
        for row in rows:
            w.writerow({k: row.get(k, "") for k in header})


def main():
    src = list(csv.DictReader(open(HERE / "demo_source_anon.csv", encoding="utf-8-sig")))
    ch_rows, pos_rows, pos_items, settle_rows, cash_rows = [], [], [], [], []
    method = {
        "美团外卖": "平台月结",
        "淘宝闪购外卖": "T+1 结算",
        "京东外卖": "平台周结",
    }
    for idx, r in enumerate(src, 1):
        did = r["demo_id"]
        plat = r["platform"]
        gross = q2(r["item_gross"])
        promo = q2(r["merchant_promo"])
        sub = q2(r["platform_subsidy"])
        fee = q2(r["platform_service_fee"])
        settle = q2(r["platform_settle"])
        paid = q2(gross - promo - sub)
        assert paid - fee == settle, (did, paid, fee, settle)
        oid = "DMO-261218-%04d" % idx
        pid = "DPOS-261218-%04d" % idx
        base = {
            "channel": plat, "store_id": "DEMO-S01", "store_name": "示范门店A",
            "trade_time": r["trade_time"], "settlement_method": method[plat],
            "item_gross": f2(gross), "merchant_promo": f2(promo),
            "platform_subsidy": f2(sub), "platform_service_fee": f2(fee),
        }
        ch = blank(); ch.update(base)
        ch.update({"order_id": oid, "external_order_id": oid, "customer_paid": f2(paid),
                   "platform_subsidy": f2(sub), "settle_amount": f2(settle)})
        pos = blank(); pos.update(base)
        pos.update({"pos_order_id": pid, "external_order_id": oid, "customer_paid": f2(paid)})
        # Demonstration perturbations
        if did == "D02":
            ch["customer_paid"] = ""  # A-level derivation
        if did == "D06":
            ch["merchant_promo"] = f2(promo + Decimal("0.01"))  # B-level tolerance
        if did == "D10":
            ch["settlement_method"] = "即时提现"
            ch["withdrawal_fee"] = "0.30"
            settle -= Decimal("0.30")
            ch["settle_amount"] = f2(settle)
            cash_rows.append({"order_id": oid, "channel": plat, "store_id": "DEMO-S01",
                              "bank_amount": f2(settle), "bank_date": "2026-12-19",
                              "withdrawal_batch": "WD-DEMO-1219-01"})
        if did != "D12":  # D12 is POS-only: channel row omitted
            ch_rows.append(ch)
        pos_rows.append(pos)
        # Two anonymous line items per order, proportional to menu gross
        a = q2(gross * Decimal("0.60"))
        b = q2(gross - a)
        pos_items.append({"pos_order_id": pid, "order_id": oid, "line_id": 1,
                          "sku_id": "SKU-DEMO-A", "sku_name": "示范品项A（已匿名）",
                          "qty": "1", "unit_price": f2(a), "line_gross": f2(a)})
        pos_items.append({"pos_order_id": pid, "order_id": oid, "line_id": 2,
                          "sku_id": "SKU-DEMO-B", "sku_name": "示范品项B（已匿名）",
                          "qty": "1", "unit_price": f2(b), "line_gross": f2(b)})
        if did != "D12":
            settle_rows.append({"order_id": oid, "channel": plat, "store_id": "DEMO-S01",
                                "settle_amount": f2(settle), "settlement_method": ch["settlement_method"],
                                "settlement_date": "2026-12-19"})

    # Channel-only gate: derived from D01 proportions, no matching POS record
    extra = blank()
    extra.update({"channel": "美团外卖", "store_id": "DEMO-S01", "store_name": "示范门店A",
                  "order_id": "DMO-261218-0013", "external_order_id": "DMO-261218-0013",
                  "trade_time": "2026-12-18 11:18:00", "settlement_method": "平台月结",
                  "item_gross": "31.90", "merchant_promo": "12.00", "platform_subsidy": "2.20",
                  "platform_service_fee": "5.10", "customer_paid": "17.70", "settle_amount": "12.60"})
    ch_rows.append(extra)

    write_csv(HERE / "channel_orders_demo.csv", HEADER, ch_rows)
    write_csv(HERE / "pos_orders_demo.csv", HEADER, pos_rows)
    write_csv(HERE / "pos_items_demo.csv",
              ["pos_order_id", "order_id", "line_id", "sku_id", "sku_name", "qty", "unit_price", "line_gross"],
              pos_items)
    write_csv(HERE / "settlement_demo.csv",
              ["order_id", "channel", "store_id", "settle_amount", "settlement_method", "settlement_date"],
              settle_rows)
    write_csv(HERE / "cashflow_demo.csv",
              ["order_id", "channel", "store_id", "bank_amount", "bank_date", "withdrawal_batch"],
              cash_rows)
    print("demo rows: channel=%d pos=%d lines=%d settlement=%d cashflow=%d" % (
        len(ch_rows), len(pos_rows), len(pos_items), len(settle_rows), len(cash_rows)))


if __name__ == "__main__":
    main()
