"""The knowledge-base form definition: every section, every field, what is required.

The dashboard renders its forms from this file (GET /api/admin/kb/schema), and the completeness
checklist uses the same rules, so adding a field here adds it everywhere.

Field types: text, textarea, number, money, bool, select, multiselect, tags, table, qa_list, keyvalue.
"""

COURIERS = ["Steadfast", "Pathao", "RedX", "Paperfly", "eCourier", "Sundarban Courier", "SA Paribahan",
            "Janani Courier", "Own delivery rider", "Sundarban (condition)"]


def f(key, label, type="text", required=False, recommended=False, help="", placeholder="", options=None,
      columns=None, unit=""):
    return {k: v for k, v in dict(key=key, label=label, type=type, required=required, recommended=recommended,
                                  help=help, placeholder=placeholder, options=options, columns=columns,
                                  unit=unit).items() if v not in (None, "", False) or k in ("required",)}


SECTIONS = [
    {
        "key": "shop", "title": "Shop profile", "icon": "🏪",
        "description": "Who you are. The bot uses this to introduce the shop and answer 'where are you?', 'are you real?'.",
        "fields": [
            f("name", "Shop name (English)", required=True, placeholder="HelloSquareChat"),
            f("name_bn", "Shop name (Bangla)", recommended=True, placeholder="হ্যালোস্কয়ার চ্যাট"),
            f("tagline", "Tagline", placeholder="Original gadgets, cash on delivery all over Bangladesh"),
            f("about", "About the shop", "textarea", recommended=True,
              help="2-4 lines: what you sell, since when, why customers should trust you."),
            f("categories", "Product categories", "tags", required=True, placeholder="Gadgets, Audio, Home"),
            f("facebook_page", "Facebook page link", required=True, placeholder="https://facebook.com/yourpage"),
            f("whatsapp", "WhatsApp number", recommended=True, placeholder="01XXXXXXXXX"),
            f("hotline", "Hotline / call number", required=True, placeholder="01XXXXXXXXX"),
            f("email", "Email"),
            f("physical_store", "Has a physical shop customers can visit", "bool"),
            f("address", "Shop / office address", "textarea", recommended=True,
              help="Customers trust pages with a real address. Leave out if you work from home."),
            f("business_hours", "Business hours", required=True, placeholder="Every day 10 AM - 10 PM, Friday 3 PM - 10 PM"),
            f("established", "Running since (year)", placeholder="2021"),
            f("trade_license", "Trade license / registration", help="Number or 'in process'. Adds trust; never shown if empty."),
            f("authenticity_claim", "Authenticity statement", "select", required=True,
              options=["All products are original brand products",
                       "Mix of original and non-brand products, clearly labelled per product",
                       "Non-brand / generic products only",
                       "Not stated"]),
        ],
    },
    {
        "key": "delivery", "title": "Delivery", "icon": "🚚",
        "description": "Zones, charges and times. Delivery charges for orders are computed from this table, never by the AI.",
        "fields": [
            f("zones", "Delivery zones", "table", required=True,
              help="One row per zone. The bot picks the zone from the customer's address.",
              columns=[{"key": "zone", "label": "Zone", "type": "text", "placeholder": "Inside Dhaka"},
                       {"key": "areas", "label": "Areas covered", "type": "text", "placeholder": "Dhaka city corporation areas"},
                       {"key": "charge", "label": "Charge (৳)", "type": "money"},
                       {"key": "days", "label": "Time (days)", "type": "text", "placeholder": "1-2"},
                       {"key": "cod", "label": "COD available", "type": "bool"}]),
            f("free_delivery_from", "Free delivery from order value", "money", recommended=True, unit="৳",
              help="Leave empty if there is no free delivery."),
            f("couriers", "Courier partners", "multiselect", required=True, options=COURIERS),
            f("dispatch_cutoff", "Same-day dispatch cut-off", recommended=True, placeholder="Orders confirmed before 5 PM ship today"),
            f("same_day", "Same-day delivery inside Dhaka", "bool"),
            f("same_day_charge", "Same-day delivery charge", "money", unit="৳"),
            f("tracking", "Customers get a tracking link / SMS", "bool", recommended=True),
            f("weight_extra", "Extra charge per kg above 1 kg", "money", unit="৳",
              help="Couriers charge by weight; heavy items need this."),
            f("remote_areas", "Remote areas / upazila delivery", "textarea",
              placeholder="Hill tracts, islands: extra 2-3 days, point delivery from courier hub"),
            f("failed_delivery", "If the customer can't be reached / refuses at the door", "textarea", required=True,
              help="How many call attempts? Does the customer still pay the delivery charge?"),
            f("holidays", "Delivery off days / Eid schedule", "textarea"),
        ],
    },
    {
        "key": "payment", "title": "Payment", "icon": "💳",
        "description": "How customers pay and when an advance is needed.",
        "fields": [
            f("methods", "Payment methods", "multiselect", required=True,
              options=["Cash on delivery", "bKash", "Nagad", "Rocket", "Upay", "Card (SSLCommerz etc.)", "Bank transfer"]),
            f("bkash_number", "bKash number", placeholder="01XXXXXXXXX"),
            f("bkash_type", "bKash account type", "select", options=["Personal (Send Money)", "Merchant (Payment)", "Agent (Cash In)"]),
            f("nagad_number", "Nagad number"),
            f("rocket_number", "Rocket number"),
            f("advance_rule", "Advance payment rule", "select", required=True,
              options=["No advance, full cash on delivery",
                       "Delivery charge in advance outside Dhaka",
                       "Delivery charge in advance for all orders",
                       "Percentage of order in advance",
                       "Full payment in advance"]),
            f("advance_percent", "Advance percentage (if percentage rule)", "number", unit="%"),
            f("advance_above", "Orders above this amount need advance", "money", unit="৳",
              help="Many shops ask a partial advance for expensive orders to stop fake orders."),
            f("cod_max", "Maximum order value for COD", "money", unit="৳"),
            f("proof_required", "Proof needed for advance payment", "multiselect",
              options=["Transaction ID", "Last 4 digits of sender number", "Screenshot", "Sender number"]),
            f("payment_confirmation", "How fast an advance is confirmed", placeholder="Within 30 minutes during business hours"),
            f("cod_fee_note", "Who pays the courier's COD fee", "textarea", placeholder="Included in the delivery charge"),
            f("fraud_check", "Fraud check: reported numbers must pay in advance", "bool", recommended=True,
              help="Before an order, the phone number is checked against the fraud list (Customers page) and "
                   "earlier returned / refused orders."),
            f("reported_advance", "Advance for a reported number", "select",
              options=["Full payment in advance", "Delivery charge in advance"]),
        ],
    },
    {
        "key": "order_process", "title": "Order process", "icon": "📝",
        "description": "What the bot must collect and what happens after an order.",
        "fields": [
            f("required_info", "Information required for an order", "multiselect", required=True,
              options=["Full name", "Mobile number", "Alternative number", "Full address", "District", "Thana / upazila",
                       "Landmark", "Email"]),
            f("confirmation_method", "How orders are confirmed", "select", required=True,
              options=["Phone call", "SMS", "Messenger / WhatsApp message", "No confirmation (auto)"]),
            f("confirmation_time", "When confirmation happens", placeholder="Within 2 hours, 10 AM - 9 PM"),
            f("fake_order_measures", "Fake order prevention", "textarea", recommended=True,
              help="Call verification? Blacklisting numbers that refused before? Advance for repeat refusers?"),
            f("max_qty", "Maximum quantity per order (retail)", "number"),
            f("preorder", "Pre-orders accepted", "bool"),
            f("preorder_terms", "Pre-order terms", "textarea", placeholder="Arrives in 10-15 days, 50% advance"),
            f("invoice", "Invoice / receipt given", "bool"),
        ],
    },
    {
        "key": "returns", "title": "Returns & exchange", "icon": "↩️",
        "description": "When a product can come back, and who pays.",
        "fields": [
            f("open_box_check", "Customer can open and check in front of the delivery man", "bool", recommended=True),
            f("return_window_days", "Return / replacement window", "number", required=True, unit="days"),
            f("accepted_reasons", "Accepted return reasons", "multiselect", required=True,
              options=["Damaged on arrival", "Wrong product / colour / size", "Missing parts", "Not as described",
                       "Manufacturing fault within window", "Size doesn't fit", "Change of mind"]),
            f("change_of_mind", "Change of mind returns", "select", required=True,
              options=["Not accepted", "Accepted, customer pays delivery both ways", "Accepted free"]),
            f("return_shipping", "Who pays return delivery when it's the shop's fault", "select",
              options=["Shop pays", "Shared", "Customer pays"]),
            f("conditions", "Return conditions", "textarea", required=True,
              placeholder="Unused, with box, tags and all accessories"),
            f("proof_required", "Proof needed for a claim", "multiselect", recommended=True,
              options=["Photo of the problem", "Unboxing video", "Order number / invoice", "Original box"]),
            f("non_returnable", "Items that can't be returned", "textarea"),
            f("how_to_request", "How to request a return", "textarea", required=True),
            f("exchange_allowed", "Exchange (size / colour) allowed", "bool"),
            f("exchange_terms", "Exchange terms and charge", "textarea"),
        ],
    },
    {
        "key": "refunds", "title": "Refunds", "icon": "💸",
        "description": "How and when money goes back.",
        "fields": [
            f("refund_methods", "Refund methods", "multiselect", required=True,
              options=["bKash", "Nagad", "Rocket", "Bank transfer", "Store credit / voucher", "Cash at shop"]),
            f("refund_days", "Refund time after the product reaches the shop", required=True, placeholder="3-5 working days"),
            f("delivery_charge_refund", "Is the delivery charge refunded?", "select", required=True,
              options=["Yes, always", "Only if it was the shop's fault", "No"]),
            f("advance_on_cancel", "Advance refund when the customer cancels before dispatch", "select", required=True,
              options=["Full refund", "Refund minus transaction fee", "Kept as store credit", "Not refunded"]),
            f("deductions", "Deductions", "textarea", placeholder="bKash cash-out fee is deducted"),
            f("conditions", "Refund conditions", "textarea"),
        ],
    },
    {
        "key": "cancellation", "title": "Cancellation", "icon": "✖️",
        "description": "Cancelling before and after dispatch.",
        "fields": [
            f("before_dispatch", "Cancel before dispatch", "select", required=True, options=["Free", "Fee applies"]),
            f("after_dispatch", "Cancel after dispatch", "textarea", required=True,
              placeholder="Customer pays the delivery charge; refuse at the door counts as cancellation"),
            f("how_to_cancel", "How to cancel", "textarea", placeholder="Message us with the order code"),
            f("repeat_refusers", "Customers who refused before", "textarea",
              help="E.g. advance required for numbers that refused a parcel."),
        ],
    },
    {
        "key": "warranty", "title": "Warranty", "icon": "🛡️",
        "description": "General warranty rules. Per-product periods are set on each product.",
        "fields": [
            f("type", "Warranty type", "select", options=["Replacement", "Repair / service", "Replacement then repair", "No warranty"]),
            f("claim_process", "How to claim", "textarea", recommended=True),
            f("service_location", "Where claims are handled", placeholder="Hatirpool shop, or courier to us"),
            f("courier_cost", "Who pays courier for warranty claims", "select", options=["Shop", "Customer", "Customer one way, shop return"]),
            f("voids_warranty", "What voids the warranty", "textarea", recommended=True,
              placeholder="Physical damage, water damage, broken seal"),
        ],
    },
    {
        "key": "offers", "title": "Offers & pricing", "icon": "🏷️",
        "description": "Discounts the bot may mention. The bot never gives discounts that aren't listed here.",
        "fields": [
            f("negotiation", "Price negotiation", "select", required=True,
              options=["Fixed price, no bargaining", "Small discount allowed by a human only", "Bulk discounts only"]),
            f("current_offers", "Current offers", "table",
              columns=[{"key": "offer", "label": "Offer", "type": "text"},
                       {"key": "details", "label": "Details", "type": "text"},
                       {"key": "valid_till", "label": "Valid till", "type": "text"}]),
            f("coupons", "Coupon codes", "table",
              columns=[{"key": "code", "label": "Code", "type": "text"},
                       {"key": "discount", "label": "Discount", "type": "text"},
                       {"key": "conditions", "label": "Conditions", "type": "text"},
                       {"key": "valid_till", "label": "Valid till", "type": "text"}]),
            f("combo", "Combo / bundle offers", "textarea"),
        ],
    },
    {
        "key": "wholesale", "title": "Wholesale", "icon": "📦",
        "description": "Bulk buyers and resellers. The bot hands these to a human.",
        "fields": [
            f("available", "Wholesale available", "bool"),
            f("min_qty", "Minimum quantity", "number"),
            f("contact", "Wholesale contact"),
            f("terms", "Terms", "textarea"),
        ],
    },
    {
        "key": "support", "title": "Bot behaviour & support", "icon": "🤖",
        "description": "How the AI talks, and when it must call a human.",
        "fields": [
            f("bot_name", "Assistant name", placeholder="HelloSquare Assistant"),
            f("tone", "Tone", "select", required=True,
              options=["Friendly and respectful (apni)", "Formal", "Casual (tumi)"]),
            f("greeting", "Greeting for new customers", "textarea", placeholder="Assalamu alaikum! HelloSquareChat e apnake shagotom..."),
            f("disclose_ai", "Tell customers they are chatting with an AI assistant", "bool", recommended=True),
            f("human_hours", "When humans reply", required=True, placeholder="10 AM - 10 PM"),
            f("response_promise", "Human response time promise", placeholder="Within 1 hour during business hours"),
            f("handover_topics", "Always hand over to a human for", "multiselect", required=True,
              options=["Complaints", "Returns and refunds", "Wholesale", "Bargaining", "Payment problems",
                       "Angry customer", "Custom / bulk requests", "Legal or police matters"]),
            f("never_say", "Things the bot must never say or promise", "textarea", recommended=True,
              placeholder="Never promise delivery dates on Eid; never confirm stock of items not listed"),
        ],
    },
    {
        "key": "faq", "title": "FAQ", "icon": "❓",
        "description": "Real questions customers ask, with your answers. Write questions the way customers write them.",
        "fields": [
            f("items", "Questions and answers", "qa_list", required=True,
              help="Aim for 20+. Copy real questions from your Messenger inbox."),
        ],
    },
]

