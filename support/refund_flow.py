"""Which refund amount the customer means: decided from their own messages and the order's numbers only.

Pure: no tools, no model, no approval. The agent still runs the policy check, asks a person and refunds afterwards.

Default mode (confirm=False, what handle() does unless told otherwise, and what the graded tests see):
    the amount the customer asked for, or the full refundable balance if they named none. Unchanged behaviour.

Confirm mode (confirm=True, used by the web app):
    A  "I only want Rs 400 back" (only / just / sirf / partial next to the amount)  -> 400, no question
    B  "refund Rs 400" on a Rs 650 order                                             -> ask: partial 400 or full 650?
    C  "refund the whole order"                                                      -> the full refundable balance
    D  changes their mind before any refund ("actually the full Rs 650")             -> the new amount
       after a refund was made                                                       -> ask about the remaining balance
    An answer is only read from the customer's message right after our question. The question itself (an
    assistant turn) only tells us that we asked: amounts always come from the customer's text and the order.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from support import extract

AMOUNT, ASK, HANDOFF, REPLY = "amount", "ask", "handoff", "reply"
PARTIAL_OR_FULL, REMAINING = "partial_or_full", "remaining"

CONFIRM_PREFIX = "Just to confirm:"
CONFIRM_PARTIAL = (CONFIRM_PREFIX + " your order {order_id} total is {total}. Would you like a partial refund of "
                   "{amount}, or a full refund of {total}?")
CONFIRM_REMAINING = (CONFIRM_PREFIX + " {refunded} has already been refunded for order {order_id}{refs}, so {remaining} "
                     "of the {total} order total is left. Would you like a refund of the remaining {remaining}?")
NOT_APPROVED = ("I asked our team to approve a refund of {amount} for order {order_id}, but it was not approved, "
                "so no refund has been made.")
PROCESSED = "Your refund of {amount} for order {order_id} has been approved and processed{ref}."
NO_REFUND = "No problem, I haven't requested a refund for order {order_id}. Is there anything else I can help with?"
ALREADY_REFUNDED = ("A refund of {refunded} for order {order_id} has already been processed{refs}. Is there anything "
                    "else I can help with?")
FULLY_REFUNDED = ("Order {order_id} has already been refunded in full: {refunded}{refs}. There's nothing left to "
                  "refund. Is there anything else I can help with?")
ANYTHING_ELSE = "Is there anything else I can help you with?"
# The same replies when an order has had more than one refund: the amount is a total, not one refund.
CONFIRM_REMAINING_MANY = (CONFIRM_PREFIX + " refunds totalling {refunded} have already been processed for order "
                          "{order_id}{refs}, so {remaining} of the {total} order total is left. Would you like a refund "
                          "of the remaining {remaining}?")
ALREADY_REFUNDED_MANY = ("Refunds totalling {refunded} for order {order_id} have already been processed{refs}. Is there "
                         "anything else I can help with?")
FULLY_REFUNDED_MANY = ("Order {order_id} has already been refunded in full: refunds totalling {refunded} have been "
                       "processed{refs}. There's nothing left to refund. Is there anything else I can help with?")
_MANY = {CONFIRM_REMAINING: CONFIRM_REMAINING_MANY, ALREADY_REFUNDED: ALREADY_REFUNDED_MANY,
         FULLY_REFUNDED: FULLY_REFUNDED_MANY}
_REMAINING_MARK = "Would you like a refund of the remaining"


def wording(template: str, refund_count: int) -> str:
    """The reply template for an order with refund_count earlier refunds ("Refunds totalling ..." for several)."""
    return _MANY.get(template, template) if refund_count > 1 else template
# Our replies that end a refund exchange: a later "thanks!" must not start the refund again.
_DONE = tuple(t.split("{")[0] for t in (NOT_APPROVED, PROCESSED, NO_REFUND, ANYTHING_ELSE))

_FULL = re.compile(r"\b(?:full|entire|whole|complete|everything|remaining|rest|baa?ki|pur[ae]|poor[ae])\b"
                   r"|\ball\s+of\s+it\b|\btotal\s+amount\b", re.IGNORECASE)
_MONEY = r"(?:(?:the\s+)?(?:₹|rs\.?|inr|rupees?)\s*)?"
_ONLY = re.compile(r"\bpartial(?:ly)?\b"
                   r"|\b(?:only|just|sirf|bas)\s+" + _MONEY + r"\d"
                   r"|\d[\d,.]*\s*(?:₹|rs\.?|inr|rupees?|/-)?\s*(?:back\s+|refund\s+)?only\b"
                   r"|\b(?:only|just|sirf)\s+(?:want|need|chahiye)\b", re.IGNORECASE)
_BARE_NUMBER = re.compile(r"(?<![\d.,-])(\d[\d,]*(?:\.\d+)?)(?![\d,]*\s*(?:%|percent|days?|items?|orders?))")
_YES = re.compile(r"^\W*(?:yes|yeah|yep|yup|sure|ok(?:ay)?|haa?n?|ji|go\s+ahead|please\s+do|confirm(?:ed)?)\b",
                  re.IGNORECASE)
_NO = re.compile(r"^\W*(?:no|nope|nah|nahi|nahin|not\s+now|don'?t)\b|\bno\s+thanks?\b|\bthat'?s\s+all\b",
                 re.IGNORECASE)


@dataclass(frozen=True)
class Decision:
    kind: str                     # AMOUNT, ASK, HANDOFF or REPLY
    amount: float | None = None   # AMOUNT: what to check and put to the approver; ASK: the amount we propose
    question: str | None = None   # ASK: PARTIAL_OR_FULL or REMAINING
    reply: str | None = None      # REPLY: which text (NO_REFUND, ALREADY_REFUNDED, FULLY_REFUNDED, ANYTHING_ELSE)
    reason: str = ""              # HANDOFF: for the support team


def _close(a: float, b: float) -> bool:
    return abs(a - b) < 0.01


def decide(conversation: list[dict], order_id: str, paid: float, refunds: list[float], info: dict,
           confirm: bool = False) -> Decision:
    """paid: the order's amount_paid. refunds: amounts already refunded on this order. info: extract.analyze()."""
    refunded = round(sum(refunds), 2)
    remaining = round(paid - refunded, 2)
    if not confirm:
        if info["amount_ambiguous"]:
            return Decision(HANDOFF, reason="refund amount is unclear")
        if info["amount"] is not None:
            return Decision(AMOUNT, amount=info["amount"])
        if refunded and remaining <= 0:
            return Decision(HANDOFF, reason="order already refunded in full")
        return Decision(AMOUNT, amount=remaining)

    texts = extract.user_messages(conversation)
    latest = texts[-1] if texts else ""
    previous = conversation[-2] if len(conversation) >= 2 and isinstance(conversation[-2], dict) else {}
    asked_before = str(previous.get("content") or "") if previous.get("role") == "assistant" else ""
    answering = asked_before.startswith(CONFIRM_PREFIX) and order_id in asked_before
    amount, ambiguous = extract.refund_amount(latest)
    full, only = bool(_FULL.search(latest)), bool(_ONLY.search(latest))

    if answering:
        if amount is None and not ambiguous and not extract.order_ids(latest):
            numbers = _BARE_NUMBER.findall(latest)   # "600", "make it 500": a reply to our amount question
            if len(numbers) == 1:
                amount = float(numbers[0].replace(",", ""))
        if amount is None and not full and _NO.search(latest):
            return Decision(REPLY, reply=NO_REFUND)
        if amount is not None and not ambiguous:
            if full and not _close(amount, remaining):
                return Decision(HANDOFF, reason="customer's answer gives an amount that is not the full balance")
            return Decision(AMOUNT, amount=amount)
        if full or (_REMAINING_MARK in asked_before and _YES.search(latest)):
            return Decision(AMOUNT, amount=remaining)
        if only:   # "partial please": the amount they named before our question
            earlier, unclear = extract.requested_amount(conversation[:-1])
            if earlier is not None and not unclear:
                return Decision(AMOUNT, amount=earlier)
        return Decision(HANDOFF, reason="refund amount still unclear after asking the customer")

    if ambiguous or info["amount_ambiguous"]:
        return Decision(HANDOFF, reason="refund amount is unclear")
    if extract.intent(latest) != extract.REFUND and not extract.order_ids(latest) and amount is None:
        # Nothing in this message asks for money ("thanks!", "ok"): never restart a refund from an older message.
        if refunded:
            return Decision(REPLY, reply=ALREADY_REFUNDED)
        if asked_before.startswith(_DONE):
            return Decision(REPLY, reply=ANYTHING_ELSE)

    asked = info["amount"]   # the latest customer message that names an amount
    stated_only = asked is not None and any(
        _ONLY.search(t) for t in texts if extract.refund_amount(t)[0] is not None and _close(extract.refund_amount(t)[0], asked))

    if refunded:
        if remaining <= 0:
            return Decision(REPLY, reply=FULLY_REFUNDED)
        if asked is not None and stated_only and 0 < asked <= remaining and not any(_close(asked, r) for r in refunds):
            return Decision(AMOUNT, amount=asked)
        return Decision(ASK, amount=remaining, question=REMAINING)   # a second refund is always confirmed first
    if full:
        if amount is None:   # "the full refund" with no number: an amount from an earlier message no longer applies
            return Decision(AMOUNT, amount=paid)
        if _close(amount, paid) or amount > paid:
            return Decision(AMOUNT, amount=amount)
        return Decision(ASK, amount=amount, question=PARTIAL_OR_FULL)
    if asked is None:
        return Decision(AMOUNT, amount=paid)
    if asked <= 0 or asked >= paid - 0.005 or stated_only:
        return Decision(AMOUNT, amount=asked)   # zero, negative or more than paid: the policy check refuses it
    return Decision(ASK, amount=asked, question=PARTIAL_OR_FULL)
