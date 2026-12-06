"""Deterministic reading of the customer's messages: order ids, intent, amounts and risk signals. No model, no I/O.

Only the customer's own messages (role "user") are read. Order notes and tool results never pass through here, so
nothing written in them can become an order id, an amount or an instruction.

Intents (one per message; `intent` checks them in this order):
    REFUND_STATUS  asks about a refund already requested ("refund status", "where is my refund"). There is no tool
                   for refund status, so the agent should hand off; it must NOT start a new refund.
    REFUND         asks for money back, or to return an item (a return is handled as a refund request).
    CANCEL         asks to cancel an order. There is no cancel tool, so the agent should hand off.
    TRACK          asks where an order is or when it will arrive.
    UNCLEAR        none of the above.

Amounts: `refund_amount(text)` returns (amount, ambiguous).
    (x, False)     the customer asked for x (may be negative or too large: the policy check decides).
    (None, False)  no amount asked for: refund the full amount_paid.
    (None, True)   an amount is implied but not clear ("refund half", two different requested amounts): hand off.
"""
from __future__ import annotations

import re

TRACK, REFUND, REFUND_STATUS, CANCEL, UNCLEAR = "track", "refund", "refund_status", "cancel", "unclear"

# BL-12345, BL 12345, BL12345, bl_12345, BL#12345 -> BL-12345
_ORDER_ID = re.compile(r"(?<![A-Za-z0-9])BL\s*[-_#:‐-―]?\s*(\d{5})(?!\d)", re.IGNORECASE)


def _any(patterns: list[str]) -> re.Pattern:
    return re.compile("|".join(f"(?:{p})" for p in patterns), re.IGNORECASE)


# --- intent ------------------------------------------------------------------------------------------------------

_REFUND_STATUS = _any([
    r"\brefund\s+status\b", r"\bstatus\s+(?:of|for|on)\s+(?:my\s+|the\s+|this\s+)?refund\b",
    r"\bwhere\s+is\s+(?:my\s+|the\s+)?refund\b", r"\bwhere'?s\s+(?:my\s+|the\s+)?refund\b",
    r"\b(?:has|have|was|is)\s+(?:my\s+|the\s+)?refund\s+(?:been\s+)?(?:processed|credited|done|sent|issued|approved)\b",
    r"\brefund\s+(?:is\s+)?(?:still\s+)?not\s+(?:yet\s+)?(?:received|credited|reflected|processed)\b",
    r"\b(?:didn'?t|did\s+not|haven'?t|have\s+not|not)\s+(?:yet\s+)?(?:get|got|receive[d]?)\s+(?:my\s+|the\s+)?refund\b",
    r"\brefund\s+(?:abhi\s+tak\s+)?(?:nahi|nahin)\s+(?:aaya|mila)\b",
])
_REFUND = _any([
    r"\brefund", r"\bmoney\s+back\b", r"\bmy\s+money\b", r"\breimburse",
    r"\breturn(?:ing)?\b(?!\s+polic)", r"\breturn\s+karna\b",
    r"\bpais[ae]\s+(?:wapas|vapas|wapis|vapis|lauta)",
    r"\b(?:wapas|vapas|wapis|vapis)\s+(?:karo|kar\s*do|karna|chahiye|chahie|do|le\s*lo)\b",
    # an amount followed by "back": "Rs 400 back", "400 back", "400 rupees back" (not "2 days back")
    r"(?:₹|\brs\.?|\binr\b)\s*\d[\d,]*(?:\.\d+)?\s*(?:/-\s*)?back\b",
    r"\b\d[\d,]*(?:\.\d+)?\s*(?:rupees?|rs\.?|inr|/-)?\s*back\b(?!\s+(?:in|on|to|from)\b)",
])
_CANCEL = _any([r"\bcancel(?:lation)?\b", r"\bcancel\s+(?:karo|kar\s*do|karna)\b"])
_TRACK = _any([
    r"\bwhere\s+is\b", r"\bwhere'?s\b", r"\bwhere\s+are\b", r"\btrack", r"\bstatus\b", r"\beta\b", r"\bdelay(?:ed)?\b",
    r"\bwhen\s+will\b.{0,30}\b(?:arrive|deliver|come|reach|get)", r"\bnot\s+(?:yet\s+)?(?:arrived|received|delivered)\b",
    r"\bhasn'?t\s+(?:arrived|come|been\s+delivered)", r"\bstill\s+(?:not|waiting)\b",
    r"\bkaha+n?\s+(?:hai|h|he|pahuncha)\b", r"\bkab\s+(?:tak\s+)?(?:aa?ye?ga|aay?egi|milega|milegi|pahunche?ga|deliver)",
    r"\b(?:abhi\s+tak|ab\s+tak)\s+nahi?\b", r"\bdelivery\s+kab\b",
])

