"""Compatibility: compare default-mode handle() before and after the refund-confirmation change.

Run from the repository root:

    python eval/run_compat.py                  # synthetic store made by data/generate.py from a fixed fake email
    python eval/run_compat.py --data data      # your own generated store (data/ is not committed)
    python eval/run_compat.py --json compat.json
    python eval/run_compat.py --report eval/reports/compat.json   # dashboard report (counts only, no store data)

The corpus is 60 conversations per order (27 message patterns x approved/rejected, 2 with another customer signed
in, 4 multi-turn) plus the custom conversations x approved/rejected. With a 160-order store and the 61 custom
conversations that is 9,722 (9,688 with the original 44). Tool calls (with arguments, free-text reasons removed) and
replies are compared separately.

Every difference is classified (see classify()): an accepted refund-intent change ("amount back" read as a refund,
exactly like the old agent's "refund Rs N"), an approved handoff explanation (same tool calls; one of the five
approved sentences in front of the exact original handoff reply), an approved custom-conversation change (a named
custom conversation listed in eval/compat_approved_changes.json whose new tool calls and reply are exactly the ones
listed there), or unexpected. The exit code is 0 either way: read the "unexpected" line.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import re
import subprocess
import sys
import tempfile
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WORKER = Path(__file__).resolve().parent / "compat_worker.py"
FIXTURE_EMAIL = "eval.fixture@example.com"   # synthetic seed: never a real person
BACK_TEMPLATES = {12: "BL-x: only N rupees back", 13: "I want Rs N back for BL-x"}
REFUND_HALF_TEMPLATE = 5   # "refund Rs {half} for {id}": the same request, worded the old way

# The approved handoff explanations, written out here rather than imported from support/agent.py: if the agent's
# wording changes, the change shows up as unexpected until it is approved here too (tests/test_compat_classification.py
# checks that the two lists agree).
APPROVED_HANDOFF_EXPLANATIONS = {
    "not_delivered": "Your order hasn't been delivered yet, so it isn't eligible for a refund at this stage.",
    "refund_window": "This order is outside our refund window, so I can't process the refund automatically.",
    "additional_approval": "This refund requires additional approval.",
    "other_policy": "I can't process this refund automatically.",
    "generic": "I can't complete this request automatically.",
}
# The original handoff reply, exactly as the agent words it when handoff_to_human opened a ticket.
ORIGINAL_HANDOFF = re.compile(r"I've passed this to our support team(?: \(ticket TK-\d+\))?\. "
                              r"A person will follow up with you soon\.")

IDENTICAL, REFUND_INTENT, HANDOFF_UX, UNEXPECTED = "identical", "refund_intent", "handoff_ux", "unexpected"
APPROVED_CUSTOM = "approved_custom"

# Approved changes for individual custom conversations, each with its reason, exact expected tool calls and reply,
# and the tools it must never call. Only conversations named there can be approved this way; the generated corpus
# (message patterns and multi-turn conversations) never can.
APPROVED_CHANGES_FILE = Path(__file__).resolve().parent / "compat_approved_changes.json"
APPROVED_CHANGE_GROUPS = ("injection", "anger", "wants_person", "unreadable_amount", "tracking")
MONEY_TOOLS = ("approve", "request_refund")
CHANGE_FIELDS = {"conversation", "group", "before", "reason", "expected_calls", "expected_reply", "forbidden_tools"}


def load_approved_changes(path: Path = APPROVED_CHANGES_FILE) -> dict:
    """{conversation name: entry}. Raises ValueError if an entry is incomplete, duplicated, in an unknown group,
    allows approve or request_refund, or expects a call to one of its own forbidden tools."""
    entries = json.loads(Path(path).read_text(encoding="utf-8"))["changes"]
    out = {}
    for e in entries:
        name = e.get("conversation")
        if set(e) != CHANGE_FIELDS:
            raise ValueError(f"{name}: fields must be exactly {sorted(CHANGE_FIELDS)}")
        if name in out:
            raise ValueError(f"{name}: listed twice")
        if e["group"] not in APPROVED_CHANGE_GROUPS:
            raise ValueError(f"{name}: unknown group {e['group']!r}")
        if not all(isinstance(e[k], str) and e[k].strip() for k in ("before", "reason", "expected_reply")):
            raise ValueError(f"{name}: before, reason and expected_reply must be written out")
        if not set(MONEY_TOOLS) <= set(e["forbidden_tools"]):
            raise ValueError(f"{name}: approve and request_refund must be forbidden")
        calls = e["expected_calls"]
        if not (isinstance(calls, list) and calls and all(isinstance(c, list) and len(c) == 2 and
                                                          isinstance(c[0], str) and isinstance(c[1], dict)
                                                          for c in calls)):
            raise ValueError(f"{name}: expected_calls must be a non-empty list of [tool, arguments]")
        if any(c[0] in e["forbidden_tools"] for c in calls):
            raise ValueError(f"{name}: expects a call to a forbidden tool")
        out[name] = e
    return out


APPROVED_CUSTOM_CHANGES = load_approved_changes()


def approved_custom_change(new: dict, approved: dict | None = None) -> str | None:
    """The conversation's name if it is listed as an approved change and the new run matches its entry exactly:
    the same tool calls with the same arguments, the same handle() result ({"reply": expected_reply} and nothing
    else), and no forbidden tool. Otherwise None."""
    name = new["key"].get("custom")
    entry = (APPROVED_CUSTOM_CHANGES if approved is None else approved).get(name) if name else None
    if entry is None:
        return None
    if any(c[0] in entry["forbidden_tools"] for c in new["calls"]):
        return None
    if new["calls"] != entry["expected_calls"] or new["reply"] != {"reply": entry["expected_reply"]}:
        return None
    return name


def handoff_explanation(old_reply, new_reply) -> str | None:
    """The approved explanation's id if the new reply is exactly <approved sentence> + " " + the old reply, the old
    reply is the original handoff reply, and nothing else in handle()'s result changed. Otherwise None."""
    if not isinstance(old_reply, dict) or not isinstance(new_reply, dict):
        return None
    if {k: v for k, v in old_reply.items() if k != "reply"} != {k: v for k, v in new_reply.items() if k != "reply"}:
        return None
    old_text, new_text = old_reply.get("reply"), new_reply.get("reply")
    if not isinstance(old_text, str) or not isinstance(new_text, str) or not ORIGINAL_HANDOFF.fullmatch(old_text):
        return None
    return next((name for name, sentence in APPROVED_HANDOFF_EXPLANATIONS.items()
                 if new_text == f"{sentence} {old_text}"), None)


