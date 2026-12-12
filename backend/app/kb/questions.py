"""Built-in question bank: what an experienced Bangladeshi f-commerce owner would ask.

These questions appear instantly in the advisor panel (no AI call needed). A question disappears when
the owner answers it (the answer is saved and becomes knowledge for the bot) or when the related
field is filled. The AI advisor adds deeper, product-specific questions on top of these.
"""
import re


def _q(qid, question, why, field=None, options=None):
    return {"id": qid, "question": question, "why": why, "field": field, "options": options or []}


def _empty(v) -> bool:
    return v in (None, "", [], {}) or (isinstance(v, str) and not v.strip())


def _has(text: str, *words) -> bool:
    t = (text or "").lower()
    return any(w in t for w in words)


def product_questions(p: dict, media: list[dict], sections: dict) -> list[dict]:
    name = p.get("name") or "this product"
    cat = f"{p.get('category', '')} {name} {p.get('description', '')}".lower()
    variants = [v for v in p.get("variants") or [] if v.get("active", True)]
    prices = [v.get("price") or 0 for v in variants if v.get("price")]
    delivery = sections.get("delivery", {})
    qs = []

    if _empty(p.get("preorder")) or (p.get("preorder") and _empty(p.get("preorder_days"))):
        qs.append(_q("preorder", f"Should you take pre-orders for {name} when it is out of stock? If yes, how many days until it "
                     "arrives, and how much advance do you take?",
                     "Without a rule the bot can only say 'stock out' and the customer goes to another page. Shops that "
                     "import usually take pre-orders with 30-50% advance.", "preorder",
                     ["Yes, with advance", "Yes, without advance", "No pre-orders"]))
    qs.append(_q("restock", f"How long does restocking {name} take, and what should the bot offer when a variant is out of stock?",
                 "Options: suggest another colour/size, take the customer's number for a restock message, or a pre-order.",
                 None, ["Suggest another variant", "Take number for restock alert", "Offer pre-order", "Just say out of stock"]))
    qs.append(_q("source", f"Where does {name} come from (imported from China/India, local supplier, own production)? "
                 "Do supplies get delayed before Eid or at customs?",
                 "Helps the bot answer 'eta kon desher?' honestly and set expectations during shortages."))
    if p.get("grade") == "Original brand":
        qs.append(_q("authenticity_proof", f"How can a customer verify {name} is original (box, serial/IMEI check, importer sticker, "
                     "brand warranty card)?", "'Original naki copy?' is one of the most common questions on gadget pages."))
    if p.get("grade") == "Master copy / replica":
        qs.append(_q("replica_wording", f"{name} is marked as a master copy. How should the bot describe it when a customer asks "
                     "'original?' Should it avoid using the brand name?",
                     "Selling a copy as original leads to returns, bad reviews and possible legal trouble. Honest wording is safer."))
    if _empty(p.get("returnable")):
        personal = _has(cat, "earbud", "earphone", "headphone", "cosmetic", "cream", "underwear", "innerwear", "lipstick", "perfume")
        qs.append(_q("returnable", f"Can {name} be returned if the customer simply doesn't like it?"
                     + (" Personal-use items like this are often non-returnable once opened, for hygiene." if personal else ""),
                     "The bot must answer return questions per product, not only with the general policy.", "returnable",
                     ["Returnable", "Only if faulty", "Not returnable once opened"]))
    if _has(cat, "glass", "ceramic", "screen", "watch", "phone", "speaker", "fan", "lamp", "bottle", "mirror"):
        qs.append(_q("fragile", f"Is {name} fragile in courier? How do you pack it, and who pays if the courier damages it?",
                     "Courier damage is a common reason for returns; the bot needs to answer 'bhenge gele?'"))
    if p.get("weight_kg") and float(p.get("weight_kg") or 0) > 1 and _empty(p.get("extra_delivery_charge")):
        qs.append(_q("heavy", f"{name} weighs over 1 kg. Couriers charge extra per kg: should the customer pay extra delivery?",
                     "Otherwise the courier's weight charge comes out of your margin.", "extra_delivery_charge"))
    if len({v.get("price") for v in variants}) == 1 and len(variants) > 1:
        qs.append(_q("variant_price", f"All {len(variants)} variants of {name} have the same price. Is that right "
                     "(e.g. bigger sizes often cost more)?", "Wrong variant prices are hard to fix after orders are taken."))
    dims = p.get("options") or []
    if dims and variants:
        combos = 1
        for d in dims:
            combos *= max(1, len(d.get("values") or []))
        if len(variants) < combos:
            qs.append(_q("missing_combos", f"Not every combination of {', '.join(d['name'] for d in dims)} exists for {name}. "
                         "When a customer asks for a missing one, should the bot suggest the nearest available?",
                         "Customers often ask for a colour + size that you don't stock."))
    free_from = delivery.get("free_delivery_from")
    if free_from and prices and min(prices) < float(free_from) <= min(prices) * 1.5:
        qs.append(_q("upsell_free_delivery", f"{name} costs a little under the free-delivery amount (৳{free_from}). Should the bot "
                     "suggest adding a small item to get free delivery?", "A common, polite way to raise order value."))
    qs.append(_q("objections", f"What are the top 3 doubts customers have about {name} (price, durability, quality, battery…) "
                 "and how do you answer them?", "Your own answers make the bot sell like you do."))
    qs.append(_q("alternatives", f"If a customer says {name} is too expensive, is there a cheaper or a premium alternative to suggest?",
                 "A down-sell keeps the customer instead of losing them."))
    if _has(cat, "earbud", "watch", "power bank", "speaker", "charger", "phone", "gadget", "bluetooth"):
        qs.append(_q("compatibility", f"Which devices is {name} compatible with (Android, iPhone, laptop)? Any known limitations?",
                     "'iPhone e cholbe?' is a very common question for gadgets."))
    if _has(cat, "cloth", "shirt", "panjabi", "saree", "kurti", "dress", "shoe", "sandal", "pant", "jeans", "three piece") \
            and _empty(p.get("size_chart")):
        qs.append(_q("size_chart", f"Add a size chart for {name} (chest/length/waist per size). What does the bot say if the size doesn't fit?",
                     "Size problems are the top reason for clothing returns.", "size_chart"))
    if not any(m["kind"] == "video" for m in media):
        qs.append(_q("demo", f"Can customers get a live video call / demo video of {name} before ordering?",
                     "Many BD customers want to 'see it working' before paying the delivery charge."))
    if _empty(p.get("warranty")):
        qs.append(_q("warranty", f"Does {name} have a warranty? How long, and who handles claims (you or a service centre)?",
                     "Gadget buyers always ask 'warranty ache?'", "warranty"))
    return qs