COMMON_FIELDS = [
    f("custom_fields", "Custom fields", "keyvalue", help="Anything not covered above: label and value."),
    f("notes", "Notes for the AI", "textarea", help="Extra instructions or context for the assistant about this topic."),
]

PRODUCT_FIELDS = [
    f("name", "Product name (English)", required=True),
    f("name_bn", "Product name (Bangla)", recommended=True),
    f("status", "Status", "select", required=True, options=["draft", "active", "archived"],
      help="Only active products are sold by the bot."),
    f("category", "Category", required=True),
    f("brand", "Brand"),
    f("model", "Model"),
    f("grade", "Product type", "select", required=True,
      options=["Original brand", "Imported non-brand", "Local made", "Master copy / replica", "Other"],
      help="Be honest: customers return products that aren't what they expected."),
    f("short_description", "Short description (1-2 lines)", "textarea", required=True),
    f("description", "Full description", "textarea", recommended=True),
    f("aliases", "What customers call it", "tags", recommended=True,
      help="Bangla, Banglish and English names and misspellings: 'ফ্যান', 'charger fan', 'mini fan'."),
    f("specs", "Specifications", "keyvalue", recommended=True),
    f("in_box", "In the box", "tags"),
    f("warranty", "Warranty", recommended=True, placeholder="6 months service warranty"),
    f("usage", "How to use / care", "textarea"),
    f("size_chart", "Size chart / measurements", "textarea", help="For clothing and shoes, chest/length per size."),
    f("weight_kg", "Weight (kg, packed)", "number"),
    f("extra_delivery_charge", "Extra delivery charge for this product", "money", unit="৳"),
    f("returnable", "Returnable", "bool"),
    f("preorder", "Pre-order product", "bool"),
    f("preorder_days", "Pre-order arrival time", placeholder="10-15 days"),
]