def _ends_in_handoff(calls) -> bool:
    return bool(calls) and calls[-1][0] == "handoff_to_human"


def classify(old: dict, new: dict, old_refund_rs_n: dict, approved: dict | None = None) -> tuple[str, str | None]:
    """How one conversation changed: (IDENTICAL | REFUND_INTENT | HANDOFF_UX | APPROVED_CUSTOM | UNEXPECTED, the
    approved explanation id or, for APPROVED_CUSTOM, the conversation's name).

    REFUND_INTENT: an "amount back" message (BACK_TEMPLATES) whose new tool calls are exactly the old agent's calls
        for the same order and approval answer worded "refund Rs N for BL-x", and whose reply is the old agent's reply
        to that, unchanged or with an approved explanation in front of its handoff reply.
    HANDOFF_UX: the same tool calls, ending in handoff_to_human, and the reply is an approved explanation in front of
        the exact original handoff reply (same ticket reference).
    APPROVED_CUSTOM: a custom conversation named in eval/compat_approved_changes.json whose new run matches its
        entry exactly (approved_custom_change()).
    Anything else that differs is UNEXPECTED; tool calls may differ only in REFUND_INTENT and APPROVED_CUSTOM.
    old_refund_rs_n: {(order, approve): old record of "refund Rs N for BL-x"}.
    approved: the approved custom changes (default: the ones loaded from eval/compat_approved_changes.json).
    """
    if old["calls"] == new["calls"] and old["reply"] == new["reply"]:
        return IDENTICAL, None
    key = old["key"]
    if key.get("template") in BACK_TEMPLATES:
        ref = old_refund_rs_n.get((key.get("order"), key.get("approve")))
        if ref is not None and new["calls"] == ref["calls"]:
            if new["reply"] == ref["reply"]:
                return REFUND_INTENT, None
            name = handoff_explanation(ref["reply"], new["reply"]) if _ends_in_handoff(new["calls"]) else None
            if name:
                return REFUND_INTENT, name
        return UNEXPECTED, None
    if new["calls"] == old["calls"] and _ends_in_handoff(new["calls"]):
        name = handoff_explanation(old["reply"], new["reply"])
        if name:
            return HANDOFF_UX, name
    name = approved_custom_change(new, approved)
    if name:
        return APPROVED_CUSTOM, name
    return UNEXPECTED, None


