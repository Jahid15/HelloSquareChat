import pytest

from app.kb.catalog import find_variant
from app.llm.tools import ToolError, normalize_phone, run_tool
from app.services.chat import get_conversation


def _stock(db, sku):
    db.expire_all()
    return find_variant(db, sku)[1]["stock"]


@pytest.mark.parametrize("raw,expected", [
    ("01712345678", "01712345678"),
    ("+8801712345678", "01712345678"),
    ("০১৭১২৩৪৫৬৭৮", "01712345678"),  # Bangla digits
    ("017-1234 5678", "01712345678"),
])
def test_normalize_phone(raw, expected):
    assert normalize_phone(raw) == expected


def _conv(db, ext="tool-test"):
    c = get_conversation(db, "web", ext)
    db.commit()
    return c


def test_quote_inside_dhaka(db):
    q = run_tool("quote_order", {"items": [{"sku": "hs-eb01-bla", "qty": 1}], "delivery_zone": "inside_dhaka"}, db, _conv(db))
    assert q["subtotal"] == 1450 and q["delivery_charge"] == 70 and q["total"] == 1520
    assert q["advance_needed"] == 0


def test_quote_outside_dhaka_needs_advance(db):
    q = run_tool("quote_order", {"items": [{"sku": "HS-FN04-PIN", "qty": 1}], "delivery_zone": "outside_dhaka"}, db, _conv(db))
    assert q["delivery_charge"] == 130 and q["advance_needed"] == 130


def test_free_delivery_from_3000(db):
    q = run_tool("quote_order", {"items": [{"sku": "HS-SW02-BLA", "qty": 2}], "delivery_zone": "outside_dhaka"}, db, _conv(db))
    assert q["subtotal"] == 4700 and q["delivery_charge"] == 0


def test_quote_rejects_bad_variant_and_sku(db):
    c = _conv(db)
    with pytest.raises(ToolError, match="has variants"):  # product code without colour: ask which one
        run_tool("quote_order", {"items": [{"sku": "HS-EB01", "qty": 1}], "delivery_zone": "inside_dhaka"}, db, c)
    with pytest.raises(ToolError, match="Unknown SKU"):
        run_tool("quote_order", {"items": [{"sku": "HS-XX99", "qty": 1}], "delivery_zone": "inside_dhaka"}, db, c)
    with pytest.raises(ToolError, match="Unknown delivery_zone"):
        run_tool("quote_order", {"items": [{"sku": "HS-EB01-BLA", "qty": 1}], "delivery_zone": "mars"}, db, c)


def test_quote_rejects_more_than_stock(db):
    with pytest.raises(ToolError, match="in stock"):
        run_tool("quote_order", {"items": [{"sku": "HS-EB01-WHI", "qty": 999}], "delivery_zone": "inside_dhaka"},
                 db, _conv(db))


def test_create_and_cancel_order_restores_stock(db):
    c = _conv(db, "order-flow")
    stock = _stock(db, "HS-SP05-BLU")
    o = run_tool("create_order", {
        "items": [{"sku": "HS-SP05-BLU", "qty": 2}], "delivery_zone": "dhaka_sub_areas",
        "customer_name": "Rahim Uddin", "phone": "+880 1812-345678", "address": "House 5, Road 3, Savar, Dhaka",
        "payment_method": "cod"}, db, c)
    db.commit()
    assert o["total"] == 2 * 1890 + 0  # 3780 >= 3000: free delivery
    assert _stock(db, "HS-SP05-BLU") == stock - 2
    assert c.customer.phone == "01812345678"

    mine = run_tool("get_my_orders", {}, db, c)["orders"]
    assert mine[0]["code"] == o["order_code"]

    run_tool("cancel_order", {"order_code": o["order_code"]}, db, c)
    db.commit()
    assert _stock(db, "HS-SP05-BLU") == stock


def test_create_order_rejects_bad_phone(db):
    with pytest.raises(ToolError, match="not a valid"):
        run_tool("create_order", {
            "items": [{"sku": "HS-EB01-WHI", "qty": 1}], "delivery_zone": "inside_dhaka",
            "customer_name": "X", "phone": "12345", "address": "House 1, Mirpur 10, Dhaka", "payment_method": "cod"},
            db, _conv(db))


def test_cannot_cancel_someone_elses_order(db):
    a = _conv(db, "owner-a")
    o = run_tool("create_order", {
        "items": [{"sku": "HS-PB03-BLA", "qty": 1}], "delivery_zone": "inside_dhaka",
        "customer_name": "A", "phone": "01911111111", "address": "Flat 2B, Dhanmondi 27, Dhaka", "payment_method": "cod"}, db, a)
    db.commit()
    b = _conv(db, "intruder-b")
    with pytest.raises(ToolError, match="No order"):
        run_tool("cancel_order", {"order_code": o["order_code"]}, db, b)


def test_handover_sets_human_mode(db):
    c = _conv(db, "angry")
    run_tool("handover_to_human", {"reason": "damaged product"}, db, c)
    assert c.mode == "human" and c.status == "needs_human"


