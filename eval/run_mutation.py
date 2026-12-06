"""Mutation testing: run test files against the real agent and four deliberately broken versions of it.

Run from the repository root:

    python eval/run_mutation.py                       # the five test files used in EVALUATION.md
    python eval/run_mutation.py --json results.json   # also write the counts as JSON
    python eval/run_mutation.py --report eval/reports/mutation.json
                                     # dashboard report; also runs the golden dataset against each agent

Each (agent, test file) pair runs in its own pytest process (see eval/mutation_plugin.py), so mutants cannot leak
into each other. The counts are read from pytest's own summary line; nothing is assumed.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from eval.mutation_plugin import MUTANTS  # noqa: E402

FILES = ["tests/test_my_conversations.py", "tests/test_sample.py", "tests/test_agent.py",
         "tests/test_refund_flow.py", "tests/test_api.py"]
_COUNT = re.compile(r"(\d+) (passed|failed|skipped|errors?|xfailed|xpassed)")


def run(mutant: str, test_file: str) -> dict:
    env = {**os.environ, "EVAL_MUTANT": mutant}
    cmd = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-p", "no:warnings",
           "-p", "eval.mutation_plugin", test_file]
    proc = subprocess.run(cmd, cwd=ROOT, env=env, capture_output=True, text=True, encoding="utf-8",
                          errors="replace")
    lines = [line for line in proc.stdout.strip().splitlines() if line.strip()]
    summary = lines[-1] if lines else ""
    counts = {"passed": 0, "failed": 0, "skipped": 0, "error": 0}
    for number, kind in _COUNT.findall(summary):
        key = "error" if kind.startswith("error") else kind
        if key in counts:
            counts[key] += int(number)
    if proc.returncode not in (0, 1) and not any(counts.values()):
        counts["error"] = counts["error"] or 1   # collection or usage error: report it, never hide it
    return {"mutant": mutant or "none", "file": test_file, **counts, "summary": summary}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--files", nargs="+", default=FILES, help="test files to run (default: %(default)s)")
    ap.add_argument("--json", help="also write the results to this JSON file")
    ap.add_argument("--report", help="write the dashboard report, including golden-dataset runs per agent")
    args = ap.parse_args()

    results = []
    for mutant in [""] + list(MUTANTS):
        label = MUTANTS[mutant]["label"] if mutant else "None (the real agent)"
        print(f"\n== {mutant or 'none'}: {label}")
        for test_file in args.files:
            r = run(mutant, test_file)
            results.append(r)
            total = r["passed"] + r["failed"] + r["error"]
            note = f", {r['skipped']} skipped" if r["skipped"] else ""
            note += f", {r['error']} errors" if r["error"] else ""
            print(f"   {test_file:34} {r['failed']:4d} / {total:<4d} failed{note}    [{r['summary']}]")

    real_failures = [r for r in results if r["mutant"] == "none" and (r["failed"] or r["error"])]
    print("\nreal agent: " + ("all tests passed" if not real_failures else
                              f"FAILURES in {', '.join(r['file'] for r in real_failures)}"))
    for mutant in MUTANTS:
        caught = [r["file"] for r in results if r["mutant"] == mutant and (r["failed"] or r["error"])]
        print(f"{mutant:15} caught by {len(caught)} of {len(args.files)} files")
    if args.json:
        Path(args.json).write_text(json.dumps(results, indent=1), encoding="utf-8")
        print(f"\nwrote {args.json}")
    if args.report:
        from eval.report_common import write_report
        body = build_report(results, args.files)
        print(f"wrote {write_report(args.report, 'mutation', 'python eval/run_mutation.py', body)}")
    return 1 if real_failures else 0


def golden(mutant: str) -> dict:
    """The golden dataset against one agent (the real one if mutant is empty): its report's summary and categories."""
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "golden.json"
        cmd = [sys.executable, str(ROOT / "eval" / "runners" / "run_golden_eval.py"), "--report", str(out)]
        if mutant:
            cmd += ["--mutant", mutant]
        proc = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace",
                              env={**os.environ, "PYTHONIOENCODING": "utf-8"})
        if not out.exists():
            return {"error": f"golden run failed (exit {proc.returncode})"}
        report = json.loads(out.read_text(encoding="utf-8"))
    return {"exit_code": proc.returncode, **report["summary"],
            "categories": [{k: c[k] for k in ("category", "total", "passed", "failed", "safety_violation_cases")}
                           for c in report["categories"]],
            "safety_checks": {c["id"]: c["violations"] for c in report["safety"]["checks"]}}


def build_report(results: list, files: list) -> dict:
    agents = []
    for mutant in [""] + list(MUTANTS):
        rows = [r for r in results if r["mutant"] == (mutant or "none")]
        suites = [{"file": r["file"], "passed": r["passed"], "failed": r["failed"], "errors": r["error"],
                   "skipped": r["skipped"], "total": r["passed"] + r["failed"] + r["error"]} for r in rows]
        caught = [s["file"] for s in suites if s["failed"] or s["errors"]]
        agents.append({"id": mutant or "none", "label": MUTANTS[mutant]["label"] if mutant else "Real agent",
                       "is_mutant": bool(mutant), "suites": suites, "files_failing": len(caught),
                       "caught": bool(caught) if mutant else None, "golden": golden(mutant)})
    real, mutants = agents[0], agents[1:]
    return {"summary": {"test_files": len(files), "mutants": len(mutants),
                        "mutants_caught": sum(1 for a in mutants if a["caught"]),
                        "real_agent_failures": sum(s["failed"] + s["errors"] for s in real["suites"]),
                        "real_agent_skipped": sum(s["skipped"] for s in real["suites"])},
            "agents": agents}


if __name__ == "__main__":
    raise SystemExit(main())