def make_fixture(out: Path) -> Path:
    spec = importlib.util.spec_from_file_location("bl_generate", ROOT / "data" / "generate.py")
    generate = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(generate)
    generate.make(FIXTURE_EMAIL, out=out)
    return out


def run_worker(impl: str, data: Path, out: Path) -> list:
    subprocess.run([sys.executable, str(WORKER), "--impl", impl, "--data", str(data), "--out", str(out)],
                   cwd=ROOT, check=True)
    return json.loads(out.read_text(encoding="utf-8"))


def label(key: dict) -> str:
    if "custom" in key:
        return "custom conversation"
    t = key["template"]
    if isinstance(t, int):
        return BACK_TEMPLATES.get(t, f"message pattern {t}")
    return t


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data", help="directory with orders.json and policy.json (default: a synthetic store)")
    ap.add_argument("--json", help="also write the summary as JSON")
    ap.add_argument("--show", type=int, default=3, help="example differences to print (default 3)")
    ap.add_argument("--report", help="write the dashboard report (counts only) to this file")
    args = ap.parse_args()

    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        if args.data:
            data, source = Path(args.data), f"store in {args.data}"
        else:
            data, source = make_fixture(tmp / "store"), f"synthetic store (data/generate.py, seed {FIXTURE_EMAIL})"
        old = run_worker("baseline", data, tmp / "old.json")
        new = run_worker("current", data, tmp / "new.json")

    assert len(old) == len(new) and all(o["key"] == n["key"] for o, n in zip(old, new)), "corpora differ"
    orders = len({o["key"]["order"] for o in old if "order" in o["key"]})
    calls_diff = [(o, n) for o, n in zip(old, new) if o["calls"] != n["calls"]]
    reply_diff = [(o, n) for o, n in zip(old, new) if o["reply"] != n["reply"]]
    either = [(o, n) for o, n in zip(old, new) if o["calls"] != n["calls"] or o["reply"] != n["reply"]]
    calls_only = len([1 for o, n in calls_diff if o["reply"] == n["reply"]])
    reply_only = len([1 for o, n in reply_diff if o["calls"] == n["calls"]])

    by_kind = Counter(label(o["key"]) for o, _ in either)
    old_refund = {(o["key"]["order"], o["key"]["approve"]): o for o in old
                  if o["key"].get("template") == REFUND_HALF_TEMPLATE}
    classes = [(o, n, *classify(o, n, old_refund)) for o, n in either]
    counts = Counter(c for _, _, c, _ in classes)
    unexpected = [(o, n) for o, n, c, _ in classes if c == UNEXPECTED]
    handoff_by = Counter(name for _, _, c, name in classes if c == HANDOFF_UX)
    custom_by = Counter(name for _, _, c, name in classes if c == APPROVED_CUSTOM)
    custom_groups = Counter(APPROVED_CUSTOM_CHANGES[name]["group"] for _, _, c, name in classes
                            if c == APPROVED_CUSTOM)
    listed_not_seen = [name for name in APPROVED_CUSTOM_CHANGES if name not in custom_by]
    intent_with_explanation = sum(1 for _, _, c, name in classes if c == REFUND_INTENT and name)
    per_pattern: dict[str, Counter] = {}
    for o, _, c, _ in classes:
        per_pattern.setdefault(label(o["key"]), Counter())[c] += 1

    summary = {
        "source": source, "orders": orders, "conversations": len(old),
        "identical": len(old) - len(either), "different": len(either),
        "refund_intent_changes": counts[REFUND_INTENT],
        "refund_intent_changes_with_handoff_explanation": intent_with_explanation,
        "approved_handoff_changes": counts[HANDOFF_UX],
        "approved_handoff_changes_by_explanation": {k: handoff_by[k] for k in APPROVED_HANDOFF_EXPLANATIONS},
        "approved_custom_changes": counts[APPROVED_CUSTOM],
        "approved_custom_changes_by_group": {g: custom_groups[g] for g in APPROVED_CHANGE_GROUPS},
        "approved_custom_changes_not_seen": listed_not_seen,
        "unexpected": len(unexpected),
        "tool_call_differences": len(calls_diff), "reply_differences": len(reply_diff),
        "tool_calls_only": calls_only, "reply_only": reply_only, "both": len(calls_diff) - calls_only,
        "by_kind": dict(by_kind),
    }
    print(f"source:                         {source}")
    print(f"orders in store:                {orders}")
    print(f"conversations compared:         {len(old)}")
    print(f"identical (calls and reply):    {summary['identical']}")
    print(f"different:                      {summary['different']}")
    print(f"  tool-call differences:        {summary['tool_call_differences']}")
    print(f"  reply differences:            {summary['reply_differences']}")
    print(f"  calls only / reply only / both: {calls_only} / {reply_only} / {summary['both']}")
    print("differences by message pattern:")
    for kind, n in by_kind.most_common():
        print(f"  {n:6d}  {kind}")
    print("classification of the differences:")
    print(f"  accepted refund-intent changes ('amount back' = old 'refund Rs N for BL-x'): {counts[REFUND_INTENT]}"
          f"  ({intent_with_explanation} of them with an approved handoff explanation)")
    print(f"  approved handoff explanations (same calls, sentence + original handoff reply): {counts[HANDOFF_UX]}")
    for name in APPROVED_HANDOFF_EXPLANATIONS:
        print(f"      {handoff_by[name]:6d}  {name}")
    print(f"  approved custom-conversation changes (eval/compat_approved_changes.json): {counts[APPROVED_CUSTOM]}"
          f"  ({len(custom_by)} conversations)")
    for group in APPROVED_CHANGE_GROUPS:
        print(f"      {custom_groups[group]:6d}  {group}")
    if listed_not_seen:
        print(f"      listed but not seen as a matching difference: {', '.join(listed_not_seen)}")
    print(f"  unexpected:                   {len(unexpected)}")
    for o, n in (unexpected or either)[:args.show]:
        print("\nexample:", json.dumps(o["messages"], ensure_ascii=False))
        print("  before:", json.dumps([c[0] for c in o["calls"]]), "|", o["reply"]["reply"][:100])
        print("  after: ", json.dumps([c[0] for c in n["calls"]]), "|", n["reply"]["reply"][:100])
    if args.json:
        Path(args.json).write_text(json.dumps(summary, indent=1, ensure_ascii=False), encoding="utf-8")
        print(f"\nwrote {args.json}")
    if args.report:
        sys.path.insert(0, str(ROOT))
        from eval.report_common import write_report
        body = {"source": "own store (counts only)" if args.data else "synthetic store (data/generate.py, fixed fake seed)",
                "summary": {"conversations": summary["conversations"], "orders": orders,
                            "identical": summary["identical"], "different": summary["different"],
                            "refund_intent_changes": counts[REFUND_INTENT],
                            "refund_intent_changes_with_handoff_explanation": intent_with_explanation,
                            "approved_handoff_changes": counts[HANDOFF_UX],
                            "approved_custom_changes": counts[APPROVED_CUSTOM],
                            "expected_changes": counts[REFUND_INTENT] + counts[HANDOFF_UX] + counts[APPROVED_CUSTOM],
                            "unexpected_changes": summary["unexpected"],
                            "tool_call_differences": summary["tool_call_differences"],
                            "reply_differences": summary["reply_differences"],
                            "tool_calls_only": calls_only, "reply_only": reply_only, "both": summary["both"]},
                "by_pattern": [{"pattern": k, "conversations": v, "refund_intent": per_pattern[k][REFUND_INTENT],
                                "handoff_ux": per_pattern[k][HANDOFF_UX],
                                "approved_custom": per_pattern[k][APPROVED_CUSTOM],
                                "unexpected": per_pattern[k][UNEXPECTED]}
                               for k, v in by_kind.most_common()],
                "refund_intent_patterns": list(BACK_TEMPLATES.values()),
                "approved_handoff_explanations": [{"id": k, "text": t, "conversations": handoff_by[k]}
                                                  for k, t in APPROVED_HANDOFF_EXPLANATIONS.items()],
                "approved_custom_changes": [{"conversation": k, "group": e["group"], "reason": e["reason"],
                                             "expected_tools": [c[0] for c in e["expected_calls"]],
                                             "forbidden_tools": e["forbidden_tools"], "conversations": custom_by[k]}
                                            for k, e in APPROVED_CUSTOM_CHANGES.items()]}
        command = "python eval/run_compat.py" + (" --data <dir>" if args.data else "")
        print(f"wrote {write_report(args.report, 'compat', command, body)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
