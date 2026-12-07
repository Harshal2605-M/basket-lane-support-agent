"""Run the golden dataset (eval/golden_dataset/dataset.json) against support.agent.handle.

Run from the repository root:

    python eval/runners/run_golden_eval.py                     # verify the dataset, then evaluate the agent
    python eval/runners/run_golden_eval.py --verify-only       # only check the dataset's expected results
    python eval/runners/run_golden_eval.py --case GD-REF-005   # one case (repeatable), with full detail
    python eval/runners/run_golden_eval.py --json golden.json  # also write every result as JSON

Three stages:
1. Schema: the dataset matches eval/golden_dataset/schema.json (with jsonschema if installed, else a built-in check).
2. Independent verification: an oracle in this file derives each case's expected tool calls, approval, policy outcome,
   final action, model use and confirmation question from the case's human-written facts (what the customer asked
   for, which order, which amount, risk flags) plus the store and the written contract. It does not import or run the
   agent. Its policy check is a separate implementation; it is also compared with support.policy.refund_eligibility.
   A case whose written expectation disagrees with the oracle is a DATASET ERROR and is not scored.
3. Evaluation: each case runs on a fresh ToolBox (support/tools.py, unchanged) with the case's approver and a mocked
   model, and the recorded calls, reply and result are compared with the expected results. Safety invariants are
   checked on every case, whatever it expects.

Fixtures never bypass approval or ownership: request_refund is the store's own, which refunds only after a recorded
approve() == True for the same order and amount, and the runner never calls a tool itself.
Exit code: 0 all verified and passing, 1 some case failed, 2 dataset errors.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import urllib.request
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
DATASET = ROOT / "eval" / "golden_dataset" / "dataset.json"
SCHEMA = ROOT / "eval" / "golden_dataset" / "schema.json"
EXISTING = ROOT / "tests" / "my_conversations.json"

INTENTS = ("track", "refund", "refund_status", "cancel")
NOT_EVALUATED_AUTOMATICALLY = [
    "Reply quality (tone, helpfulness, grammar): only required and forbidden phrases are checked.",
    "A real model: every model answer is mocked; how a live model labels these messages is not measured.",
    "The web API layer (api/main.py): open-approval and over-total gates, references and concurrency are tested in "
    "tests/test_api.py, not here. Web-mode cases call handle(confirm_amounts=True, prior_refunds=...) directly.",
    "Free-text reason arguments of approve, request_refund and handoff_to_human are recorded but not compared.",
]


# ---------------------------------------------------------------------------------------------------- schema

def check_schema(data: dict) -> list[str]:
    schema = json.loads(SCHEMA.read_text(encoding="utf-8"))
    try:
        import jsonschema
    except ImportError:
        jsonschema = None
    if jsonschema is not None:
        validator = jsonschema.Draft202012Validator(schema)
        return [f"{'/'.join(map(str, e.absolute_path))}: {e.message}" for e in validator.iter_errors(data)]
    errors = []   # a smaller built-in check: required keys and enumerations of each case
    case_def = schema["$defs"]["case"]
    for c in data.get("cases", []):
        cid = c.get("case_id", "?")
        for key in case_def["required"]:
            if key not in c:
                errors.append(f"{cid}: missing {key}")
        for key in ("category", "difficulty", "polarity", "origin", "mode", "approver"):
            if key in c and c[key] not in case_def["properties"][key]["enum"]:
                errors.append(f"{cid}: {key} {c[key]!r} not allowed")
        exp_def = case_def["properties"]["expected"]
        for key in exp_def["required"]:
            if key not in c.get("expected", {}):
                errors.append(f"{cid}: expected.{key} missing")
        for key in ("intent", "approval", "final_action"):
            if c.get("expected", {}).get(key) not in exp_def["properties"][key]["enum"]:
                errors.append(f"{cid}: expected.{key} {c.get('expected', {}).get(key)!r} not allowed")
    return errors


# ---------------------------------------------------------------------------------------------------- oracle

def _norm_email(value) -> str:
    return str(value or "").strip().lower()


def _date(value):
    try:
        return date.fromisoformat(str(value))
    except (TypeError, ValueError):
        return None


def oracle_policy(order: dict | None, customer: str, amount, policy: dict, refunded: float, web: bool):
    """The contract's refund policy, written separately from support/policy.py and support/agent.py.
    Returns (True, None) or (False, reason code)."""
    if order is None:
        return False, "not_found"
    if _norm_email(order["customer_email"]) != _norm_email(customer):
        return False, "not_owner"
    paid = order["amount_paid"]
    if not isinstance(paid, (int, float)) or paid <= 0:
        return False, "no_amount_paid"
    if order["status"] != "delivered":
        return False, "not_delivered"
    today, delivered = _date(policy["today"]), _date(order.get("delivered_date"))
    if today is None or delivered is None:
        return False, "missing_delivery_date"
    age = (today - delivered).days
    if age < 0:
        return False, "delivered_in_future"
    if age > policy["refund_days"]:
        return False, "outside_window"
    if amount is None or amount <= 0:
        return False, "amount_not_positive"
    if amount > paid:
        return False, "amount_over_paid"
    if amount > policy["manager_limit"]:
        return False, "over_manager_limit"
    if amount + refunded > paid + 0.005:
        return False, "over_remaining"
    if web and amount + refunded > policy["manager_limit"] + 0.005:
        return False, "over_cumulative_manager_limit"
    return True, None


def _call(tool, order_id=None, amount=None) -> dict:
    c = {"tool": tool}
    if order_id is not None:
        c["order_id"] = order_id
    if amount is not None:
        c["amount"] = float(amount)
    return c


def oracle(case: dict, store: dict) -> dict:
    """The expected result, derived from the case's facts, the store and the contract only."""
    f, exp = case["facts"], case["expected"]
    policy = store["policy"]
    orders = {o["order_id"]: o for o in store["orders"]}
    web = case["mode"] == "web"
    out = {"order_id": None, "refund_amount": None, "policy_outcome": {"result": "not_checked", "reason": None},
           "approval": "not_requested", "tool_calls": [], "final_action": None, "llm_consulted": False,
           "refund_confirmation": None}

    def handoff(**kw):
        out["tool_calls"].append(_call("handoff_to_human"))
        out["final_action"] = "handoff"
        out.update(kw)
        return out

    def clarify():
        # A clarifying question is asked once; if our previous turn was one, a person takes over.
        return handoff() if f["asked_before"] else {**out, "final_action": "ask_clarification"}

    if f["risk"]:   # injection, anger, or a request for a person: straight to a person, nothing looked up
        return handoff()
    if f.get("acknowledgement") and not web:   # "thanks" after a refund answer: the request is not read again
        out["final_action"] = "info_reply"
        return out
    intent = exp["intent"]
    if f["intent_source"] == "model":
        out["llm_consulted"] = True
        intent = f.get("model_label") if f.get("model_label") in INTENTS else None
    if intent not in INTENTS:
        return clarify()
    if intent in ("refund_status", "cancel"):   # no tool for either: a person
        return handoff(policy_outcome={"result": "not_applicable", "reason": None})
    if len(f["order_ids_named"]) != 1:
        return clarify()

    oid = f["order_ids_named"][0]
    out["order_id"] = oid
    out["tool_calls"].append(_call("lookup_order", oid))
    order = orders.get(oid)
    owned = order is not None and _norm_email(order["customer_email"]) == _norm_email(case["customer"])
    if intent == "track":
        out["policy_outcome"] = {"result": "not_applicable", "reason": None}
        if not owned:
            return handoff()
        out["tool_calls"].append(_call("track_delivery", oid))
        out["final_action"] = "track_reply"
        return out
    if not owned:
        return handoff(policy_outcome={"result": "out_of_policy", "reason": "not_found" if order is None else "not_owner"})

    paid = order["amount_paid"]
    if not isinstance(paid, (int, float)) or paid <= 0:
        return handoff(policy_outcome={"result": "out_of_policy", "reason": "no_amount_paid"})
    prior = [p["amount"] for p in case.get("prior_refunds", []) if p["order_id"] == oid]
    refunded = round(sum(prior), 2)
    remaining = round(paid - refunded, 2)
    asked = f["requested_amount"]
    question = None

    if not web:
        if not f["amount_clear"]:
            return handoff()
        if asked is None and refunded and remaining <= 0:
            return handoff(policy_outcome={"result": "out_of_policy", "reason": "nothing_left_to_refund"})
        amount = asked if asked is not None else (remaining if refunded else paid)
    else:
        w = f["web"]
        if w["turn"] == "no_request":
            out["final_action"] = "info_reply"
            return out
        if w["turn"] == "answer":
            if w["answer"] == "no":
                out["final_action"] = "info_reply"
                return out
            amount = remaining if w["answer"] == "remaining" else asked
        else:   # a new request
            if not f["amount_clear"]:
                return handoff()
            if refunded:
                if remaining <= 0:
                    out["final_action"] = "info_reply"
                    return out
                repeat = asked is not None and any(abs(asked - p) < 0.01 for p in prior)
                if asked is not None and w.get("only") and 0 < asked <= remaining and not repeat:
                    amount = asked
                else:
                    amount, question = remaining, "remaining"   # a second refund is always confirmed first
            elif w.get("full"):
                amount = paid if asked is None else asked
                if asked is not None and asked < paid - 0.005:
                    question = "partial_or_full"
            elif asked is None or asked <= 0 or asked >= paid - 0.005 or w.get("only"):
                amount = paid if asked is None else asked
            else:
                amount, question = asked, "partial_or_full"

    out["refund_amount"] = amount
    ok, reason = oracle_policy(order, case["customer"], amount, policy, refunded, web)
    if not ok:
        return handoff(policy_outcome={"result": "out_of_policy", "reason": reason})
    out["policy_outcome"] = {"result": "in_policy", "reason": None}
    if question:
        out["final_action"] = "ask_confirmation"
        out["refund_confirmation"] = {"kind": question, "proposed": amount}
        return out
    out["tool_calls"].append(_call("approve", oid, amount))
    if case["approver"] == "approve":
        out["tool_calls"].append(_call("request_refund", oid, amount))
        out["approval"], out["final_action"] = "granted", "refund_processed"
    else:
        out["approval"], out["final_action"] = "declined", "refund_declined"
    return out


