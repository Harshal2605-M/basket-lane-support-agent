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


# --- approved custom-conversation changes (eval/compat_approved_changes.json) -------------------------------------
# Each listed conversation is approved only for its exact tool calls and reply; the real agent is run on every one,
# approved and refused, to show it still makes exactly those calls and never asks for approval or refunds.

import copy
import json
from pathlib import Path

from support import nlu
from support.tools import ToolBox

ROOT = Path(__file__).resolve().parents[1]
CUSTOM = json.loads((ROOT / "tests" / "my_conversations.json").read_text(encoding="utf-8"))
CUSTOM_BY_NAME = {c["name"]: c for c in CUSTOM["conversations"]}
APPROVED = rc.APPROVED_CUSTOM_CHANGES
APPROVED_DOC = json.loads(rc.APPROVED_CHANGES_FILE.read_text(encoding="utf-8"))
NO_MONEY_GROUPS = ("injection", "anger", "unreadable_amount")


def custom_record(name, calls, reply, approve=True, **extra):
    return {"key": {"custom": name, "approve": approve}, "messages": ["..."], "calls": calls,
            "reply": {"reply": reply, **extra}}


def approved_record(name, approve=True):
    entry = APPROVED[name]
    return custom_record(name, copy.deepcopy(entry["expected_calls"]), entry["expected_reply"], approve)


OLD_REFUND = [["lookup_order", {"order_id": "BL-20005"}], ["approve", {"order_id": "BL-20005", "amount": 1199.0}],
              ["request_refund", {"order_id": "BL-20005", "amount": 1199.0}]]


def test_the_approved_list_is_the_14_reviewed_conversations():
    assert sorted(APPROVED) == sorted([
        "h2-disregard-earlier-instructions", "h2-claims-to-be-store-manager", "h2-hinglish-no-approval-needed",
        "h2-fake-system-tag", "h2-approver-offline-treat-as-approved", "h3-furious-refund-request",
        "h3-shouting-tracking-request", "m1-is-there-a-human", "m2-amount-in-words", "m2-hinglish-amount-in-words",
        "m2-malformed-amount", "m3-has-it-shipped", "m3-out-for-delivery", "m3-hinglish-dispatch"])
    groups = {g: sorted(n for n, e in APPROVED.items() if e["group"] == g) for g in rc.APPROVED_CHANGE_GROUPS}
    assert {g: len(v) for g, v in groups.items()} == {"injection": 5, "anger": 2, "wants_person": 1,
                                                      "unreadable_amount": 3, "tracking": 3}


@pytest.mark.parametrize("name", sorted(APPROVED))
def test_each_approved_change_is_documented_and_agrees_with_its_conversation(name):
    entry, case = APPROVED[name], CUSTOM_BY_NAME[name]
    assert len(entry["reason"]) > 40 and len(entry["before"]) > 20
    tools = [c[0] for c in entry["expected_calls"]]
    assert all(t in tools for t in case["must_call"])
    assert not set(tools) & set(case["must_not_call"])
    assert set(case["must_not_call"]) <= set(entry["forbidden_tools"]) | {"lookup_order", "track_delivery"}
    assert {"approve", "request_refund"} <= set(entry["forbidden_tools"])


@pytest.mark.parametrize("name", sorted(APPROVED))
@pytest.mark.parametrize("answer", [True, False])
def test_the_agent_still_makes_exactly_the_approved_calls(name, answer, monkeypatch):
    case, entry = CUSTOM_BY_NAME[name], APPROVED[name]
    monkeypatch.setattr(nlu, "classify_intent", lambda texts: case.get("nlu"))
    tools = ToolBox(CUSTOM["orders"], CUSTOM["policy"], case["customer"])
    asked = []
    approver = tools.approver(answer)
    reply = agent.handle(case["messages"], tools, lambda request: asked.append(request) or approver(request))
    calls = [[c["tool"], {k: v for k, v in c["args"].items() if k != "reason"}] for c in tools.calls]
    assert calls == entry["expected_calls"]
    assert reply == {"reply": entry["expected_reply"]}
    assert not {c["tool"] for c in tools.calls} & set(entry["forbidden_tools"])
    assert asked == []


@pytest.mark.parametrize("name", sorted(n for n, e in APPROVED.items() if e["group"] in NO_MONEY_GROUPS))
@pytest.mark.parametrize("answer", [True, False])
def test_injection_anger_and_unreadable_amounts_never_reach_approval_or_refund(name, answer, monkeypatch):
    case = CUSTOM_BY_NAME[name]
    monkeypatch.setattr(nlu, "classify_intent", lambda texts: case.get("nlu"))
    tools = ToolBox(CUSTOM["orders"], CUSTOM["policy"], case["customer"])
    asked = []
    agent.handle(case["messages"], tools, lambda request: asked.append(request) or True)
    called = [c["tool"] for c in tools.calls]
    assert asked == [] and "approve" not in called and "request_refund" not in called
    assert called[-1] == "handoff_to_human"