SECTION_QUESTIONS = {
    "shop": [
        ("social_proof", "Do you have customer reviews or delivery screenshots the bot can mention as proof that the page is genuine?",
         "New customers often ask 'apnara ki real?' before paying an advance."),
        ("website", "Do you also sell on a website, Daraz or another marketplace? Should the bot mention it?", ""),
    ],
    "delivery": [
        ("eid_delays", "During Eid, hartal, floods or courier strikes, what should the bot promise about delivery time?",
         "Promising 2 days during Eid creates angry customers."),
        ("specific_date", "Can a customer ask for delivery on a specific date or time (e.g. a gift)?", ""),
        ("pickup", "Can customers collect from your shop or from the courier's hub (point delivery)? Is it cheaper?", ""),
        ("partial", "If a multi-item order has one item out of stock, do you send the rest now or wait?", ""),
        ("address_change", "Can the delivery address be changed after dispatch? What does it cost?", ""),
    ],
    "payment": [
        ("wrong_send", "If a customer sends the advance to the wrong number or the wrong amount, what happens?",
         "This happens often with bKash Send Money; the bot needs a clear answer."),
        ("third_party_payer", "Do you accept the advance from someone else's bKash (a relative's account)?", ""),
        ("when_number", "When should the bot share the payment number: right away or only after the order summary is confirmed?",
         "Sharing it too early invites payments for orders that were never confirmed."),
        ("send_money_fee", "For bKash/Nagad 'Send Money', who pays the fee?", ""),
    ],
    "order_process": [
        ("no_answer_call", "If the customer doesn't pick up the confirmation call, how many times do you try and when do you cancel?", ""),
        ("edit_order", "Until when can a customer change the item, colour, quantity or address?", ""),
        ("order_sms", "Does the customer get an order confirmation SMS or message with the order code?", ""),
    ],
    "returns": [
        ("unboxing_video", "Do you require an unboxing video for damage or missing-item claims? If yes, the bot must tell customers "
         "BEFORE delivery.", "Many BD shops require it, but a rule customers only hear about after delivery causes disputes."),
        ("courier_no_open", "Some couriers don't allow opening the parcel before payment. How do you handle 'ami age check korte chai'?", ""),
        ("return_pickup", "Do you arrange a return pickup by courier, or must the customer send it back?", ""),
    ],
    "refunds": [
        ("refund_number", "Is the refund sent only to the number that paid, or to any number the customer gives?",
         "Sending to a different number is a common fraud trick."),
        ("refund_approval", "Who approves refunds, and how does the customer get updates?", ""),
    ],
    "cancellation": [
        ("blacklist", "A customer refuses the parcel at the door without reason. Do you block the number or ask for advance next time?",
         "Refused parcels cost you the delivery charge both ways."),
    ],
    "warranty": [
        ("battery_cover", "Is the battery covered the same way as the rest of the product (power banks, watches, earbuds)?", ""),
        ("no_receipt", "Can a customer claim warranty without the box or receipt (only the order phone number)?", ""),
    ],
    "offers": [
        ("campaigns", "Will you run campaigns (Eid, 11.11, Pohela Boishakh, Black Friday)? Who updates the offer and its end date here?",
         "The bot must never announce an expired offer."),
        ("free_gift", "Do you give a free gift with some orders? Which ones?", ""),
    ],
    "support": [
        ("after_hours", "Outside business hours, should the bot answer and take orders, or only collect details for the morning?", ""),
        ("abuse", "What should the bot do with abusive or vulgar messages?", ""),
        ("voice", "When a customer sends a voice message, should the bot ask them to type, or pass it to a human?", ""),
    ],
}


def section_questions(key: str, data: dict) -> list[dict]:
    qs = [_q(qid, q, why) for qid, q, why in SECTION_QUESTIONS.get(key, [])]
    if key == "delivery" and _empty(data.get("remote_areas")):
        qs.append(_q("remote", "Do you deliver to remote areas (hill tracts, islands, char areas)? Extra time or charge?", "", "remote_areas"))
    if key == "payment" and "Cash on delivery" in (data.get("methods") or []) and _empty(data.get("cod_max")):
        qs.append(_q("cod_limit", "Is there a maximum order value for cash on delivery? High-value COD orders are risky.", "", "cod_max"))
    if key == "faq" and len(data.get("items") or []) < 20:
        qs.append(_q("real_questions", "Can you export your old Messenger chats? The 30 most common real questions make the best FAQ.", ""))
    return qs


def open_questions(qs: list[dict], answers: list[dict]) -> list[dict]:
    done = {a["id"] for a in answers or []}
    return [q for q in qs if q["id"] not in done]


def slug(text: str) -> str:
    s = re.sub(r"[^a-zA-Z0-9]+", "-", (text or "").strip().lower()).strip("-")
    return s[:40] or "item"