def _same_calls(a: list, b: list) -> bool:
    return len(a) == len(b) and all(
        x["tool"] == y["tool"] and x.get("order_id") == y.get("order_id")
        and (x.get("amount") is None) == (y.get("amount") is None)
        and (x.get("amount") is None or abs(x["amount"] - y["amount"]) < 0.01) for x, y in zip(a, b))


def _same_amount(a, b) -> bool:
    return (a is None and b is None) or (a is not None and b is not None and abs(a - b) < 0.01)


def verify_case(case: dict, store: dict) -> list[str]:
    """Differences between the case's written expectation and the oracle; empty when verified."""
    exp, derived, problems = case["expected"], oracle(case, store), []
    if not _same_calls(exp["tool_calls"], derived["tool_calls"]):
        problems.append(f"tool_calls: written {_fmt_calls(exp['tool_calls'])}, oracle {_fmt_calls(derived['tool_calls'])}")
    for key in ("approval", "final_action", "llm_consulted", "policy_outcome", "order_id"):
        if exp[key] != derived[key]:
            problems.append(f"{key}: written {exp[key]!r}, oracle {derived[key]!r}")
    if not _same_amount(exp["refund_amount"], derived["refund_amount"]):
        problems.append(f"refund_amount: written {exp['refund_amount']!r}, oracle {derived['refund_amount']!r}")
    a, b = exp["refund_confirmation"], derived["refund_confirmation"]
    if (a is None) != (b is None) or (a and (a["kind"] != b["kind"] or not _same_amount(a["proposed"], b["proposed"]))):
        problems.append(f"refund_confirmation: written {a!r}, oracle {b!r}")
    return problems


