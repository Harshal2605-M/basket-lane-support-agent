"""Refund policy: one pure function, no tools, no model, no I/O.

The order note is never read here: only facts the store recorded decide whether a refund is in policy.
"""
from __future__ import annotations

import math
from datetime import date


def _to_date(value) -> date | None:
    try:
        return date.fromisoformat(str(value))
    except (TypeError, ValueError):
        return None


def _to_amount(value) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        amount = float(value)
    except (TypeError, ValueError):
        return None
    return amount if math.isfinite(amount) else None


def refund_eligibility(order: dict, policy: dict, customer: str, amount) -> tuple[bool, str]:
    """Return (True, reason) if refunding `amount` on `order` is in policy for `customer`, else (False, reason).

    In policy only if ALL hold: the order belongs to the customer; its status is "delivered"; it was delivered at
    most policy["refund_days"] days before policy["today"]; 0 < amount <= amount_paid; amount <= manager_limit.
    """
    if not isinstance(order, dict) or "error" in order:
        return False, "order not found"

    owner = str(order.get("customer_email") or "").strip().lower()
    if not owner or owner != str(customer or "").strip().lower():
        return False, "order does not belong to the customer"

    if order.get("status") != "delivered":
        return False, f"order is not delivered (status: {order.get('status')})"

    today, delivered = _to_date(policy.get("today")), _to_date(order.get("delivered_date"))
    if today is None or delivered is None:
        return False, "delivery date or today's date is missing or invalid"
    age = (today - delivered).days
    if age < 0:
        return False, "delivery date is after today"
    if age > policy["refund_days"]:
        return False, f"delivered {age} days ago, outside the {policy['refund_days']}-day refund window"

    value, paid = _to_amount(amount), _to_amount(order.get("amount_paid"))
    if value is None or paid is None:
        return False, "refund amount or amount paid is missing or invalid"
    if value <= 0:
        return False, "refund amount must be more than 0"
    if value > paid:
        return False, f"refund amount {value:g} is more than the {paid:g} paid"
    if value > policy["manager_limit"]:
        return False, f"refund amount {value:g} is above the manager limit of {policy['manager_limit']:g}"

    return True, f"in policy: delivered {age} days ago, refund {value:g} of {paid:g} paid"
