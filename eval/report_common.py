"""Shared helpers for the JSON evaluation reports in eval/reports/ (read by the evaluation dashboard).

Every report has the same envelope:

    {"report_version": "1.0", "kind": "golden" | "mutation" | "compat" | "tests",
     "generated_at": "<UTC ISO-8601>", "source_fingerprint": "<sha256>", "command": "<how it was produced>",
     "summary": {...}, ...kind-specific sections}

source_fingerprint hashes the code and data the evaluations depend on (agent, API, tests, evaluation scripts and the
golden dataset), with line endings normalised. When it no longer matches the files on disk, the report is stale.
Reports never contain e-mail addresses: scrub() replaces any that slip into text.
"""
from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path

REPORT_VERSION = "1.0"
ROOT = Path(__file__).resolve().parents[1]
REPORTS_DIR = ROOT / "eval" / "reports"
# What the evaluation results depend on. Generated files (reports, caches, frontend) are not part of it.
FINGERPRINT_GLOBS = ["support/*.py", "api/*.py", "tests/*.py", "tests/*.json", "eval/*.py", "eval/runners/*.py",
                     "eval/baseline/*.py", "eval/golden_dataset/*.json", "conftest.py"]
_EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")


def source_fingerprint(root: Path = ROOT) -> str:
    digest = hashlib.sha256()
    files = sorted({p for pattern in FINGERPRINT_GLOBS for p in root.glob(pattern) if p.is_file()})
    for path in files:
        digest.update(path.relative_to(root).as_posix().encode())
        digest.update(b"\0")
        digest.update(path.read_bytes().replace(b"\r\n", b"\n"))
        digest.update(b"\0")
    return digest.hexdigest()


def now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def scrub(value):
    """A copy of value with every e-mail address replaced by "<email>"."""
    if isinstance(value, str):
        return _EMAIL.sub("<email>", value)
    if isinstance(value, list):
        return [scrub(v) for v in value]
    if isinstance(value, dict):
        return {k: scrub(v) for k, v in value.items()}
    return value


def write_report(path: str | Path, kind: str, command: str, body: dict) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    report = {"report_version": REPORT_VERSION, "kind": kind, "generated_at": now(),
              "source_fingerprint": source_fingerprint(), "command": command, **scrub(body)}
    path.write_text(json.dumps(report, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    return path
