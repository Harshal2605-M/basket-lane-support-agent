"""support/local_env.py: the opt-in .env reader for local development. Offline; uses temporary files only, never the
real .env."""
import re
from pathlib import Path

import pytest

from api import main
from support import local_env

ROOT = Path(__file__).resolve().parent.parent
SECRET = "sk-test-not-a-real-key-123"


def _env_file(tmp_path, text):
    path = tmp_path / ".env"
    path.write_text(text, encoding="utf-8")
    return path


def test_reads_the_provider_settings(tmp_path):
    path = _env_file(tmp_path, "# comment\n\nLLM_PROVIDERS=groq,gemini\nGROQ_API_KEY = " + SECRET + "\n"
                               "export GROQ_MODEL=openai/gpt-oss-20b\nGEMINI_API_KEY=\"quoted\"\n"
                               "GEMINI_MODEL='gemini-2.5-flash-lite'\nGEMINI_TIMEOUT=5\nLLM_TOTAL_TIMEOUT=12\n")
    assert local_env.read(path) == {
        "LLM_PROVIDERS": "groq,gemini", "GROQ_API_KEY": SECRET, "GROQ_MODEL": "openai/gpt-oss-20b",
        "GEMINI_API_KEY": "quoted", "GEMINI_MODEL": "gemini-2.5-flash-lite", "GEMINI_TIMEOUT": "5",
        "LLM_TOTAL_TIMEOUT": "12"}


@pytest.mark.parametrize("line", ["LLM_LIVE_SMOKE=1", "BASKET_LANE_CUSTOMER=someone@example.com",
                                  "BASKET_LANE_APPROVAL=console", "BASKET_LANE_DOTENV=1", "PATH=/evil",
                                  "OPENAI_API_KEY=x", "GROQ_A-B=x", "not a setting", "=value"])
def test_ignores_everything_else(tmp_path, line):
    """A .env file can't switch on the live test, sign in a customer, change approvals or touch other variables."""
    assert local_env.read(_env_file(tmp_path, line + "\n")) == {}


def test_missing_file_gives_nothing(tmp_path):
    assert local_env.read(tmp_path / "absent.env") == {}
    assert local_env.load(tmp_path / "absent.env", environ={}) == []


def test_load_keeps_what_the_shell_set_and_returns_names_only(tmp_path):
    path = _env_file(tmp_path, f"GROQ_API_KEY={SECRET}\nGROQ_MODEL=from-file\nLLM_PROVIDERS=groq\n")
    environ = {"GROQ_MODEL": "from-shell"}
    added = local_env.load(path, environ=environ)
    assert added == ["GROQ_API_KEY", "LLM_PROVIDERS"]
    assert environ == {"GROQ_MODEL": "from-shell", "GROQ_API_KEY": SECRET, "LLM_PROVIDERS": "groq"}
    assert SECRET not in repr(added)


def test_read_does_not_change_os_environ(tmp_path, monkeypatch):
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    local_env.read(_env_file(tmp_path, f"GROQ_API_KEY={SECRET}\n"))
    import os
    assert "GROQ_API_KEY" not in os.environ


def _app(monkeypatch, calls):
    try:
        main.FastAPI()
    except TypeError:   # as in tests/test_api.py: an old FastAPI next to Starlette 1.x cannot build any app
        pytest.skip("the installed FastAPI and Starlette don't work together: use the venv with requirements-web.txt")
    monkeypatch.setattr(local_env, "load", lambda *a, **k: calls.append("load") or [])
    return main.create_app(orders=[], policy={}, customer="c@example.com", decide=lambda r: False,
                           serve_frontend=False)


def test_the_server_reads_env_only_when_asked(monkeypatch):
    calls = []
    _app(monkeypatch, calls)                               # conftest removed BASKET_LANE_DOTENV
    assert calls == []
    monkeypatch.setenv("BASKET_LANE_DOTENV", "1")
    _app(monkeypatch, calls)
    assert calls == ["load"]
    for value in ("0", "true", "yes", ""):
        monkeypatch.setenv("BASKET_LANE_DOTENV", value)
        _app(monkeypatch, calls)
    assert calls == ["load"]


def test_only_the_server_and_the_live_test_use_it():
    """The agent, the evaluation runners and every other test never read .env."""
    users = sorted(str(p.relative_to(ROOT)).replace("\\", "/")
                   for folder in ("support", "api", "eval", "tests", "data")
                   for p in (ROOT / folder).rglob("*.py")
                   if re.search(r"\blocal_env\b", p.read_text(encoding="utf-8", errors="replace"))
                   and p.name != "local_env.py")
    assert users == ["api/main.py", "tests/test_llm_live.py", "tests/test_local_env.py"]
