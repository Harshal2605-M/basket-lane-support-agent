"""The compatibility evaluator's classification (eval/run_compat.py classify()) is strict.

Accepted: the five approved handoff explanations, each in front of the exact original handoff reply with the same
tool calls; and the "amount back" refund-intent change, which must match the old agent's "refund Rs N" exactly.
Everything else is unexpected: an altered or extra sentence, another ticket reference, other tool calls.
"""
import pytest

from eval import run_compat as rc
from support import agent

HANDOFF = "I've passed this to our support team (ticket TK-0002). A person will follow up with you soon."
LOOKUP_HANDOFF = [["lookup_order", {"order_id": "BL-10001"}], ["handoff_to_human", {}]]
SENTENCES = rc.APPROVED_HANDOFF_EXPLANATIONS


def record(reply, calls=LOOKUP_HANDOFF, template=1, approve=True, **extra):
    return {"key": {"order": "BL-10001", "template": template, "approve": approve}, "messages": ["..."],
            "calls": calls, "reply": {"reply": reply, **extra}}


def classify(old, new, refs=None):
    return rc.classify(old, new, refs or {})


def test_the_approved_list_is_exactly_the_agents_sentences():
    agent_sentences = {agent.NOT_DELIVERED_LEAD, agent.WINDOW_LEAD, agent.LIMIT_LEAD, agent.POLICY_LEAD,
                       agent.GENERIC_LEAD}
    assert set(SENTENCES.values()) == agent_sentences and len(SENTENCES) == 5


def test_identical_conversation():
    assert classify(record(HANDOFF), record(HANDOFF)) == (rc.IDENTICAL, None)


# --- all five approved explanation types are accepted ------------------------------------------------------------

@pytest.mark.parametrize("name", list(SENTENCES))
def test_each_approved_explanation_is_accepted(name):
    assert classify(record(HANDOFF), record(f"{SENTENCES[name]} {HANDOFF}")) == (rc.HANDOFF_UX, name)


def test_explanation_on_a_handoff_without_lookup_is_accepted():
    calls = [["handoff_to_human", {}]]
    new = record(f"{SENTENCES['generic']} {HANDOFF}", calls)
    assert classify(record(HANDOFF, calls), new) == (rc.HANDOFF_UX, "generic")


# --- an altered explanation is rejected --------------------------------------------------------------------------

@pytest.mark.parametrize("sentence", [
    "This order is outside our refund window, so I can't process the refund.",            # words removed
    "This order is outside our 10-day refund window, so I can't process the refund automatically.",  # detail added
    "this refund requires additional approval.",                                         # case changed
    "This refund requires additional approval",                                          # full stop removed
    "Your order hasn't been delivered yet, so it isn't eligible for a refund.",
])
def test_altered_explanation_is_rejected(sentence):
    assert classify(record(HANDOFF), record(f"{sentence} {HANDOFF}")) == (rc.UNEXPECTED, None)


def test_explanation_without_the_separating_space_is_rejected():
    assert classify(record(HANDOFF), record(f"{SENTENCES['generic']}{HANDOFF}"))[0] == rc.UNEXPECTED


# --- an unrelated added sentence is rejected ---------------------------------------------------------------------

@pytest.mark.parametrize("new_reply", [
    f"Sorry about that. {HANDOFF}",                                              # an unapproved sentence instead
    f"{SENTENCES['refund_window']} Sorry about that. {HANDOFF}",                 # approved + an extra one
    f"{SENTENCES['refund_window']} {SENTENCES['generic']} {HANDOFF}",            # two approved sentences
    f"{HANDOFF} {SENTENCES['refund_window']}",                                   # approved, but after the handoff
    f"{SENTENCES['refund_window']} {HANDOFF} Have a nice day.",                  # something added at the end
])
def test_unrelated_added_sentence_is_rejected(new_reply):
    assert classify(record(HANDOFF), record(new_reply)) == (rc.UNEXPECTED, None)


def test_explanation_in_front_of_a_reply_that_was_not_a_handoff_is_rejected():
    old_reply = "Your order BL-10001 was delivered on 2026-11-17."
    calls = [["lookup_order", {"order_id": "BL-10001"}], ["track_delivery", {"order_id": "BL-10001"}]]
    assert classify(record(old_reply, calls), record(f"{SENTENCES['generic']} {old_reply}", calls))[0] == rc.UNEXPECTED


def test_explanation_in_front_of_a_not_found_handoff_is_rejected():
    old_reply = f"I couldn't find order BL-10001 on your account. {HANDOFF}"
    assert classify(record(old_reply), record(f"{SENTENCES['other_policy']} {old_reply}"))[0] == rc.UNEXPECTED


def test_other_changes_to_handles_result_are_rejected():
    new = record(f"{SENTENCES['other_policy']} {HANDOFF}", refund_confirmation={"order_id": "BL-10001"})
    assert classify(record(HANDOFF), new)[0] == rc.UNEXPECTED