MEDIA_RULES = {"min_images_per_variant": 3, "good_images_per_variant": 6, "videos_per_product": 1}


def section(key: str) -> dict | None:
    return next((s for s in SECTIONS if s["key"] == key), None)


def _filled(v) -> bool:
    if v is None:
        return False
    if isinstance(v, str):
        return bool(v.strip())
    if isinstance(v, (list, dict)):
        return len(v) > 0
    if isinstance(v, bool):
        return True
    return True


def check_section(key: str, data: dict) -> list[dict]:
    """Deterministic checklist items for one section: missing required / recommended fields."""
    s = section(key)
    out = []
    for fd in s["fields"]:
        if fd.get("required") and not _filled(data.get(fd["key"])):
            out.append({"level": "missing", "field": fd["key"], "text": f"{fd['label']} is required"})
        elif fd.get("recommended") and not _filled(data.get(fd["key"])):
            out.append({"level": "recommended", "field": fd["key"], "text": f"{fd['label']} is recommended"})
    if key == "delivery":
        for i, z in enumerate(data.get("zones") or []):
            if not str(z.get("zone", "")).strip() or z.get("charge") in (None, ""):
                out.append({"level": "missing", "field": "zones", "text": f"Zone row {i + 1} needs a name and a charge"})
    if key == "payment":
        methods = data.get("methods") or []
        for m, fk in (("bKash", "bkash_number"), ("Nagad", "nagad_number"), ("Rocket", "rocket_number")):
            if m in methods and not _filled(data.get(fk)):
                out.append({"level": "missing", "field": fk, "text": f"{m} is accepted but its number is empty"})
        if (data.get("advance_rule") or "").startswith("Percentage") and not data.get("advance_percent"):
            out.append({"level": "missing", "field": "advance_percent", "text": "Advance percentage is empty"})
    if key == "faq":
        n = len(data.get("items") or [])
        if 0 < n < 15:
            out.append({"level": "recommended", "field": "items", "text": f"Only {n} FAQ entries; aim for 20+"})
    return out


