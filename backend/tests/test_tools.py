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
    q = run_tool("quote_order", {"items": [{"sku": "gg-eb01-bla", "qty": 1}], "delivery_zone": "inside_dhaka"}, db, _conv(db))
    assert q["subtotal"] == 1450 and q["delivery_charge"] == 70 and q["total"] == 1520
    assert q["advance_needed"] == 0


def test_quote_outside_dhaka_needs_advance(db):
    q = run_tool("quote_order", {"items": [{"sku": "GG-FN04-PIN", "qty": 1}], "delivery_zone": "outside_dhaka"}, db, _conv(db))
    assert q["delivery_charge"] == 130 and q["advance_needed"] == 130


def test_free_delivery_from_3000(db):
    q = run_tool("quote_order", {"items": [{"sku": "GG-SW02-BLA", "qty": 2}], "delivery_zone": "outside_dhaka"}, db, _conv(db))
    assert q["subtotal"] == 4700 and q["delivery_charge"] == 0


def test_quote_rejects_bad_variant_and_sku(db):
    c = _conv(db)
    with pytest.raises(ToolError, match="has variants"):  # product code without colour: ask which one
        run_tool("quote_order", {"items": [{"sku": "GG-EB01", "qty": 1}], "delivery_zone": "inside_dhaka"}, db, c)
    with pytest.raises(ToolError, match="Unknown SKU"):
        run_tool("quote_order", {"items": [{"sku": "GG-XX99", "qty": 1}], "delivery_zone": "inside_dhaka"}, db, c)
    with pytest.raises(ToolError, match="Unknown delivery_zone"):
        run_tool("quote_order", {"items": [{"sku": "GG-EB01-BLA", "qty": 1}], "delivery_zone": "mars"}, db, c)


def test_quote_rejects_more_than_stock(db):
    with pytest.raises(ToolError, match="in stock"):
        run_tool("quote_order", {"items": [{"sku": "GG-EB01-WHI", "qty": 999}], "delivery_zone": "inside_dhaka"},
                 db, _conv(db))


def test_create_and_cancel_order_restores_stock(db):
    c = _conv(db, "order-flow")
    stock = _stock(db, "GG-SP05-BLU")
    o = run_tool("create_order", {
        "items": [{"sku": "GG-SP05-BLU", "qty": 2}], "delivery_zone": "dhaka_sub_areas",
        "customer_name": "Rahim Uddin", "phone": "+880 1812-345678", "address": "House 5, Road 3, Savar, Dhaka",
        "payment_method": "cod"}, db, c)
    db.commit()
    assert o["total"] == 2 * 1890 + 0  # 3780 >= 3000: free delivery
    assert _stock(db, "GG-SP05-BLU") == stock - 2
    assert c.customer.phone == "01812345678"

    mine = run_tool("get_my_orders", {}, db, c)["orders"]
    assert mine[0]["code"] == o["order_code"]

    run_tool("cancel_order", {"order_code": o["order_code"]}, db, c)
    db.commit()
    assert _stock(db, "GG-SP05-BLU") == stock


def test_create_order_rejects_bad_phone(db):
    with pytest.raises(ToolError, match="not a valid"):
        run_tool("create_order", {
            "items": [{"sku": "GG-EB01-WHI", "qty": 1}], "delivery_zone": "inside_dhaka",
            "customer_name": "X", "phone": "12345", "address": "House 1, Mirpur 10, Dhaka", "payment_method": "cod"},
            db, _conv(db))


def test_cannot_cancel_someone_elses_order(db):
    a = _conv(db, "owner-a")
    o = run_tool("create_order", {
        "items": [{"sku": "GG-PB03-BLA", "qty": 1}], "delivery_zone": "inside_dhaka",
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
    out = run_tool("send_product_photos", {"sku": "GG-FN04", "max_photos": 2}, db, _conv(db))
    assert out["sent"] == 2 and len(out[ATTACH_KEY]) == 2
    assert all(abs_path(p).is_file() for p in out[ATTACH_KEY])
    one = run_tool("send_product_photos", {"sku": "gg-fn04-pin"}, db, _conv(db))
    assert 1 <= one["sent"] <= 3 and one["variant"]
    with pytest.raises(ToolError, match="Unknown SKU or product code"):
        run_tool("send_product_photos", {"sku": "NOPE-1"}, db, _conv(db))
