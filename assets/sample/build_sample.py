#!/usr/bin/env python3
"""Generate a deterministic demo dataset covering discounts, subsidies, fees and exceptions."""

import csv
from pathlib import Path

HERE = Path(__file__).resolve().parent

HEADER = [
    "channel", "store_id", "store_name", "order_id", "pos_order_id", "external_order_id",
    "trade_time", "settlement_method", "phone_tail", "order_type", "item_gross",
    "packaging_fee", "delivery_fee", "freight_fee", "customer_paid", "platform_subsidy",
    "merchant_promo", "red_packet", "red_packet_merchant", "red_packet_platform",
    "festival_activity", "festival_merchant", "festival_platform",
    "voucher", "voucher_merchant", "voucher_platform",
    "discount_coupon", "discount_coupon_merchant", "discount_coupon_platform",
    "member_points", "member_discount", "tax_amount", "platform_service_fee",
    "withdrawal_fee", "other_deduction", "settle_amount", "bank_amount",
]


def row(**kw):
    return {k: kw.get(k, "") for k in HEADER}


def write(name, fieldnames, rows):
    with (HERE / name).open("w", encoding="utf-8-sig", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=fieldnames, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)


def main():
    ch = [
        # M001: POS item_gross missing -> filled from POS; platform red_packet split by rule; delivery passthrough
        row(channel="美团外卖", store_id="S01", store_name="示范门店A", order_id="M001",
            trade_time="2026-12-27 12:05:00", settlement_method="平台月结", phone_tail="1234",
            packaging_fee="2.00", delivery_fee="5.00", customer_paid="56.00",
            platform_subsidy="8.00", red_packet="3.00", platform_service_fee="4.02"),
        # M002: explicit festival split + merchant promo + voucher; POS supplies member points/discount
        row(channel="饿了么", store_id="S01", store_name="示范门店A", order_id="M002",
            trade_time="2026-12-27 12:20:00", settlement_method="即时提现", phone_tail="5678",
            item_gross="80.00", packaging_fee="2.00", customer_paid="47.00",
            platform_subsidy="10.00", merchant_promo="6.00",
            festival_activity="10.00", festival_merchant="5.00", festival_platform="5.00",
            voucher="3.00", platform_service_fee="3.72", withdrawal_fee="0.50"),
        # M003: platform_subsidy missing -> derived by accounting identity
        row(channel="抖音团购", store_id="S02", store_name="示范门店B", order_id="M003",
            trade_time="2026-12-27 18:10:00", settlement_method="平台周结", phone_tail="9012",
            item_gross="120.00", customer_paid="88.00", discount_coupon="12.00",
            platform_service_fee="6.48"),
        # M004: clean self-operated mini program order
        row(channel="小程序", store_id="S02", store_name="示范门店B", order_id="M004",
            trade_time="2026-12-27 19:00:00", settlement_method="自有渠道", phone_tail="3456",
            item_gross="45.00", packaging_fee="1.00", customer_paid="41.00"),
        # M005: channel order absent in POS -> UNMATCHED_CHANNEL
        row(channel="美团外卖", store_id="S01", store_name="示范门店A", order_id="M005",
            trade_time="2026-12-27 19:30:00", settlement_method="平台月结", phone_tail="2222",
            item_gross="36.00", customer_paid="36.00"),
        # M007: matched by L2 composite key (POS external id blank)
        row(channel="饿了么", store_id="S02", store_name="示范门店B", order_id="M007",
            trade_time="2026-12-27 20:00:00", settlement_method="平台月结", phone_tail="7788",
            item_gross="50.00", packaging_fee="3.00", customer_paid="53.00"),
        # M008: merchant_promo conflict over tolerance -> FIELD_CONFLICT
        row(channel="美团外卖", store_id="S01", store_name="示范门店A", order_id="M008",
            trade_time="2026-12-27 20:15:00", settlement_method="平台月结", phone_tail="8899",
            item_gross="60.00", customer_paid="52.00", platform_subsidy="0.00",
            merchant_promo="8.00", platform_service_fee="3.12"),
    ]
    pos = [
        row(channel="美团外卖", store_id="S01", store_name="示范门店A", pos_order_id="P001",
            external_order_id="M001", trade_time="2026-12-27 12:03:00", settlement_method="平台月结",
            phone_tail="1234", item_gross="60.00", packaging_fee="2.00", delivery_fee="5.00"),
        row(channel="饿了么", store_id="S01", store_name="示范门店A", pos_order_id="P002",
            external_order_id="M002", trade_time="2026-12-27 12:18:00", settlement_method="即时提现",
            phone_tail="5678", item_gross="80.00", packaging_fee="2.00",
            member_points="2.00", member_discount="4.00",
            platform_service_fee="3.72", withdrawal_fee="0.50"),
        row(channel="抖音团购", store_id="S02", store_name="示范门店B", pos_order_id="P003",
            external_order_id="M003", trade_time="2026-12-27 18:08:00", settlement_method="平台周结",
            phone_tail="9012", item_gross="120.00"),
        row(channel="小程序", store_id="S02", store_name="示范门店B", pos_order_id="P004",
            external_order_id="M004", trade_time="2026-12-27 18:58:00", settlement_method="自有渠道",
            phone_tail="3456", item_gross="45.00", packaging_fee="1.00", member_discount="5.00"),
        # P006: POS order absent in channel -> UNMATCHED_POS
        row(channel="堂食", store_id="S01", store_name="示范门店A", pos_order_id="P006",
            trade_time="2026-12-27 19:25:00", settlement_method="扫码收款", item_gross="28.00",
            customer_paid="28.00"),
        # P007: composite key match target for M007 (external_order_id intentionally blank)
        row(channel="饿了么", store_id="S02", store_name="示范门店B", pos_order_id="P007",
            trade_time="2026-12-27 19:59:00", settlement_method="平台月结", phone_tail="7788",
            item_gross="50.00", packaging_fee="3.00"),
        row(channel="美团外卖", store_id="S01", store_name="示范门店A", pos_order_id="P008",
            external_order_id="M008", trade_time="2026-12-27 20:13:00", settlement_method="平台月结",
            phone_tail="8899", item_gross="60.00", merchant_promo="3.00"),
    ]
    pos_items = [
        ("P001", "1", "SKU-NM-01", "示范品项A", "2", "28.00", "56.00"),
        ("P001", "2", "SKU-EGG", "卤蛋", "1", "4.00", "4.00"),
        ("P002", "1", "SKU-NM-02", "牛肉粉", "2", "38.00", "76.00"),
        ("P002", "2", "SKU-DRK", "酸梅汤", "1", "4.00", "4.00"),
        ("P003", "1", "SKU-SET-01", "双人套餐", "1", "98.00", "98.00"),
        ("P003", "2", "SKU-DRK", "酸梅汤", "2", "11.00", "22.00"),
        ("P004", "1", "SKU-NM-01", "示范品项A", "1", "28.00", "28.00"),
        ("P004", "2", "SKU-SIDE", "小菜", "1", "17.00", "17.00"),
        ("P006", "1", "SKU-NM-01", "示范品项A", "1", "28.00", "28.00"),
        ("P007", "1", "SKU-NM-01", "示范品项A", "1", "28.00", "28.00"),
        ("P007", "2", "SKU-NM-02", "牛肉粉", "1", "22.00", "22.00"),
        ("P008", "1", "SKU-NM-02", "牛肉粉", "1", "60.00", "60.00"),
    ]
    settlement = [
        {"order_id": "M001", "channel": "美团外卖", "store_id": "S01", "settle_amount": "57.98",
         "settlement_method": "平台月结", "settlement_date": "2026-12-28"},
        {"order_id": "M002", "channel": "饿了么", "store_id": "S01", "settle_amount": "57.78",
         "settlement_method": "即时提现", "settlement_date": "2026-12-27"},
    ]
    cashflow = [
        {"order_id": "M002", "channel": "饿了么", "store_id": "S01", "bank_amount": "57.78",
         "bank_date": "2026-12-27", "withdrawal_batch": "WD1227-01"},
    ]
    write("channel_orders_sample.csv", HEADER, ch)
    write("pos_orders_sample.csv", HEADER, pos)
    write("pos_items_sample.csv", ["pos_order_id", "order_id", "line_id", "sku_id", "sku_name", "qty", "unit_price", "line_gross"],
          [dict(zip(["pos_order_id", "order_id", "line_id", "sku_id", "sku_name", "qty", "unit_price", "line_gross"],
                    (pid, "", lid, sid, name, qty, price, gross))) for pid, lid, sid, name, qty, price, gross in pos_items])
    write("settlement_sample.csv", list(settlement[0].keys()), settlement)
    write("cashflow_sample.csv", list(cashflow[0].keys()), cashflow)
    print("sample dataset generated in", HERE)


if __name__ == "__main__":
    main()
