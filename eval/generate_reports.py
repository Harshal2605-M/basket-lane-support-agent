"""Regenerate every evaluation report the dashboard reads, into eval/reports/.

Run from the repository root, with the Python that has the web requirements (for the API tests):

    python eval/generate_reports.py

Runs, in order, each in its own process:
    tests     python eval/run_tests_report.py                                  -> eval/reports/tests.json
    golden    python eval/runners/run_golden_eval.py --report ...              -> eval/reports/golden.json
    mutation  python eval/run_mutation.py --report ...                         -> eval/reports/mutation.json
    compat    python eval/run_compat.py --report ...  (synthetic store)        -> eval/reports/compat.json
and writes eval/reports/index.json: when each ran, its exit code and how long it took.
A report that a run fails to rewrite is removed, so old figures are never left behind as if current.
Exit code: 0 if every run exited 0, otherwise 1.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from eval.report_common import REPORT_VERSION, REPORTS_DIR, now, source_fingerprint  # noqa: E402

RUNS = [
    ("tests", ["eval/run_tests_report.py", "--report", "eval/reports/tests.json"]),
    ("golden", ["eval/runners/run_golden_eval.py", "--report", "eval/reports/golden.json"]),
    ("mutation", ["eval/run_mutation.py", "--report", "eval/reports/mutation.json"]),
    ("compat", ["eval/run_compat.py", "--show", "0", "--report", "eval/reports/compat.json"]),
]


def main() -> int:
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    entries = []
    for kind, args in RUNS:
        target = ROOT / args[args.index("--report") + 1]
        before = target.stat().st_mtime_ns if target.exists() else None
        print(f"== {kind}: python {' '.join(args)}", flush=True)
        started = time.time()
        proc = subprocess.run([sys.executable, *args], cwd=ROOT, env={**os.environ, "PYTHONIOENCODING": "utf-8"},
                              capture_output=True, text=True, encoding="utf-8", errors="replace")
        if target.exists() and target.stat().st_mtime_ns == before:
            target.unlink()   # the run did not replace it: never leave the old figures behind as if current
        lines = [line for line in proc.stdout.splitlines() if line.strip()]
        print("   " + (lines[-1] if lines else "(no output)"))
        entries.append({"kind": kind, "file": target.name, "command": "python " + " ".join(args),
                        "exit_code": proc.returncode, "written": target.exists(),
                        "seconds": round(time.time() - started, 1)})
        print(f"   exit {proc.returncode}, {'report written' if target.exists() else 'NO REPORT'}")
    index = {"report_version": REPORT_VERSION, "kind": "index", "generated_at": now(),
             "source_fingerprint": source_fingerprint(), "python": sys.version.split()[0], "runs": entries}
    (REPORTS_DIR / "index.json").write_text(json.dumps(index, indent=1) + "\n", encoding="utf-8")
    print(f"wrote {REPORTS_DIR / 'index.json'}")
    return 0 if all(e["exit_code"] == 0 and e["written"] for e in entries) else 1


if __name__ == "__main__":
    raise SystemExit(main())