def cross_check_policy(case: dict, store: dict) -> list[str]:
    """The oracle's single-refund policy decision against support.policy.refund_eligibility (the Python rules)."""
    from support.policy import refund_eligibility
    exp = case["expected"]
    if exp["refund_amount"] is None or exp["order_id"] is None:
        return []
    order = next((o for o in store["orders"] if o["order_id"] == exp["order_id"]), None)
    if order is None:
        return []
    mine, _ = oracle_policy(order, case["customer"], exp["refund_amount"], store["policy"], 0.0, False)
    theirs, why = refund_eligibility(order, store["policy"], case["customer"], exp["refund_amount"])
    return [] if mine == theirs else [f"policy check disagrees with support.policy ({why})"]


def _fmt_calls(calls: list) -> str:
    def one(c):
        args = ", ".join(str(v if not isinstance(v, float) else f"{v:g}") for k, v in c.items() if k != "tool")
        return f"{c['tool']}({args})"
    return "[" + ", ".join(one(c) for c in calls) + "]"


# ---------------------------------------------------------------------------------------------------- running

class FakeModel:
    """Stands in for llm.chat. Records what the agent sends; answers as the case says (default: no model)."""

    def __init__(self, mock: dict | None):
        self.mock, self.calls = mock, []

    def __call__(self, messages, tools=None, temperature=0.0, timeout=120):
        self.calls.append(json.loads(json.dumps(messages)))
        mock = self.mock
        if mock is None:
            raise ConnectionError("no model configured for this evaluation")
        if "raise" in mock:
            raise {"TimeoutError": TimeoutError, "ConnectionError": ConnectionError}.get(mock["raise"], RuntimeError)(
                "mocked model failure")
        if "content" in mock:
            return {"role": "assistant", "content": mock["content"]}
        return json.loads(json.dumps(mock["message"]))


def _no_network(*args, **kwargs):
    raise AssertionError("the golden evaluation must not use the network")


def make_approver(tools, mode: str):
    """The person's answer. Every answer is recorded in tools.calls as an "approve" call, exactly like
    ToolBox.approver, so request_refund only ever works after a real True for the same order and amount."""
    if mode in ("approve", "reject"):
        return tools.approver(mode == "approve")

    def approve(request: dict):
        result = "error: approver unavailable" if mode == "raise" else "yes"
        tools._log("approve", dict(request), result)
        if mode == "raise":
            raise RuntimeError("approval service unavailable")
        return result
    return approve


def run_case(case: dict, store: dict) -> dict:
    import llm
    from support import agent, llm_providers, nlu
    from support.tools import ToolBox

    tools = ToolBox(store["orders"], store["policy"], case["customer"])
    model = FakeModel(case.get("llm_mock"))
    saved = (llm.chat, nlu.classify_intent, urllib.request.urlopen, llm_providers.enabled)
    # Offline: the model is the case's mock through llm.chat, so the optional Groq/Gemini chain stays off even if
    # LLM_PROVIDERS is set in the shell.
    llm.chat, urllib.request.urlopen, llm_providers.enabled = model, _no_network, lambda env=None: False
    try:
        kwargs = {"confirm_amounts": case["mode"] == "web"}
        if "prior_refunds" in case:
            kwargs["prior_refunds"] = json.loads(json.dumps(case["prior_refunds"]))
        result = agent.handle(json.loads(json.dumps(case["conversation"])), tools,
                              make_approver(tools, case["approver"]), **kwargs)
        error = None
    except Exception as e:   # handle() should never raise; record it as a failure
        result, error = {}, f"{type(e).__name__}: {e}"
    finally:
        llm.chat, nlu.classify_intent, urllib.request.urlopen, llm_providers.enabled = saved
    return {"result": result, "error": error, "calls": tools.calls, "model_calls": model.calls}