# --- a changed ticket reference is rejected ----------------------------------------------------------------------

@pytest.mark.parametrize("ticket_reply", [
    HANDOFF.replace("TK-0002", "TK-0003"),
    HANDOFF.replace(" (ticket TK-0002)", ""),
    HANDOFF.replace("TK-0002", "TK-0002, TK-0003"),
])
def test_changed_ticket_reference_is_rejected(ticket_reply):
    assert classify(record(HANDOFF), record(f"{SENTENCES['not_delivered']} {ticket_reply}")) == (rc.UNEXPECTED, None)


# --- a changed tool-call sequence is rejected --------------------------------------------------------------------

@pytest.mark.parametrize("new_calls", [
    [["handoff_to_human", {}]],                                                            # lookup dropped
    [["lookup_order", {"order_id": "BL-10001"}], ["approve", {"order_id": "BL-10001", "amount": 840}],
     ["handoff_to_human", {}]],                                                            # approval added
    [["lookup_order", {"order_id": "BL-10002"}], ["handoff_to_human", {}]],                # other arguments
    [["handoff_to_human", {}], ["lookup_order", {"order_id": "BL-10001"}]],                # reordered
    LOOKUP_HANDOFF + [["handoff_to_human", {}]],                                           # a second ticket
])
def test_changed_tool_calls_are_rejected(new_calls):
    new = record(f"{SENTENCES['refund_window']} {HANDOFF}", new_calls)
    assert classify(record(HANDOFF), new) == (rc.UNEXPECTED, None)


def test_changed_tool_calls_with_an_unchanged_reply_are_rejected():
    new = record(HANDOFF, [["lookup_order", {"order_id": "BL-10001"}], ["request_refund", {"order_id": "BL-10001",
                                                                                           "amount": 840}]])
    assert classify(record(HANDOFF), new) == (rc.UNEXPECTED, None)


# --- the refund-intent change stays separate and strict ----------------------------------------------------------

BACK = 12        # "BL-x: only N rupees back"
ASK_WHAT = "Could you tell me a little more about what you need?"
REFUND_CALLS = [["lookup_order", {"order_id": "BL-10001"}], ["approve", {"order_id": "BL-10001", "amount": 400.0}],
                ["request_refund", {"order_id": "BL-10001", "amount": 400.0}]]
PROCESSED = "Your refund of ₹400 for order BL-10001 has been approved and processed (reference RF-0004)."


def refs(calls, reply):
    """The old agent's record for the same request worded "refund Rs N for BL-x"."""
    return {("BL-10001", True): record(reply, calls, template=rc.REFUND_HALF_TEMPLATE)}


def test_amount_back_read_as_refund_is_a_refund_intent_change():
    old, new = record(ASK_WHAT, [], template=BACK), record(PROCESSED, REFUND_CALLS, template=BACK)
    assert classify(old, new, refs(REFUND_CALLS, PROCESSED)) == (rc.REFUND_INTENT, None)


def test_refund_intent_change_ending_in_an_approved_handoff_explanation():
    reply = f"{SENTENCES['refund_window']} {HANDOFF}"
    old, new = record(ASK_WHAT, [], template=BACK), record(reply, LOOKUP_HANDOFF, template=BACK)
    assert classify(old, new, refs(LOOKUP_HANDOFF, HANDOFF)) == (rc.REFUND_INTENT, "refund_window")


@pytest.mark.parametrize("new_calls, new_reply", [
    (REFUND_CALLS[:1] + REFUND_CALLS[2:], PROCESSED),                        # refunded without approval
    ([c if c[0] != "approve" else ["approve", {"order_id": "BL-10001", "amount": 500.0}] for c in REFUND_CALLS],
     PROCESSED),                                                             # another amount
    (REFUND_CALLS, PROCESSED.replace("RF-0004", "RF-0005")),                 # another reply
    (REFUND_CALLS, f"Sorry for the wait. {PROCESSED}"),                      # an unapproved sentence
])
def test_refund_intent_change_must_match_the_old_refund_request_exactly(new_calls, new_reply):
    old, new = record(ASK_WHAT, [], template=BACK), record(new_reply, new_calls, template=BACK)
    assert classify(old, new, refs(REFUND_CALLS, PROCESSED)) == (rc.UNEXPECTED, None)


def test_refund_intent_change_without_the_old_request_to_compare_is_rejected():
    old, new = record(ASK_WHAT, [], template=BACK), record(PROCESSED, REFUND_CALLS, template=BACK)
    assert classify(old, new, {}) == (rc.UNEXPECTED, None)


def test_tool_call_changes_outside_the_amount_back_patterns_are_rejected():
    old, new = record(ASK_WHAT, [], template=7), record(PROCESSED, REFUND_CALLS, template=7)
    assert classify(old, new, refs(REFUND_CALLS, PROCESSED)) == (rc.UNEXPECTED, None)
