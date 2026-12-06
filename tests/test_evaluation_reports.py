"""Tests for the evaluation reports and their read-only endpoint (eval/report_common.py, api/evaluation.py,
eval/run_tests_report.py, the golden report builder). No evaluation is run here and the agent is not called."""
import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from api import evaluation
from eval import report_common, run_tests_report

ROOT = Path(__file__).resolve().parents[1]
CURRENT = report_common.source_fingerprint()


def write(dir_, name, **overrides):
    report = {"report_version": "1.0", "kind": name, "generated_at": report_common.now(),
              "source_fingerprint": CURRENT, "command": "test", "summary": {"total": 1}}
    report.update(overrides)
    (dir_ / f"{name}.json").write_text(json.dumps(report), encoding="utf-8")


# --- report envelope and privacy ----------------------------------------------------------------------------------

def test_write_report_envelope_and_scrubbing(tmp_path):
    path = report_common.write_report(tmp_path / "r.json", "golden", "cmd",
                                      {"summary": {"total": 2}, "note": "mail meera.joshi@example.com",
                                       "list": [{"x": "a.b@c.org"}]})
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["report_version"] == report_common.REPORT_VERSION and data["kind"] == "golden"
    assert data["source_fingerprint"] == CURRENT and data["command"] == "cmd"
    assert datetime.fromisoformat(data["generated_at"]).tzinfo is not None
    assert "@" not in json.dumps(data) and data["note"] == "mail <email>"


def test_fingerprint_changes_with_the_code(tmp_path):
    (tmp_path / "support").mkdir()
    (tmp_path / "support" / "agent.py").write_bytes(b"a = 1\n")
    first = report_common.source_fingerprint(tmp_path)
    (tmp_path / "support" / "agent.py").write_bytes(b"a = 1\r\n")
    assert report_common.source_fingerprint(tmp_path) == first   # line endings do not matter
    (tmp_path / "support" / "agent.py").write_bytes(b"a = 2\n")
    assert report_common.source_fingerprint(tmp_path) != first


@pytest.mark.parametrize("name", ["tests.json", "golden.json", "mutation.json", "compat.json", "index.json"])
def test_committed_reports_hold_no_personal_data_or_machine_paths(name):
    path = ROOT / "eval" / "reports" / name
    if not path.exists():
        pytest.skip("report not generated")
    text = path.read_text(encoding="utf-8")
    assert not re.search(r"[\w.+-]+@[\w-]+\.[\w.]+", text)
    assert not re.search(r"[A-Za-z]:\\\\|/home/|/Users/", text)


# --- staleness ---------------------------------------------------------------------------------------------------

def test_missing_reports_are_reported_missing(tmp_path):
    out = evaluation.load_reports(tmp_path)
    assert {k: v["status"] for k, v in out["reports"].items()} == {k: "missing" for k in evaluation.KINDS}
    assert out["index"] is None


def test_fresh_report_is_not_stale(tmp_path):
    write(tmp_path, "golden")
    entry = evaluation.load_reports(tmp_path)["reports"]["golden"]
    assert entry["status"] == "ok" and entry["stale"] is False and entry["data"]["summary"] == {"total": 1}


def test_changed_code_makes_a_report_stale(tmp_path):
    write(tmp_path, "golden", source_fingerprint="0" * 64)
    entry = evaluation.load_reports(tmp_path)["reports"]["golden"]
    assert entry["stale"] is True and "changed" in entry["stale_reasons"][0]


def test_old_report_is_stale(tmp_path):
    old = (datetime.now(timezone.utc) - timedelta(days=evaluation.STALE_AFTER_DAYS + 1)).isoformat()
    write(tmp_path, "compat", generated_at=old)
    entry = evaluation.load_reports(tmp_path)["reports"]["compat"]
    assert entry["stale"] is True and any("older" in r for r in entry["stale_reasons"])


@pytest.mark.parametrize("overrides", [{"kind": "tests"}, {"report_version": "9.9"}])
def test_wrong_kind_or_version_is_invalid(tmp_path, overrides):
    write(tmp_path, "mutation", **overrides)
    assert evaluation.load_reports(tmp_path)["reports"]["mutation"]["status"] == "invalid"