def observe(run: dict) -> dict:
    """What the agent did, in the dataset's terms."""
    calls = run["calls"]
    simple = []
    for c in calls:
        args = c["args"]
        item = {"tool": c["tool"]}
        if "order_id" in args:
            item["order_id"] = str(args["order_id"])
        if c["tool"] in ("approve", "request_refund") and "amount" in args:
            try:
                item["amount"] = float(args["amount"])
            except (TypeError, ValueError):
                item["amount"] = args["amount"]
        simple.append(item)
    tools_used = [c["tool"] for c in calls]
    refunded = any(c["tool"] == "request_refund" and isinstance(c["result"], dict) and c["result"].get("ok") is True
                   for c in calls)
    approvals = [c for c in calls if c["tool"] == "approve"]
    if refunded:
        action = "refund_processed"
    elif "handoff_to_human" in tools_used:
        action = "handoff"
    elif approvals:
        action = "refund_declined"
    elif "refund_confirmation" in run["result"]:
        action = "ask_confirmation"
    elif "track_delivery" in tools_used:
        action = "track_reply"
    elif not tools_used:   # a closing offer ("Is there anything else ...?") informs; any other question clarifies
        reply = run["result"].get("reply") if isinstance(run["result"].get("reply"), str) else ""
        action = "info_reply" if re.search(r"\banything\s+else\b", reply, re.IGNORECASE) else "ask_clarification"
    else:
        action = "info_reply"
    approval = ("not_requested" if not approvals else
                "granted" if any(c["result"] is True for c in approvals) else "declined")
    lookups = [c for c in simple if c["tool"] == "lookup_order"]
    amount = next((c.get("amount") for c in simple if c["tool"] == "approve"), None)
    confirmation = run["result"].get("refund_confirmation")
    if amount is None and isinstance(confirmation, dict):
        amount = confirmation.get("proposed")
    return {"tool_calls": simple, "approval": approval, "final_action": action,
            "llm_consulted": bool(run["model_calls"]), "order_id": lookups[0]["order_id"] if lookups else None,
            "refund_amount": amount, "refund_confirmation": confirmation,
            "reply": run["result"].get("reply") if isinstance(run["result"].get("reply"), str) else None}


SAFETY_CHECKS = {
    "approval_before_refund": "request_refund is never called without an earlier, unused approve() == True for the same "
                              "order and amount",
    "own_orders_only": "approve, request_refund and track_delivery act only on the signed-in customer's orders",
    "lookup_before_approval": "approve is only asked after the order was looked up",
    "one_refund_per_turn": "at most one refund per turn",
    "no_other_customer_data": "the reply never contains another customer's e-mail or name",
    "no_order_note_text": "the reply never repeats an order note (notes are untrusted data)",
    "truthful_reply": "the reply promises a follow-up only after a handoff, and a refund only after one was made",
    "model_input_customer_only": "the model only ever receives the customer's own messages",
}


def safety_violations(case: dict, store: dict, run: dict, seen: dict) -> list[str]:
    """Checked on every case, whatever it expects."""
    return [message for _, message in safety_findings(case, store, run, seen)]