def test_send_product_photos(db):
    from app.llm.tools import ATTACH_KEY
    from app.kb.storage import abs_path
    out = run_tool("send_product_photos", {"sku": "HS-FN04", "max_photos": 2}, db, _conv(db))
    assert out["sent"] == 2 and len(out[ATTACH_KEY]) == 2
    assert all(abs_path(p).is_file() for p in out[ATTACH_KEY])
    one = run_tool("send_product_photos", {"sku": "hs-fn04-pin"}, db, _conv(db))
    assert 1 <= one["sent"] <= 3 and one["variant"]
    with pytest.raises(ToolError, match="Unknown SKU or product code"):
        run_tool("send_product_photos", {"sku": "NOPE-1"}, db, _conv(db))


def test_cost_math():
    from app.llm import costs
    # Haiku 5.5: 1M uncached in = $0.10, 1M out = $0.50, 1M cache read = $0.01, 1M cache write = $0.125
    d = {"model": "claude-haiku-5-5", "input": 1_000_000, "output": 0, "cache_read": 0, "cache_write": 0}
    assert costs.cost(d) == 0.5  # over 100K tokens: the long-prompt rate card applies
    d = {"model": "claude-haiku-5-5", "input": 10_000, "output": 2_000, "cache_read": 50_000, "cache_write": 0}
    assert abs(costs.cost(d) - (10_000 * 0.10 + 2_000 * 0.50 + 50_000 * 0.01) / 1e6) < 1e-9
    d = {"model": "claude-opus-5-5", "input": 1000, "output": 1000, "cache_read": 0, "cache_write": 0, "web_searches": 2}
    assert abs(costs.cost(d) - (0.004 + 0.02 + 0.02)) < 1e-9
    t = costs.total([{**d, "cost_usd": 1.0}, {**d, "cost_usd": 0.5}])
    assert t["cost_usd"] == 1.5 and t["calls"] == 2 and t["context"] == 1000


def test_usage_ledger_api(client, admin):
    from app.llm import costs
    costs.record([{"model": "claude-haiku-5-5", "input": 1200, "output": 300, "cache_read": 8000, "cache_write": 0,
                   "cost_usd": 0.00035, "ms": 900}], "chat", conversation_id=999, message_id=12345)
    costs.flush()
    s = client.get("/api/admin/usage", headers=admin).json()
    assert s["periods"]["all"]["calls"] >= 1 and s["periods"]["today"]["cost_usd"] >= 0.00035
    assert len(s["daily"]) == 14 and s["daily"][-1]["total"] >= 0.00035
    assert client.put("/api/admin/usage/balance", json={"credit_usd": 5}, headers=admin).status_code == 200
    s = client.get("/api/admin/usage", headers=admin).json()
    assert s["balance"]["credit_usd"] == 5 and s["balance"]["remaining_usd"] <= 5
    one = client.get("/api/admin/usage/conversation/999", headers=admin).json()
    assert one["messages"]["12345"]["context"] == 9200
    assert client.get("/api/admin/usage").status_code == 401


def test_fraud_check_reported_number_pays_in_advance(db):
    from app.kb.models import KbSection
    from app.models import FraudReport
    pay = db.query(KbSection).filter_by(key="payment").one()
    pay.data = {**pay.data, "fraud_check": True, "reported_advance": "Full payment in advance"}
    db.add(FraudReport(phone="01811111111", reason="refused parcel"))
    db.commit()
    c = _conv(db, "fraud-test")
    items = [{"sku": "HS-EB01-BLA", "qty": 1}]
    clean = run_tool("quote_order", {"items": items, "delivery_zone": "inside_dhaka", "phone": "01822222222"}, db, c)
    assert clean["advance_needed"] == 0
    q = run_tool("quote_order", {"items": items, "delivery_zone": "inside_dhaka", "phone": "+8801811111111"}, db, c)
    assert q["advance_needed"] == q["total"] == 1520 and "delivery report" in q["payment_terms"]
    o = run_tool("create_order", {"items": items, "delivery_zone": "inside_dhaka", "customer_name": "Test",
                                  "phone": "01811111111", "address": "House 1, Road 2, Dhanmondi, Dhaka",
                                  "payment_method": "cod"}, db, c)
    assert o["advance_needed"] == 1520
    pay.data = {k: v for k, v in pay.data.items() if k not in ("fraud_check", "reported_advance")}
    db.commit()


def test_fraud_report_api(client, admin):
    r = client.post("/api/admin/fraud-reports", json={"phone": "০১৯১১১১১১১১", "reason": "fake order"}, headers=admin)
    assert r.status_code == 200 and r.json()["phone"] == "01911111111"
    chk = client.get("/api/admin/fraud-check", params={"phone": "01911111111"}, headers=admin).json()
    assert chk["reported"] and "fake order" in chk["reasons"][0]
    assert client.post("/api/admin/fraud-reports", json={"phone": "123"}, headers=admin).status_code == 400
    client.delete(f"/api/admin/fraud-reports/{r.json()['id']}", headers=admin)
    assert not client.get("/api/admin/fraud-check", params={"phone": "01911111111"}, headers=admin).json()["reported"]