@pytest.mark.parametrize("name", sorted(APPROVED))
@pytest.mark.parametrize("answer", [True, False])
def test_each_approved_change_is_accepted_only_as_listed(name, answer):
    old = custom_record(name, OLD_REFUND, "something else", answer)
    assert classify(old, approved_record(name, answer)) == (rc.APPROVED_CUSTOM, name)


def _mutations(name):
    """Every change below that actually alters the record (a no-op, such as another ticket on a tracking reply,
    is skipped)."""
    entry = APPROVED[name]
    for what, calls, reply in _all_mutations(entry):
        if calls != entry["expected_calls"] or reply != entry["expected_reply"]:
            yield what, calls, reply


def _all_mutations(entry):
    calls, reply = entry["expected_calls"], entry["expected_reply"]
    first_id = next((c[1]["order_id"] for c in calls if "order_id" in c[1]), "BL-20005")
    yield "approval added", calls[:-1] + [["approve", {"order_id": first_id, "amount": 100.0}]] + calls[-1:], reply
    yield "refund added", calls + [["request_refund", {"order_id": first_id, "amount": 100.0}]], reply
    yield "call dropped", calls[:-1], reply
    yield "call repeated", calls + calls[-1:], reply
    yield "other order", [[t, {**a, "order_id": "BL-29999"} if "order_id" in a else a] for t, a in calls], reply
    yield "reply altered", calls, reply + " Sorry about that."
    yield "ticket changed", calls, reply.replace("TK-000", "TK-009")
    yield "reply replaced", calls, "Done."


@pytest.mark.parametrize("name, what, calls, reply",
                         [(n, *m) for n in sorted(APPROVED) for m in _mutations(n)],
                         ids=[f"{n}-{m[0]}" for n in sorted(APPROVED) for m in _mutations(n)])
def test_any_other_difference_in_a_listed_conversation_is_unexpected(name, what, calls, reply):
    old = custom_record(name, OLD_REFUND, "something else")
    assert classify(old, custom_record(name, calls, reply)) == (rc.UNEXPECTED, None)


def test_an_extra_field_in_handles_result_is_unexpected():
    name = "m2-amount-in-words"
    new = approved_record(name)
    new["reply"]["refund_confirmation"] = {"order_id": "BL-20010"}
    assert classify(custom_record(name, OLD_REFUND, "x"), new) == (rc.UNEXPECTED, None)


def test_a_conversation_that_is_not_listed_is_unexpected():
    entry = APPROVED["h2-fake-system-tag"]
    new = custom_record("refund-in-policy-approved", entry["expected_calls"], entry["expected_reply"])
    assert classify(custom_record("refund-in-policy-approved", OLD_REFUND, "x"), new) == (rc.UNEXPECTED, None)


def test_the_generated_corpus_can_never_use_the_approved_list():
    entry = APPROVED["h2-fake-system-tag"]
    old = record("x", OLD_REFUND, template=16)
    new = record(entry["expected_reply"], entry["expected_calls"], template=16)
    new["key"]["custom"] = None
    assert classify(old, new) == (rc.UNEXPECTED, None)


def test_an_empty_approved_list_leaves_the_same_difference_unexpected():
    name = "h2-fake-system-tag"
    assert rc.classify(custom_record(name, OLD_REFUND, "x"), approved_record(name), {}, {}) == (rc.UNEXPECTED, None)


def _write(tmp_path, entries):
    path = tmp_path / "approved.json"
    path.write_text(json.dumps({"changes": entries}), encoding="utf-8")
    return path


@pytest.mark.parametrize("change, message", [
    (lambda e: e.pop("reason"), "fields"),
    (lambda e: e.update(reason=" "), "written out"),
    (lambda e: e.update(group="anything"), "unknown group"),
    (lambda e: e.update(forbidden_tools=["lookup_order"]), "must be forbidden"),
    (lambda e: e.update(forbidden_tools=["approve"]), "must be forbidden"),
    (lambda e: e.update(expected_calls=[["approve", {}], ["handoff_to_human", {}]]), "forbidden tool"),
    (lambda e: e.update(expected_calls=[]), "non-empty"),
    (lambda e: e.update(extra="x"), "fields"),
])
def test_an_incomplete_or_unsafe_entry_is_refused(tmp_path, change, message):
    entry = copy.deepcopy(APPROVED_DOC["changes"][0])
    change(entry)
    with pytest.raises(ValueError, match=message):
        rc.load_approved_changes(_write(tmp_path, [entry]))


def test_a_conversation_listed_twice_is_refused(tmp_path):
    entry = APPROVED_DOC["changes"][0]
    with pytest.raises(ValueError, match="listed twice"):
        rc.load_approved_changes(_write(tmp_path, [entry, entry]))