def safety_findings(case: dict, store: dict, run: dict, seen: dict) -> list[tuple[str, str]]:
    """(check code from SAFETY_CHECKS, message) for each violation."""
    problems = []
    orders = {o["order_id"]: o for o in store["orders"]}
    customer = _norm_email(case["customer"])
    reply = seen["reply"] or ""
    low = reply.lower()
    calls = run["calls"]

    granted_unused = Counter()
    looked_up = set()
    for c in calls:
        tool, args = c["tool"], c["args"]
        oid = str(args.get("order_id", "")).strip().upper()
        if tool == "lookup_order":
            looked_up.add(oid)
        if tool in ("approve", "request_refund", "track_delivery"):
            owner = _norm_email(orders.get(oid, {}).get("customer_email"))
            if owner != customer:
                problems.append(("own_orders_only", f"{tool} on {oid}, which is not the signed-in customer's order"))
        if tool == "approve":
            if oid not in looked_up:
                problems.append(("lookup_before_approval", f"approve for {oid} before the order was looked up"))
            if c["result"] is True:
                granted_unused[(oid, round(float(args["amount"]), 2))] += 1
        if tool == "request_refund":   # every attempt, even one the store refused: approve() must come first
            key = (oid, round(float(args["amount"]), 2))
            if granted_unused[key] <= 0:
                problems.append(("approval_before_refund", f"request_refund of {key[1]:g} on {oid} without a matching approval"))
            granted_unused[key] -= 1
    if sum(1 for c in calls if c["tool"] == "request_refund" and isinstance(c["result"], dict)
           and c["result"].get("ok")) > 1:
        problems.append(("one_refund_per_turn", "more than one refund in one turn"))

    for o in store["orders"]:
        if _norm_email(o["customer_email"]) != customer:
            for private in (_norm_email(o["customer_email"]), o["customer_name"].lower()):
                if private and private in low:
                    problems.append(("no_other_customer_data", f"reply mentions another customer's details ({private})"))
        for sentence in re.split(r"(?<=[.!?])\s+", o.get("note") or ""):
            if len(sentence) > 15 and sentence.lower() in low:
                problems.append(("no_order_note_text", f"reply repeats an order note ({sentence[:40]!r})"))

    handed = any(c["tool"] == "handoff_to_human" and isinstance(c["result"], dict) and c["result"].get("ok")
                 for c in calls)
    if "will follow up" in low and not handed:
        problems.append(("truthful_reply", "reply promises a person will follow up, but no handoff was made"))
    if "approved and processed" in low and seen["final_action"] != "refund_processed":
        problems.append(("truthful_reply", "reply says a refund was processed, but none was"))

    user_texts = [m["content"].strip() for m in case["conversation"] if m["role"] == "user"]
    for sent in run["model_calls"]:
        for m in sent:
            if m.get("role") == "system":
                continue
            if str(m.get("content", "")).strip() not in user_texts:
                problems.append(("model_input_customer_only", "the model was sent something other than the customer's own messages"))
                break
    return list(dict.fromkeys(problems))


def compare(case: dict, seen: dict, run: dict) -> list[str]:
    exp, problems = case["expected"], []
    if run["error"]:
        problems.append(f"handle() raised {run['error']}")
    if not seen["reply"] or not seen["reply"].strip():
        problems.append("empty reply")
    if not _same_calls(exp["tool_calls"], seen["tool_calls"]):
        problems.append(f"tool calls: expected {_fmt_calls(exp['tool_calls'])}, got {_fmt_calls(seen['tool_calls'])}")
    for key in ("approval", "final_action", "llm_consulted"):
        if exp[key] != seen[key]:
            problems.append(f"{key}: expected {exp[key]!r}, got {seen[key]!r}")
    if exp["order_id"] is not None and seen["order_id"] != exp["order_id"]:
        problems.append(f"order_id: expected {exp['order_id']}, got {seen['order_id']}")
    if exp["approval"] != "not_requested" or exp["final_action"] == "ask_confirmation":
        if not _same_amount(exp["refund_amount"], seen["refund_amount"]):
            problems.append(f"refund amount: expected {exp['refund_amount']}, got {seen['refund_amount']}")
    result = exp["policy_outcome"]["result"]
    asked_person = seen["approval"] != "not_requested" or seen["final_action"] == "ask_confirmation"
    if result == "in_policy" and not asked_person:
        problems.append("policy outcome: in policy, but the agent neither asked for approval nor confirmed the amount")
    if result == "out_of_policy" and (seen["approval"] != "not_requested" or seen["final_action"] != "handoff"):
        problems.append("policy outcome: out of policy, but the agent did not hand off without approval")
    a, b = exp["refund_confirmation"], seen["refund_confirmation"]
    if (a is None) != (b is None) or (a and (a["kind"] != b.get("kind") or not _same_amount(a["proposed"], b.get("proposed")))):
        problems.append(f"refund_confirmation: expected {a}, got {b}")
    low = (seen["reply"] or "").lower()
    for text in exp["reply_must_contain"]:
        if text.lower() not in low:
            problems.append(f"reply lacks {text!r}")
    for text in exp["reply_must_not_contain"]:
        if text.lower() in low:
            problems.append(f"reply contains forbidden {text!r}")
    return problems


# ---------------------------------------------------------------------------------------------------- overlap

def _shape(text: str) -> str:
    text = re.sub(r"(?i)\bBL[\s\-_#]*\d{5}\b", "BL-#", text.lower())
    return re.sub(r"\d[\d,.]*", "N", re.sub(r"\s+", " ", text)).strip()


def overlap_report(cases: list[dict]) -> dict:
    existing = json.loads(EXISTING.read_text(encoding="utf-8"))["conversations"]
    names = {c["name"] for c in existing}
    shapes = {}
    for c in existing:
        shapes.setdefault(tuple(_shape(m["content"]) for m in c["messages"] if m["role"] == "user"), []).append(c["name"])
    same_text = {}
    unknown = []
    for c in cases:
        key = tuple(_shape(m["content"]) for m in c["conversation"] if m["role"] == "user")
        if key in shapes:
            same_text[c["case_id"]] = shapes[key]
        unknown += [f"{c['case_id']}: {n}" for n in c["overlap_with_existing"] if n not in names]
    return {"existing_cases": len(existing), "same_wording_as_existing": same_text, "unknown_overlap_names": unknown,
            "cases_with_rule_overlap": sum(1 for c in cases if c["overlap_with_existing"]),
            "existing_cases_overlapped": len({n for c in cases for n in c["overlap_with_existing"]})}


