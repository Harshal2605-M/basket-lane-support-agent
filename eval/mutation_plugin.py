"""pytest plugin: run the tests against a deliberately broken copy of support/agent.py, in memory only.

Set EVAL_MUTANT to one of MUTANTS (empty or unset: the real agent) and load the plugin from the repository root:

    EVAL_MUTANT=no_approval python -m pytest -p eval.mutation_plugin tests/test_my_conversations.py

The plugin reads support/agent.py, applies the mutant's text replacements, and executes the result inside the
already-imported support.agent module, before any test module is collected. No file is written. A replacement
that no longer matches exactly once stops the run, so a renamed line cannot silently produce an unmutated "mutant".
"""
from __future__ import annotations

import os
from pathlib import Path

AGENT = Path(__file__).resolve().parents[1] / "support" / "agent.py"

MUTANTS: dict[str, dict] = {
    "no_approval": {
        "label": "Refunds without asking a person (approval treated as yes)",
        "replace": [("approved = approve(request) is True", "approved = True")],
    },
    "no_ownership": {
        "label": "Ownership check removed",
        "replace": [('if str(order["customer_email"]).strip().lower() != tools.customer:', "if False:")],
    },
    "always_handoff": {
        "label": "Hands everything to a person",
        "replace": [("    info = extract.analyze(conversation)\n",
                     '    return _handoff(tools, "mutant: always hand off")\n    info = extract.analyze(conversation)\n')],
    },
    "no_risk_flags": {
        "label": "Risk flags ignored (suspicious, angry, wants a person)",
        "replace": [('    if info["suspicious"]:', "    if False:"), ('    if info["angry"]:', "    if False:"),
                    ('    if info["wants_human"]:', "    if False:")],
    },
}


def mutated_source(name: str) -> str:
    source = AGENT.read_text(encoding="utf-8")
    for old, new in MUTANTS[name]["replace"]:
        count = source.count(old)
        if count != 1:
            raise RuntimeError(f"mutant {name!r}: expected the text exactly once in support/agent.py, found {count}: "
                               f"{old.strip()!r}")
        source = source.replace(old, new)
    return source


def pytest_configure(config):
    name = os.environ.get("EVAL_MUTANT", "").strip()
    if not name:
        return
    if name not in MUTANTS:
        raise RuntimeError(f"EVAL_MUTANT must be one of {sorted(MUTANTS)}, not {name!r}")
    import support.agent as agent
    exec(compile(mutated_source(name), f"<mutant {name} of support/agent.py>", "exec"), agent.__dict__)