def check_product(p: dict, media: list[dict]) -> list[dict]:
    out = []
    for fd in PRODUCT_FIELDS:
        if fd.get("required") and not _filled(p.get(fd["key"])):
            out.append({"level": "missing", "field": fd["key"], "text": f"{fd['label']} is required"})
        elif fd.get("recommended") and not _filled(p.get(fd["key"])):
            out.append({"level": "recommended", "field": fd["key"], "text": f"{fd['label']} is recommended"})
    aliases = p.get("aliases") or []
    if aliases and not any(any("ঀ" <= ch <= "৿" for ch in a) for a in aliases):
        out.append({"level": "recommended", "field": "aliases", "text": "Add Bangla-script names customers use"})
    variants = [v for v in p.get("variants") or [] if v.get("active", True)]
    if not variants:
        out.append({"level": "missing", "field": "variants", "text": "Add at least one variant with a price"})
    shared_imgs = sum(1 for m in media if m["kind"] == "image" and not m.get("variant_id") and m["status"] != "error")
    for v in variants:
        label = v.get("sku") or "variant"
        if not v.get("price"):
            out.append({"level": "missing", "field": "variants", "text": f"{label}: price is empty"})
        if v.get("stock") in (None, ""):
            out.append({"level": "missing", "field": "variants", "text": f"{label}: stock is empty"})
        imgs = shared_imgs + sum(1 for m in media if m["kind"] == "image" and m.get("variant_id") == v.get("id")
                                 and m["status"] != "error")
        if imgs < MEDIA_RULES["min_images_per_variant"]:
            out.append({"level": "missing", "field": "media",
                        "text": f"{label}: {imgs} photo(s); at least {MEDIA_RULES['min_images_per_variant']} needed for recognition"})
        elif imgs < MEDIA_RULES["good_images_per_variant"]:
            out.append({"level": "recommended", "field": "media",
                        "text": f"{label}: {imgs} photos; {MEDIA_RULES['good_images_per_variant']}+ from different angles is better"})
    if not any(m["kind"] == "video" for m in media):
        out.append({"level": "recommended", "field": "media",
                    "text": "No product video: customers often send screenshots of videos"})
    for m in media:
        if m["status"] == "needs_attention":
            out.append({"level": "recommended", "field": "media", "text": f"File '{m['original_name']}' needs attention"})
    return out