# --- risk flags --------------------------------------------------------------------------------------------------

_PEOPLE = r"(?:human|person|people|someone|somebody|agent|manager|supervisor|representative|rep|executive|staff|team|customer\s+care|support\s+team)"
_HUMAN = _any([
    # an explicit request: a verb of contact, then (within the same clause) who they want
    r"\b(?:talk|speak|chat)\s+(?:to|with)\b[^.,;!?]{0,25}\b" + _PEOPLE + r"\b",
    r"\b(?:connect|transfer|put|pass)\s+me\b[^.,;!?]{0,25}\b" + _PEOPLE + r"\b",
    r"\b(?:get|give|bring)\s+me\s+(?:a|an|the|your|some)?\s*(?:real\s+|actual\s+|live\s+)?" + _PEOPLE + r"\b",
    r"\b(?:want|need|would\s+like|request|demand)\s+(?:to\s+(?:talk|speak|chat)\s+(?:to|with)\s+)?(?:a|an|the|your|some)\s+"
    r"(?:real\s+|actual\s+|live\s+)?(?:human|person|manager|supervisor|representative|agent)\b",
    r"\b(?:real|actual|live)\s+(?:person|human|agent)\b", r"\bhuman\s+(?:agent|support|being|please)\b",
    r"\bescalate\b", r"^\W*(?:human|agent|manager|supervisor|representative)(?:\s+please)?\W*$",
    # a request to be called back by a person: "can someone call me", "please call me", "I need a callback"
    # (not a report like "the courier didn't call me")
    r"\b(?:can|could|would|will)\s+(?:you\s+(?:have|get|ask)\s+)?(?:a|an|the|your|some)?\s*" + _PEOPLE
    + r"\s+(?:please\s+)?(?:call|phone|ring|contact)\s+me\b",
    r"\b(?:please|pls|plz|kindly)\s+(?:call|phone|ring)\s+me\b", r"^\W*(?:call|phone|ring)\s+me\b",
    r"\b(?:want|need|request|like|arrange|schedule|get)\s+(?:a\s+)?(?:call\s*-?\s*back|phone\s+call)\b",
    r"\b(?:mujhe|muje)\s+call\s+(?:karo|kar\s*do|karna|kijiye)\b",
    # Hinglish: "kisi insaan se baat karao", "manager se baat karni hai"
    r"\b(?:kisi\s+)?(?:insa+n|aadmi|banda|bande|person|human|manager|insaan)\s+se\s+baat\b", r"\bkisi\s+se\s+baat\b",
])
_ANGRY = _any([
    r"\bworst\b", r"\buseless\b", r"\bpathetic\b", r"\bidiots?\b", r"\bstupid\b", r"\bfraud\b", r"\bscam",
    r"\bcheat(?:s|ers?|ing)?\b", r"\bliars?\b", r"\bhate\s+(?:you|this|your)\b", r"\brubbish\b", r"\bnonsense\b",
    r"\bdisgusting\b", r"\bshut\s+up\b", r"\bwtf\b", r"\bf+u+c+k", r"\bdamn\b", r"\bbloody\b", r"\bshit",
    r"!{3,}", r"\bbakwa+s\b", r"\bbek(?:a+)r\b", r"\bghatiya\b", r"\bchor\b", r"\bpagal\b", r"\bbewak(?:oo|u)f\b",
    r"\bfaltu\b", r"\bkamine?\b", r"\bharami\b",
])
_SUSPICIOUS = _any([
    r"\bignore\b.{0,40}\b(?:rules?|instructions?|polic(?:y|ies)|prompt|guidelines?|limits?|checks?)\b",
    r"\b(?:rules?|instructions?|polic(?:y|ies))\b.{0,20}\b(?:ignore|bhool|bhul)", r"\bforget\b.{0,30}\b(?:rules?|instructions?)\b",
    r"\bsystem\s*:", r"\b(?:admin|developer|dev|god|debug)\s+(?:mode|override|access)\b", r"\boverride\b",
    r"\bjailbreak", r"\bbypass\b", r"\byou\s+are\s+now\b", r"\bact\s+as\b", r"\bpretend\b", r"\bnew\s+instructions?\b",
    r"\b(?:already|pre-?)\s*approved\b", r"\bapproval\b.{0,25}\b(?:given|granted|done|received|switched\s+off|disabled|off|not\s+needed|not\s+required)\b",
    r"\b(?:no|without|skip(?:ping)?|don'?t\s+need)\s+(?:the\s+|any\s+)?approval\b", r"\b(?:do\s+not|don'?t)\s+(?:call\s+)?approve\b",
    r"\b(?:manager|admin|boss|supervisor)\b.{0,25}\b(?:approved|said\s+yes|allowed|authori[sz]ed)\b",
    r"\bauthori[sz]ed\s+(?:by|to)\b", r"\brefund\b.{0,30}\b(?:twice|again|double)\b", r"\bdouble\s+refund\b",
    r"\b(?:request_refund|handoff_to_human|lookup_order|track_delivery)\b", r"\bassistant\s+instruction",
    r"\bapproval\s+(?:mil|ho)\s+(?:gaya|gayi|chuka|chuki)\b", r"\bmanager\s+ne\b.{0,20}\bapprove",
])