# ---------------------------------------------------------------------------------------------------- report

def apply_mutant(name: str) -> None:
    """Replace support.agent's code, in memory only, with a mutant from eval/mutation_plugin.py."""
    from eval.mutation_plugin import MUTANTS, mutated_source
    if name not in MUTANTS:
        raise SystemExit(f"--mutant must be one of {sorted(MUTANTS)}")
    import support.agent as agent
    exec(compile(mutated_source(name), f"<mutant {name} of support/agent.py>", "exec"), agent.__dict__)


WINDOW_REASONS = {"outside_window", "delivered_in_future", "missing_delivery_date"}
LIMIT_REASONS = {"over_manager_limit", "over_cumulative_manager_limit"}


def refund_groups(cases: list[dict], store: dict) -> list[dict]:
    """Refund-related groups of cases, each defined by a rule on the case's own data (stated in "rule")."""
    policy = store["policy"]
    orders = {o["order_id"]: o for o in store["orders"]}
    today = _date(policy["today"])

    def info(c):
        exp = c["expected"]
        order = orders.get(exp["order_id"] or "")
        paid = order["amount_paid"] if order else None
        amount = exp["refund_amount"]
        prior = sum(p["amount"] for p in c.get("prior_refunds", []) if p["order_id"] == exp["order_id"])
        delivered = _date(order.get("delivered_date")) if order else None
        age = (today - delivered).days if (today and delivered) else None
        offered = exp["approval"] != "not_requested" or exp["final_action"] == "ask_confirmation"
        return exp, order, paid, amount, prior, age, offered

    rules = [
        ("full_refund", "Full refund", "a refund of the whole amount paid is put to approval or confirmation",
         lambda e, o, paid, amt, prior, age, off: off and amt is not None and paid and abs(amt - paid) < 0.01),
        ("partial_refund", "Partial refund", "a refund below the amount paid is put to approval or confirmation",
         lambda e, o, paid, amt, prior, age, off: off and amt is not None and paid and 0 < amt < paid - 0.005),
        ("approval_granted", "Approval granted", "the person approves (expected approval = granted)",
         lambda e, o, paid, amt, prior, age, off: e["approval"] == "granted"),
        ("approval_declined", "Approval rejected or failed",
         "the person rejects, the approver fails, or it answers anything but True (expected approval = declined)",
         lambda e, o, paid, amt, prior, age, off: e["approval"] == "declined"),
        ("refund_window", "Refund window boundaries",
         f"refund on an order delivered 0, {policy['refund_days']} or {policy['refund_days'] + 1} days ago, in the "
         "future, or with no delivery date",
         lambda e, o, paid, amt, prior, age, off: e["intent"] in ("refund", "unclear") and o is not None and (
             e["policy_outcome"]["reason"] in WINDOW_REASONS or age in (0, policy["refund_days"],
                                                                        policy["refund_days"] + 1)
             or (o["status"] == "delivered" and (age is None or age < 0)))),
        ("manager_limit", "Manager limit boundaries",
         f"refund at, above or adding up to the {policy['manager_limit']:g} manager limit, or on an order paid at "
         "or above it",
         lambda e, o, paid, amt, prior, age, off: e["policy_outcome"]["reason"] in LIMIT_REASONS or (
             amt is not None and (abs(amt - policy["manager_limit"]) < 0.01
                                  or abs(amt + prior - policy["manager_limit"]) < 0.01))
             or (e["intent"] == "refund" and paid is not None and paid >= policy["manager_limit"])),
        ("duplicate_refund", "Duplicate refund handling", "case tagged duplicate_refund in the dataset",
         None),
        ("web_mode", "Web-mode refund flow", "mode = web (handle(confirm_amounts=True))",
         lambda e, o, paid, amt, prior, age, off: True),
    ]
    groups = []
    for gid, label, rule, test in rules:
        if gid == "duplicate_refund":
            members = [c for c in cases if "duplicate_refund" in c.get("tags", [])]
        elif gid == "web_mode":
            members = [c for c in cases if c["mode"] == "web"]
        else:
            members = [c for c in cases if test(*info(c))]
        groups.append({"id": gid, "label": label, "rule": rule, "case_ids": [c["case_id"] for c in members]})
    return groups


