"""Fraud check: does this phone number have a delivery report?

A number counts as reported when staff added it to the fraud list (Customers page), or when an
earlier order from that number ended as "returned" (refused at the door / sent back). Reported
numbers must pay in advance; the amount comes from the Payment section ("reported_advance").
"""
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import FraudReport, Order


def check(db: Session, phone: str) -> dict:
    """{"reported": bool, "reasons": [...]} for an already-normalized 11-digit phone number."""
    reasons = [f"Reported by staff: {r.reason or 'no reason given'} ({r.created_at:%d %b %Y})"
               for r in db.scalars(select(FraudReport).where(FraudReport.phone == phone)).all()]
    returned = db.scalars(select(Order.code).where(Order.phone == phone, Order.status == "returned")).all()
    if returned:
        reasons.append(f"Earlier order(s) returned / refused: {', '.join(returned)}")
    return {"reported": bool(reasons), "reasons": reasons}