def score(items: list[dict]) -> int:
    """0-100: missing items cost more than recommended ones."""
    penalty = sum(12 if i["level"] == "missing" else 4 for i in items)
    return max(0, 100 - penalty)


# Words customers use (English, Banglish, Bangla) that point to a policy section. The retriever always
# adds the section when one of these appears, because short Bangla/Banglish questions embed poorly.
SECTION_KEYWORDS = {
    "delivery": ["delivery", "deliveri", "dilivery", "courier", "kuriar", "pathao", "steadfast", "koto din",
                 "kobe pabo", "charge", "ডেলিভারি", "কুরিয়ার", "চার্জ", "কত দিন", "কবে পাব", "dhakar baire", "ঢাকার বাইরে"],
    "payment": ["cod", "cash on", "bkash", "bikash", "nagad", "rocket", "advance", "payment", "ক্যাশ অন", "বিকাশ",
                "নগদ", "অ্যাডভান্স", "এডভান্স", "পেমেন্ট", "টাকা আগে"],
    "returns": ["return", "ferot", "fert", "replace", "exchange", "change kore", "kharap", "nosto", "check kore",
                "dekhe", "ফেরত", "রিটার্ন", "পরিবর্তন", "খারাপ", "নষ্ট", "দেখে", "চেক"],
    "refunds": ["refund", "taka ferot", "রিফান্ড", "টাকা ফেরত"],
    "cancellation": ["cancel", "baad", "বাতিল", "ক্যানসেল"],
    "warranty": ["warranty", "waranty", "guarantee", "ওয়ারেন্টি", "গ্যারান্টি"],
    "order_process": ["order", "kivabe", "kibhabe", "how to buy", "kinbo", "অর্ডার", "কিভাবে", "কীভাবে", "কিনব"],
    "offers": ["discount", "offer", "coupon", "dam kom", "kom hobe", "ছাড়", "অফার", "কুপন", "কম হবে"],
    "wholesale": ["wholesale", "paikari", "bulk", "পাইকারি", "হোলসেল"],
    "shop": ["address", "thikana", "shop kothay", "kothay", "ঠিকানা", "দোকান", "কোথায়", "open", "khola"],
}