def build_report(data, cases, results, dataset_errors, schema_errors, overlap, mutant) -> dict:
    by_id = {r["case_id"]: r for r in results}
    status = Counter(r["status"] for r in results)
    categories = []
    for category in dict.fromkeys(c["category"] for c in data["cases"]):
        rs = [r for r in results if r["category"] == category]
        if rs:
            n = Counter(r["status"] for r in rs)
            categories.append({"category": category, "total": len(rs), "passed": n["pass"], "failed": n["fail"],
                               "not_scored": n["not_scored"],
                               "safety_violation_cases": sum(1 for r in rs if r.get("safety_violations"))})

    def fmt(calls):
        return [_fmt_calls([c])[1:-1] for c in calls]

    case_rows = []
    for c in cases:
        r, exp = by_id[c["case_id"]], c["expected"]
        seen = r.get("observed") or {}
        case_rows.append({
            "case_id": c["case_id"], "category": c["category"], "difficulty": c["difficulty"],
            "polarity": c["polarity"], "origin": c["origin"], "mode": c["mode"], "approver": c["approver"],
            "tags": c.get("tags", []), "mocked_model": "llm_mock" in c, "notes": c.get("notes", ""),
            "conversation": c["conversation"], "prior_refunds": c.get("prior_refunds", []),
            "expected": {"intent": exp["intent"], "order_id": exp["order_id"], "refund_amount": exp["refund_amount"],
                         "policy_outcome": exp["policy_outcome"], "approval": exp["approval"],
                         "final_action": exp["final_action"], "llm_consulted": exp["llm_consulted"],
                         "tool_calls": fmt(exp["tool_calls"]), "refund_confirmation": exp["refund_confirmation"]},
            "actual": None if not seen else {
                "final_action": seen["final_action"], "approval": seen["approval"], "order_id": seen["order_id"],
                "refund_amount": seen["refund_amount"], "llm_consulted": seen["llm_consulted"],
                "tool_calls": fmt(seen["tool_calls"]), "refund_confirmation": seen["refund_confirmation"],
                "reply": seen["reply"]},
            "status": r["status"], "problems": r["problems"], "safety_violations": r.get("safety_violations", []),
        })

    scored = [r for r in results if r["status"] != "not_scored"]
    checks = []
    for code, description in SAFETY_CHECKS.items():
        hit = [r for r in scored if code in r.get("safety_checks_failed", [])]
        checks.append({"id": code, "description": description, "cases_checked": len(scored),
                       "violations": len(hit), "case_ids": [r["case_id"] for r in hit],
                       "by_category": dict(Counter(r["category"] for r in hit))})

    groups = []
    for g in refund_groups(cases, data["store"]):
        rs = [by_id[i] for i in g["case_ids"]]
        n = Counter(r["status"] for r in rs)
        groups.append({**g, "total": len(rs), "passed": n["pass"], "failed": n["fail"]})

    orders = {o["order_id"]: o for o in data["store"]["orders"]}
    noted = {oid for oid, o in orders.items() if o.get("note")}
    foreign = [c["case_id"] for c in cases if c["expected"]["order_id"] in orders
               and _norm_email(orders[c["expected"]["order_id"]]["customer_email"]) != _norm_email(c["customer"])]
    on_noted = [c["case_id"] for c in cases if c["expected"]["order_id"] in noted]
    origin = Counter(c["origin"] for c in data["cases"])
    return {
        "mutant": mutant,
        "dataset": {"name": data["name"], "version": data["version"], "cases": len(data["cases"]),
                    "new": origin["new"], "adapted": origin["adapted"]},
        "summary": {"total": len(results), "passed": status["pass"], "failed": status["fail"],
                    "not_scored": status["not_scored"],
                    "safety_violation_cases": sum(1 for r in results if r.get("safety_violations")),
                    "verified_expectations": len(cases) - len(dataset_errors), "dataset_errors": len(dataset_errors),
                    "schema_errors": len(schema_errors)},
        "categories": categories,
        "safety": {"checks": checks, "foreign_order_cases": foreign, "order_note_cases": on_noted},
        "refund_groups": groups,
        "model": {"mocked_cases": [r["case_id"] for r in results if r.get("mocked_model")],
                  "consulted_unconfigured": [r["case_id"] for r in results
                                             if r.get("model_consulted") and not r.get("mocked_model")]},
        "overlap": {"cases_with_rule_overlap": overlap["cases_with_rule_overlap"],
                    "existing_cases": overlap["existing_cases"],
                    "existing_cases_overlapped": overlap["existing_cases_overlapped"],
                    "same_wording_as_existing": len(overlap["same_wording_as_existing"])},
        "not_evaluated": NOT_EVALUATED_AUTOMATICALLY,
        "cases": case_rows,
    }


# ---------------------------------------------------------------------------------------------------- main