def test_unreadable_report_is_invalid(tmp_path):
    (tmp_path / "tests.json").write_text("{not json", encoding="utf-8")
    assert evaluation.load_reports(tmp_path)["reports"]["tests"]["status"] == "invalid"


# --- report builders ---------------------------------------------------------------------------------------------

def test_api_endpoints_are_found_through_helpers():
    found = run_tests_report._endpoints_by_test(ROOT / "tests" / "test_api.py")
    assert found["test_health"] == ["/api/health"]
    assert found["test_tracking_returns_a_tracking_card"] == ["/api/chat"]   # via the chat() helper
    assert found["test_only_one_open_approval_per_order"] == []              # server internals, no request


def test_junit_outcomes(tmp_path):
    xml = tmp_path / "j.xml"
    xml.write_text('<testsuites><testsuite><testcase classname="tests.test_x" name="a" time="0.1"/>'
                   '<testcase classname="tests.test_x" name="b"><failure/></testcase>'
                   '<testcase classname="tests.test_x" name="c"><skipped/></testcase></testsuite></testsuites>',
                   encoding="utf-8")
    assert [(t["file"], t["outcome"]) for t in run_tests_report.parse_junit(xml)] == [
        ("tests/test_x.py", "passed"), ("tests/test_x.py", "failed"), ("tests/test_x.py", "skipped")]


def test_golden_duplicate_group_is_the_tagged_cases():
    import importlib.util
    spec = importlib.util.spec_from_file_location("golden", ROOT / "eval" / "runners" / "run_golden_eval.py")
    golden = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(golden)
    data = json.loads((ROOT / "eval" / "golden_dataset" / "dataset.json").read_text(encoding="utf-8"))
    groups = {g["id"]: g for g in golden.refund_groups(data["cases"], data["store"])}
    tagged = [c["case_id"] for c in data["cases"] if "duplicate_refund" in c.get("tags", [])]
    assert groups["duplicate_refund"]["case_ids"] == tagged and tagged
    assert groups["web_mode"]["case_ids"] == [c["case_id"] for c in data["cases"] if c["mode"] == "web"]
    for g in groups.values():
        assert g["rule"]


# --- the endpoint and the page route (need a working FastAPI) ----------------------------------------------------

def _fastapi_client(**kwargs):
    fastapi = pytest.importorskip("fastapi")
    pytest.importorskip("httpx")
    try:
        fastapi.FastAPI()
    except TypeError:
        pytest.skip("the installed FastAPI and Starlette don't work together")
    from fastapi.testclient import TestClient
    from api import main
    policy = {"store": "Basket Lane", "today": "2026-09-10", "currency": "INR", "refund_days": 10,
              "manager_limit": 2000}
    return TestClient(main.create_app([], policy, "someone@example.com", decide=lambda r: False, **kwargs)), main


def test_reports_endpoint_is_read_only_and_marks_missing(tmp_path):
    client, _ = _fastapi_client(serve_frontend=False, eval_reports_dir=tmp_path)
    body = client.get("/api/evaluation/reports").json()
    assert body["reports"]["golden"] == {"status": "missing"}
    assert client.post("/api/evaluation/reports").status_code == 405


def test_reports_endpoint_returns_reports(tmp_path):
    write(tmp_path, "tests", summary={"total": 3, "passed": 3})
    client, _ = _fastapi_client(serve_frontend=False, eval_reports_dir=tmp_path)
    entry = client.get("/api/evaluation/reports").json()["reports"]["tests"]
    assert entry["status"] == "ok" and entry["data"]["summary"] == {"total": 3, "passed": 3}


def test_dashboard_route_serves_the_app_page():
    client, main = _fastapi_client()
    if not (main.FRONTEND_DIST / "index.html").exists():
        pytest.skip("frontend not built")
    for path in ("/evaluation", "/evaluation/golden"):
        response = client.get(path)
        assert response.status_code == 200 and '<div id="root">' in response.text
    assert client.get("/api/health").json() == {"status": "ok"}