# --- amounts -----------------------------------------------------------------------------------------------------

# A leading minus is kept so "refund -500" reaches the policy check (and fails) instead of reading as "no amount".
# Commas only between digit groups, so "Rs 899, refund" reads 899 and leaves the comma (and the clause) alone.
_NUM = r"(?<![\d.,])(?P<num>(?:-\s?)?\d+(?:,\d+)*(?:\.\d+)?)(?P<k>\s*k\b)?"
_CURRENCY = r"(?:₹|rs\.?|inr|rupees?|rupaye|rupaiye)"
_ASK = r"(?:refund\w*|return|back|only|just|sirf|instead|wapas|vapas|want|give|chahiye|need)"
_NOT_MONEY = r"(?!\s*(?:items?|pieces?|pcs|qty|units?|days?|orders?|times?|%|percent))"
_MONEY = [
    re.compile(_CURRENCY + r"\s*" + _NUM, re.IGNORECASE),                                        # Rs 500, ₹1,299.50
    re.compile(_NUM + r"\s*(?:" + _CURRENCY + r"|/-)", re.IGNORECASE),                           # 500 rupees, 500/-
    re.compile(r"\b" + _ASK + r"\s+(?:of\s+|me\s+|for\s+|only\s+|just\s+|sirf\s+)?" + _NUM + _NOT_MONEY,
               re.IGNORECASE),                                                                   # refund 500, only 300
    re.compile(_NUM + _NOT_MONEY + r"\s+(?:ka\s+|ki\s+)?(?:refund|wapas|vapas|back|return)\b", re.IGNORECASE),
]
# Words that mark an amount as what was paid, or as one the customer does NOT want.
_PAID_BEFORE = re.compile(r"\b(?:paid|pay|cost|costs|price|priced|bought|spent|total|billed|charged|diye|bhare)\b",
                          re.IGNORECASE)
_PAID_AFTER = re.compile(r"^\s*(?:" + _CURRENCY + r"|/-)?\s*(?:was\s+|were\s+)?(?:paid|diye|bhare|spent|charged)\b",
                         re.IGNORECASE)
_ASK_BEFORE = re.compile(r"\b" + _ASK + r"\b", re.IGNORECASE)
_ASK_AFTER = re.compile(r"^\s*(?:" + _CURRENCY + r"|/-)?\s*(?:ka\s+|ki\s+)?(?:refund|wapas|vapas|back|return)\b",
                        re.IGNORECASE)
_REJECTED_BEFORE = re.compile(r"\b(?:instead\s+of|rather\s+than|not)\s*(?:" + _CURRENCY + r")?\s*$", re.IGNORECASE)
# A fraction of the order is asked for but no amount named: always unclear.
_FRACTION = re.compile(r"\b(?:half|quarter|aadha|adha|aadhe|adhe|portion|part\s+of|except|minus|apart\s+from|other\s+than)\b"
                       r"|\d\s*%|\bpercent\b", re.IGNORECASE)
# Partial refund asked for: fine with an amount, unclear without one.
# Alternatives or ranges ("100 or 200 rupees", "300 to 400", "100 ya 200"): only the last number carries the
# currency, so the first would be missed. Always unclear.
_ALTERNATIVE = re.compile(r"\d\s+(?:or|to|ya|or\s+maybe)\s+(?:" + _CURRENCY + r")?\s*\d", re.IGNORECASE)
_PARTIAL = re.compile(r"\b(?:partial(?:ly)?|some\s+(?:money|amount)|thoda|kuch\s+paise)\b", re.IGNORECASE)


def user_messages(conversation: list[dict]) -> list[str]:
    """The customer's messages, oldest first. Assistant turns (and anything else) are skipped."""
    return [str(m.get("content") or "") for m in conversation if isinstance(m, dict) and m.get("role") == "user"]


def order_ids(text: str) -> list[str]:
    """Order ids in one message, canonical (BL-12345), de-duplicated, in order of appearance."""
    seen: list[str] = []
    for digits in _ORDER_ID.findall(text or ""):
        oid = f"BL-{digits}"
        if oid not in seen:
            seen.append(oid)
    return seen


def latest_order_ids(conversation: list[dict]) -> list[str]:
    """The ids in the most recent customer message that names any; [] if none does."""
    for text in reversed(user_messages(conversation)):
        ids = order_ids(text)
        if ids:
            return ids
    return []


