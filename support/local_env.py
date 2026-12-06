"""Read the optional model-provider settings from the local .env file, for local development only. Standard library.

Nothing calls this by default. It is used in two opt-in places:
  - the web server, only when BASKET_LANE_DOTENV=1 is set in the shell that starts it (api/main.py create_app);
  - the live smoke test, only when LLM_LIVE_SMOKE=1 (tests/test_llm_live.py), which uses read() and leaves
    os.environ unchanged.
Automated tests and the evaluation runners never call it, so they never see real keys (tests/conftest.py also
removes BASKET_LANE_DOTENV and LLM_PROVIDERS for every test).

Only the provider settings are taken (ALLOWED_NAMES, GROQ_* and GEMINI_*). Any other line, LLM_LIVE_SMOKE included, is
ignored, so a .env file can never switch the live test on or change other behaviour. Values are never printed,
logged or returned in an error: the functions report variable names only.
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import MutableMapping

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_PATH = ROOT / ".env"
ALLOWED_NAMES = frozenset({"LLM_PROVIDERS", "LLM_TOTAL_TIMEOUT"})
ALLOWED_PREFIXES = ("GROQ_", "GEMINI_")


def allowed(name: str) -> bool:
    return name in ALLOWED_NAMES or (name.startswith(ALLOWED_PREFIXES) and name.replace("_", "").isalnum())


def read(path: Path | str = DEFAULT_PATH) -> dict[str, str]:
    """The allowed settings in the file, as a new dict. A missing file gives {}. os.environ is not touched.

    Format: NAME=value per line; blank lines and lines starting with # are skipped; an optional "export " prefix and
    one pair of matching quotes around the value are removed. Nothing else is interpreted (no ${VAR} expansion)."""
    path = Path(path)
    if not path.is_file():
        return {}
    settings: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        name, value = line.split("=", 1)
        name = name.strip()
        if name.startswith("export "):
            name = name[len("export "):].strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
            value = value[1:-1]
        if allowed(name):
            settings[name] = value
    return settings


def load(path: Path | str = DEFAULT_PATH, environ: MutableMapping[str, str] | None = None) -> list[str]:
    """Copy the allowed settings into the environment, without replacing any variable that is already set (the
    shell wins). Returns the names set, never the values."""
    environ = os.environ if environ is None else environ
    added = []
    for name, value in read(path).items():
        if name not in environ:
            environ[name] = value
            added.append(name)
    return sorted(added)