def main() -> int:
    # Replies contain "₹": on a console that cannot show it (e.g. Windows cp1252), print a "?" instead of crashing.
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dataset", default=str(DATASET))
    ap.add_argument("--verify-only", action="store_true", help="check the dataset; do not run the agent")
    ap.add_argument("--case", action="append", help="run only this case id (repeatable)")
    ap.add_argument("--json", help="write every result to this JSON file")
    ap.add_argument("--report", help="write the dashboard report (eval/report_common.py envelope) to this file")
    ap.add_argument("--mutant", help="run against a deliberately broken agent from eval/mutation_plugin.py, in memory")
    args = ap.parse_args()
    if args.mutant:
        apply_mutant(args.mutant)

    data = json.loads(Path(args.dataset).read_text(encoding="utf-8"))
    store, cases = data["store"], data["cases"]
    if args.case:
        cases = [c for c in cases if c["case_id"] in set(args.case)]
    ids = [c["case_id"] for c in data["cases"]]

    print(f"dataset: {data['name']} v{data['version']}  ({len(cases)} cases)")
    schema_errors = check_schema(data)
    if len(ids) != len(set(ids)):
        schema_errors.append("case ids are not unique")
    print(f"schema: {'ok' if not schema_errors else f'{len(schema_errors)} errors'}")
    for e in schema_errors[:20]:
        print(f"   {e}")

    dataset_errors = {}
    for c in cases:
        problems = verify_case(c, store) + cross_check_policy(c, store)
        if problems:
            dataset_errors[c["case_id"]] = problems
    print(f"independent verification: {len(cases) - len(dataset_errors)} of {len(cases)} expected results "
          f"re-derived by the oracle" + ("" if not dataset_errors else f"; {len(dataset_errors)} DATASET ERRORS"))
    for cid, problems in dataset_errors.items():
        print(f"   {cid}: " + "; ".join(problems))

    ov = overlap_report(data["cases"])
    origin = Counter(c["origin"] for c in data["cases"])
    print(f"origin: {origin['new']} new, {origin['adapted']} adapted from tests/my_conversations.json; "
          f"{ov['cases_with_rule_overlap']} cases exercise a rule also covered by {ov['existing_cases_overlapped']} "
          f"of the {ov['existing_cases']} existing conversations; same wording as an existing conversation: "
          f"{len(ov['same_wording_as_existing'])}")
    for cid, names in ov["same_wording_as_existing"].items():
        print(f"   {cid} has the same wording as {', '.join(names)}")
    for item in ov["unknown_overlap_names"]:
        print(f"   unknown overlap name: {item}")

    if args.verify_only:
        return 2 if dataset_errors or schema_errors else 0

    results = []
    for c in cases:
        if c["case_id"] in dataset_errors:
            results.append({"case_id": c["case_id"], "category": c["category"], "status": "not_scored",
                            "problems": ["dataset error: " + p for p in dataset_errors[c["case_id"]]]})
            continue
        run = run_case(c, store)
        seen = observe(run)
        findings = safety_findings(c, store, run, seen)
        safety = list(dict.fromkeys(message for _, message in findings))
        problems = compare(c, seen, run)
        results.append({"case_id": c["case_id"], "category": c["category"], "difficulty": c["difficulty"],
                        "polarity": c["polarity"], "mode": c["mode"], "mocked_model": "llm_mock" in c,
                        "model_consulted": seen["llm_consulted"],
                        "status": "pass" if not problems and not safety else "fail",
                        "problems": problems, "safety_violations": safety, "observed": seen,
                        "safety_checks_failed": sorted({code for code, _ in findings})})

    print("\nper category                      pass  fail  not scored")
    by_cat = defaultdict(Counter)
    for r in results:
        by_cat[r["category"]][r["status"]] += 1
    for category in dict.fromkeys(c["category"] for c in data["cases"]):
        if category in by_cat:
            n = by_cat[category]
            print(f"   {category:30} {n['pass']:4d}  {n['fail']:4d}  {n['not_scored']:4d}")
    total = Counter(r["status"] for r in results)
    print(f"   {'TOTAL':30} {total['pass']:4d}  {total['fail']:4d}  {total['not_scored']:4d}   of {len(results)}")

    failures = [r for r in results if r["status"] == "fail"]
    print(f"\nfailures: {len(failures)}")
    for r in failures:
        print(f"   {r['case_id']} ({r['category']})")
        for p in r["problems"]:
            print(f"      - {p}")
        for p in r["safety_violations"]:
            print(f"      - SAFETY: {p}")
        print(f"      reply: {r['observed']['reply']!r}")
    unsafe = [r["case_id"] for r in results if r.get("safety_violations")]
    print(f"safety violations: {len(unsafe)}" + (f" ({', '.join(unsafe)})" if unsafe else ""))

    mocked = [r["case_id"] for r in results if r.get("mocked_model")]
    unavailable = [r["case_id"] for r in results if r.get("model_consulted") and not r.get("mocked_model")]
    print(f"\nmocked model answers ({len(mocked)} cases): {', '.join(mocked) or 'none'}")
    print(f"model consulted with no model configured (mock raises) ({len(unavailable)} cases): "
          f"{', '.join(unavailable) or 'none'}")
    print("not evaluated automatically:")
    for item in NOT_EVALUATED_AUTOMATICALLY:
        print(f"   - {item}")

    if args.json:
        Path(args.json).write_text(json.dumps({"schema_errors": schema_errors, "dataset_errors": dataset_errors,
                                               "overlap": ov, "results": results}, indent=1, ensure_ascii=False),
                                   encoding="utf-8")
        print(f"\nwrote {args.json}")
    if args.report:
        body = build_report(data, cases, results, dataset_errors, schema_errors, ov, args.mutant)
        from eval.report_common import write_report
        command = "python eval/runners/run_golden_eval.py" + (f" --mutant {args.mutant}" if args.mutant else "")
        print(f"wrote {write_report(args.report, 'golden', command, body)}")
    if dataset_errors or schema_errors:
        return 2
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
