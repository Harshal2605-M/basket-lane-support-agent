"""Run the whole pytest suite and write its results as a dashboard report (eval/reports/tests.json by default).

Run from the repository root, with the Python that has the web requirements (otherwise tests/test_api.py skips):

    python eval/run_tests_report.py
    python eval/run_tests_report.py --report somewhere.json

pytest itself writes JUnit XML; this script turns it into per-file and per-test counts. For tests/test_api.py it also
records which endpoints each test calls, found in the test's source (and the helpers it calls), and groups the tests
by keywords in their names (the rules are in API_GROUPS and in the report). Exit code: pytest's.
"""
from __future__ import annotations

import argparse
import ast
import os
import re
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from eval.report_common import REPORTS_DIR, write_report  # noqa: E402

API_FILE = "tests/test_api.py"
# First match wins. Matched against the test function's name.
API_GROUPS = [
    ("health", "Health endpoint", r"health"),
    ("validation", "Input validation", r"invalid|422|extra_fields|must_be_configured"),
    ("errors", "Error handling", r"500|crash|error"),
    ("concurrency", "Concurrency and open approvals", r"two_requests|open_approval|only_one_open|at_once"),
    ("security", "Ownership, injection and privacy", r"someone_elses|injection|forged|reveals|leak"),
    ("refunds", "Refunds, approval and references", r"refund|approv|reviewer|reference|total|answer|follow_up"),
    ("tracking", "Tracking", r"tracking"),
]


def _endpoints_by_test(path: Path) -> dict[str, list[str]]:
    """test function -> endpoints ("/api/...") named in it or in the module helpers it calls."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    funcs = {n.name: n for n in tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}

    def literals(node):
        return {n.value for n in ast.walk(node) if isinstance(n, ast.Constant) and isinstance(n.value, str)
                and re.fullmatch(r"/api/[\w/]+", n.value)}

    def calls(node):
        return {n.func.id for n in ast.walk(node) if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)}

    def reach(name, seen):
        if name in seen or name not in funcs:
            return set()
        seen.add(name)
        found = literals(funcs[name])
        for callee in calls(funcs[name]):
            found |= reach(callee, seen)
        return found

    return {name: sorted(reach(name, set())) for name in funcs if name.startswith("test_")}


def _group(test_name: str) -> str:
    for gid, _, pattern in API_GROUPS:
        if re.search(pattern, test_name):
            return gid
    return "other"


def parse_junit(path: Path) -> list[dict]:
    tests = []
    for case in ET.parse(path).getroot().iter("testcase"):
        classname = case.get("classname", "")
        file = classname.replace(".", "/") + ".py" if classname else case.get("file", "")
        outcome = "passed"
        for child in case:
            if child.tag == "skipped":
                outcome = "skipped"
            elif child.tag == "failure":
                outcome = "failed"
            elif child.tag == "error":
                outcome = "error"
        tests.append({"file": file, "name": case.get("name", ""), "outcome": outcome,
                      "seconds": round(float(case.get("time") or 0), 4)})
    return tests


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--report", default=str(REPORTS_DIR / "tests.json"))
    args = ap.parse_args()

    with tempfile.TemporaryDirectory() as tmp:
        junit = Path(tmp) / "junit.xml"
        started = time.time()
        proc = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", f"--junitxml={junit}"],
                              cwd=ROOT, env={**os.environ, "PYTHONIOENCODING": "utf-8"})
        seconds = round(time.time() - started, 1)
        if not junit.exists():
            print("pytest wrote no results")
            return proc.returncode or 1
        tests = parse_junit(junit)

    def counts(items):
        out = {"passed": 0, "failed": 0, "skipped": 0, "error": 0}
        for t in items:
            out[t["outcome"]] += 1
        out["total"] = len(items)
        return out

    by_file = defaultdict(list)
    for t in tests:
        by_file[t["file"]].append(t)
    files = [{"file": f, **counts(ts)} for f, ts in sorted(by_file.items())]

    endpoints = _endpoints_by_test(ROOT / API_FILE)
    api_tests = []
    for t in by_file.get(API_FILE, []):
        base = t["name"].split("[")[0]
        api_tests.append({**t, "function": base, "endpoints": endpoints.get(base, []), "group": _group(base)})
    groups = []
    for gid, label, pattern in API_GROUPS + [("other", "Other", "")]:
        members = [t for t in api_tests if t["group"] == gid]
        if members:
            groups.append({"id": gid, "label": label, "name_rule": pattern, **counts(members)})
    coverage = []
    for endpoint in sorted({e for t in api_tests for e in t["endpoints"]}):
        members = [t for t in api_tests if endpoint in t["endpoints"]]
        coverage.append({"endpoint": endpoint, **counts(members)})
    internal = [t for t in api_tests if not t["endpoints"]]
    if internal:   # tests of the server's own objects (ledger, approval gate, app setup) without an HTTP request
        coverage.append({"endpoint": None, "label": "server internals (no HTTP request)", **counts(internal)})

    body = {"summary": {**counts(tests), "seconds": seconds, "exit_code": proc.returncode,
                        "python": sys.version.split()[0]},
            "files": files,
            "api": {"file": API_FILE, "summary": counts(api_tests), "endpoints": coverage, "groups": groups,
                    "group_rule": "first matching keyword in the test function's name",
                    "tests": api_tests}}
    print(f"wrote {write_report(args.report, 'tests', 'python eval/run_tests_report.py', body)}")
    return proc.returncode


if __name__ == "__main__":
    raise SystemExit(main())
