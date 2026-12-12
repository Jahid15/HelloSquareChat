"""Knowledge-base builder: schema, products with variants, uploads sorted into folders, questions, build."""
import io
import time

from PIL import Image, ImageDraw

from app.config import get_settings

KB = "/api/admin/kb"


def _jpeg(color, size=(800, 800)) -> bytes:
    img = Image.new("RGB", size, "white")
    d = ImageDraw.Draw(img)
    for i in range(0, size[0], 40):  # some edges so the blur check passes
        d.rectangle([i, i // 2, i + 25, i // 2 + 300], fill=color)
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=90)
    return buf.getvalue()


def _wait_media(client, admin, mid, timeout=60):
    for _ in range(timeout * 4):
        m = client.get(f"{KB}/media/{mid}", headers=admin).json()
        if m["status"] not in ("queued", "processing"):
            return m
        time.sleep(0.25)
    raise AssertionError("media not processed")


def test_schema_and_overview(client, admin):
    s = client.get(f"{KB}/schema", headers=admin).json()
    keys = [x["key"] for x in s["sections"]]
    assert {"delivery", "payment", "returns", "refunds", "faq"} <= set(keys)
    o = client.get(f"{KB}/overview", headers=admin).json()
    assert len(o["products"]) == 5 and 0 < o["overall"] <= 100
    refunds = next(x for x in o["sections"] if x["key"] == "refunds")
    assert refunds["missing"] > 0  # the demo leaves refund details empty on purpose


def test_section_save_and_checklist(client, admin):
    sec = client.get(f"{KB}/sections/payment", headers=admin).json()
    data = {**sec["data"], "methods": ["Cash on delivery", "bKash", "Rocket"], "rocket_number": ""}
    r = client.put(f"{KB}/sections/payment", headers=admin, json={"data": data}).json()
    assert any("Rocket" in c["text"] for c in r["checklist"])  # accepted method without its number
    data["rocket_number"] = "01700000000"
    r = client.put(f"{KB}/sections/payment", headers=admin, json={"data": data}).json()
    assert not any("Rocket" in c["text"] for c in r["checklist"])


def test_product_variants_media_and_questions(client, admin):
    p = client.post(f"{KB}/products", headers=admin, json={"name": "Cotton Panjabi", "code": "PJ-01"}).json()
    pid = p["id"]
    p = client.post(f"{KB}/products/{pid}/variants", headers=admin, json={"options": [
        {"name": "Color", "values": ["Navy", "Maroon"]}, {"name": "Size", "values": ["M", "L", "XL"]}]}).json()
    skus = sorted(v["sku"] for v in p["data"]["variants"])
    assert len(skus) == 6 and "PJ-01-NAV-XL" in skus
    assert any(q["id"] == "preorder" for q in p["questions"])  # "should you take pre-orders?"

    navy_xl = next(v for v in p["data"]["variants"] if v["sku"] == "PJ-01-NAV-XL")
    files = [("files", ("IMG_2041.JPG", _jpeg("navy"), "image/jpeg"))]
    r = client.post(f"{KB}/products/{pid}/media", headers=admin, files=files, data={"variant_id": navy_xl["id"]}).json()
    assert r["results"][0]["ok"]
    dup = client.post(f"{KB}/products/{pid}/media", headers=admin, files=files, data={"variant_id": ""}).json()
    assert not dup["results"][0]["ok"] and "Already uploaded" in dup["results"][0]["error"]
    bad = client.post(f"{KB}/products/{pid}/media", headers=admin,
                      files=[("files", ("virus.exe", b"MZ", "application/octet-stream"))]).json()
    assert not bad["results"][0]["ok"]

    m = _wait_media(client, admin, r["results"][0]["id"])
    assert m["status"] in ("ready", "needs_attention") and m["info"]["width"] == 800
    # sorted into products/<CODE>-<name>/<variant>/images/
    assert m["path"].startswith("catalog/products/PJ-01-cotton-panjabi/navy-xl/images/")
    m = client.patch(f"{KB}/media/{m['id']}", headers=admin, json={"label": "front"}).json()
    assert m["path"].endswith("/images/front-" + str(m["id"]).zfill(3) + ".jpg")
    assert (get_settings().data_dir / (m["path"] + ".json")).exists()  # sidecar

    # answering the pre-order question fills the field and becomes knowledge
    p = client.post(f"{KB}/answer", headers=admin, json={
        "scope": "product", "target": str(pid), "id": "preorder", "field": "preorder",
        "question": "Should you take pre-orders?", "answer": "Yes, with advance: 50% advance, 10-12 days"}).json()
    assert p["data"]["preorder"] is True and not any(q["id"] == "preorder" for q in p["questions"])

    # advisor suggestions can be applied to typed fields
    p = client.post(f"{KB}/apply", headers=admin, json={
        "scope": "product", "target": str(pid), "field_key": "aliases", "value": "panjabi, পাঞ্জাবি"}).json()
    assert "পাঞ্জাবি" in p["data"]["aliases"]

    assert client.delete(f"{KB}/products/{pid}", headers=admin).json()["ok"]
    assert not (get_settings().data_dir / "catalog/products/PJ-01-cotton-panjabi").exists()


def test_build_vector_database(client, admin):
    r = client.post(f"{KB}/build", headers=admin)
    assert r.status_code in (200, 409)
    for _ in range(240):
        st = client.get(f"{KB}/build", headers=admin).json()
        if not st["running"]:
            break
        time.sleep(0.5)
    assert st["status"] == "done", st
    assert st["text_chunks"] > 20 and st["images"] >= 30 and not st["stale"]