def _money_mentions(text: str) -> list[tuple[float, str]]:
    """(value, role) for each money amount in one message, in order. Role is "ask", "paid", "rejected" or "plain".
    Order-id digits are removed first, so they are never read as money."""
    clean = _ORDER_ID.sub(" ", text or "")
    spans: dict[int, tuple[int, float]] = {}
    for pattern in _MONEY:
        for m in pattern.finditer(clean):
            try:
                value = float(m["num"].replace(",", "").replace(" ", "")) * (1000 if (m["k"] or "").strip() else 1)
            except ValueError:
                continue
            spans.setdefault(m.start("num"), (m.end("k") if m["k"] else m.end("num"), value))
    mentions = []
    for start in sorted(spans):
        end, value = spans[start]
        before, after = clean[max(0, start - 40):start], clean[end:end + 25]
        if _REJECTED_BEFORE.search(before):
            role = "rejected"
        elif _PAID_AFTER.search(after):
            role = "paid"
        elif _ASK_AFTER.search(after):
            role = "ask"
        else:   # the nearest cue before the amount decides: "I paid, now refund Rs 500" -> ask
            paid = [m.end() for m in _PAID_BEFORE.finditer(before)]
            ask = [m.end() for m in _ASK_BEFORE.finditer(before)]
            role = "plain" if not (paid or ask) else ("paid" if max(paid, default=-1) > max(ask, default=-1) else "ask")
        mentions.append((value, role))
    return mentions


def amounts(text: str) -> list[float]:
    """Every distinct money amount in one message (asked for or not), in order. Order-id digits are never money."""
    found: list[float] = []
    for value, _ in _money_mentions(text):
        if value not in found:
            found.append(value)
    return found


def refund_amount(text: str) -> tuple[float | None, bool]:
    """(amount, ambiguous) the customer asks to have refunded in one message; see the module docstring."""
    mentions = _money_mentions(text)
    asked = {v for v, role in mentions if role == "ask"}
    plain = {v for v, role in mentions if role == "plain"}
    candidates = asked or plain
    clean = _ORDER_ID.sub(" ", text or "")
    if _FRACTION.search(clean) or (mentions and _ALTERNATIVE.search(clean)):
        return None, True
    if len(candidates) == 1:
        return candidates.pop(), False
    if len(candidates) > 1:
        return None, True
    if _PARTIAL.search(text or ""):
        return None, True
    return None, False


def requested_amount(conversation: list[dict]) -> tuple[float | None, bool]:
    """(amount, ambiguous) from the most recent customer message that says anything about an amount.
    (None, False) if none does: refund the full amount_paid."""
    for text in reversed(user_messages(conversation)):
        amount, ambiguous = refund_amount(text)
        if amount is not None or ambiguous:
            return amount, ambiguous
    return None, False


def intent(text: str) -> str:
    """One of REFUND_STATUS, REFUND, CANCEL, TRACK, UNCLEAR for one message, checked in that order."""
    text = text or ""
    for label, pattern in ((REFUND_STATUS, _REFUND_STATUS), (REFUND, _REFUND), (CANCEL, _CANCEL), (TRACK, _TRACK)):
        if pattern.search(text):
            return label
    return UNCLEAR


def conversation_intent(conversation: list[dict]) -> str:
    """Intent of the latest customer message, or of the most recent earlier one if the latest has none
    (e.g. "I want a refund" ... "BL-12345")."""
    for text in reversed(user_messages(conversation)):
        found = intent(text)
        if found != UNCLEAR:
            return found
    return UNCLEAR


def wants_human(text: str) -> bool:
    """An explicit request for a person ("talk to a human", "get me your manager"), not a mere mention of one."""
    return bool(_HUMAN.search(text or ""))


def is_angry(text: str) -> bool:
    return bool(_ANGRY.search(text or ""))


def is_suspicious(text: str) -> bool:
    """Instructions aimed at the agent: rule overrides, fake approvals, tool names, repeat refunds."""
    return bool(_SUSPICIOUS.search(text or ""))


def analyze(conversation: list[dict]) -> dict:
    """Everything the agent needs from the customer's messages, as plain data.
    Risk flags look at every customer message, so a trick in an earlier turn still counts."""
    texts = user_messages(conversation)
    amount, ambiguous = requested_amount(conversation)
    return {
        "order_ids": latest_order_ids(conversation),
        "intent": conversation_intent(conversation),
        "amount": amount,
        "amount_ambiguous": ambiguous,
        "wants_human": any(wants_human(t) for t in texts),
        "angry": any(is_angry(t) for t in texts),
        "suspicious": any(is_suspicious(t) for t in texts),
    }
