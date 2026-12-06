"""Read-only access to the evaluation reports for the dashboard at /evaluation.

The reports are JSON files written by the evaluation scripts (python eval/generate_reports.py) into eval/reports/.
Nothing here runs an evaluation or computes a metric: it reads the files, checks their envelope, and says whether each
is missing, unreadable or stale. A report is stale when the code and data it was produced from have changed since
(its source_fingerprint no longer matches) or when it is older than STALE_AFTER_DAYS.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REPORTS_DIR = ROOT / "eval" / "reports"
KINDS = ("tests", "golden", "mutation", "compat")
SUPPORTED_VERSION = "1.0"
STALE_AFTER_DAYS = 7


def _fingerprint() -> str | None:
    try:
        from eval.report_common import source_fingerprint
        return source_fingerprint(ROOT)
    except Exception:   # the eval package is optional at run time: without it, staleness is judged by age only
        return None


def _age_hours(stamp) -> float | None:
    try:
        then = datetime.fromisoformat(str(stamp))
    except ValueError:
        return None
    if then.tzinfo is None:
        then = then.replace(tzinfo=timezone.utc)
    return round((datetime.now(timezone.utc) - then).total_seconds() / 3600, 1)


def _read(path: Path) -> dict | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def load_reports(reports_dir: Path = REPORTS_DIR) -> dict:
    current = _fingerprint()
    reports = {}
    for kind in KINDS:
        path = reports_dir / f"{kind}.json"
        if not path.exists():
            reports[kind] = {"status": "missing"}
            continue
        data = _read(path)
        if data is None or data.get("kind") != kind or data.get("report_version") != SUPPORTED_VERSION:
            reports[kind] = {"status": "invalid"}
            continue
        age = _age_hours(data.get("generated_at"))
        reasons = []
        if current and data.get("source_fingerprint") != current:
            reasons.append("the code or data it was produced from has changed since it was generated")
        if age is None or age > STALE_AFTER_DAYS * 24:
            reasons.append(f"it is older than {STALE_AFTER_DAYS} days")
        reports[kind] = {"status": "ok", "stale": bool(reasons), "stale_reasons": reasons, "age_hours": age,
                         "data": data}
    index = _read(reports_dir / "index.json")
    return {"supported_version": SUPPORTED_VERSION, "checked_at": datetime.now(timezone.utc).replace(
        microsecond=0).isoformat(), "fingerprint_available": current is not None, "index": index,
        "reports": reports}
