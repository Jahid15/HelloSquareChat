"""Loads products.json into the database (insert new SKUs, keep stock/price edits made in the dashboard)."""
from sqlalchemy import select

from .db import SessionLocal
from .models import Product
from .rag.knowledge import load_shop, product_media


def seed_products() -> int:
    added = 0
    with SessionLocal() as db:
        for p in load_shop()["products"]:
            images, _ = product_media(p["sku"])
            image = "/media/" + images[0].relative_to(images[0].parents[3]).as_posix() if images else None
            row = db.scalar(select(Product).where(Product.sku == p["sku"]))
            if row:
                row.image = image or row.image
                continue
            db.add(Product(
                sku=p["sku"], name=p["name"], name_bn=p.get("name_bn"), category=p.get("category"),
                price=p["price"], regular_price=p.get("regular_price"), stock=p.get("stock", 0),
                colors=p.get("colors", []), warranty=p.get("warranty"), specs=p.get("specs", {}),
                description=p.get("description"), image=image,
            ))
            added += 1
        db.commit()
    return added
