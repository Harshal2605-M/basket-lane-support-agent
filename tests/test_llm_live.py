"""Live smoke test of the real Groq and Gemini APIs. Skipped unless you opt in, so the normal suite never uses the
network. The opt-in must come from the shell; a .env file cannot switch it on (support/local_env.py ignores it).

    PowerShell:  $env:LLM_LIVE_SMOKE = "1"; python -m pytest -q -s tests/test_llm_live.py; Remove-Item Env:LLM_LIVE_SMOKE
    bash:        LLM_LIVE_SMOKE=1 python -m pytest -q -s tests/test_llm_live.py

Settings (keys, models, timeouts) come from the local .env file, read with support.local_env.read(); any of them set
in the shell wins. They are passed to llm_providers.classify() as an explicit env mapping: os.environ is not changed,
so no other test can see them. Only the provider, model, outcome, HTTP status and label are printed, never a key or
a raw error body.

Checks: Groq alone, Gemini alone, the Groq-then-Gemini chain as configured, the fallback (a Groq failure is
simulated in this test only, so Gemini really answers), and each provider's label for four Hinglish tracking
phrases. A test skipped for a missing key or model is not a pass.
"""
import os

import pytest

from support import llm_providers as lp, local_env, nlu

LIVE = os.environ.get("LLM_LIVE_SMOKE") == "1"
pytestmark = pytest.mark.skipif(not LIVE, reason="live smoke test: set LLM_LIVE_SMOKE=1 in the shell")

MESSAGES = nlu._messages(["Where is my order BL-12345? It hasn't arrived yet."])


def _settings(*names):
    """The provider settings from .env, overridden by the shell, after checking each provider has a key and model."""
    env = {**local_env.read(), **{k: v for k, v in os.environ.items() if local_env.allowed(k)}}
    for name in names:
        prefix = name.upper()
        if not env.get(f"{prefix}_API_KEY") or not env.get(f"{prefix}_MODEL"):
            pytest.skip(f"{prefix}_API_KEY and {prefix}_MODEL are not both set (in .env or the shell)")
    return env


def _report(title, env, result):
    attempts = ", ".join(f"{a.provider}={a.outcome}{f' (HTTP {a.http_status})' if a.http_status else ''}"
                         for a in result.attempts)
    models = ", ".join(f"{n}:{env.get(n.upper() + '_MODEL')}" for n in lp.requested(env))
    print(f"\n[{title}] models {models} | attempts {attempts} | answered by {result.provider} | label {result.label}")


@pytest.mark.parametrize("name", ["groq", "gemini"])
def test_provider_answers_with_a_valid_label(name):
    env = {**_settings(name), "LLM_PROVIDERS": name}
    result = lp.classify(MESSAGES, nlu.parse_intent, env=env)
    _report(f"{name} direct", env, result)
    assert result.provider == name and result.label == "track"


def test_chain_answers():
    env = {**_settings("groq", "gemini"), "LLM_PROVIDERS": "groq,gemini"}
    result = lp.classify(MESSAGES, nlu.parse_intent, env=env)
    _report("chain", env, result)
    assert result.label == "track"


HINGLISH_TRACKING = ["Mera order kahan hai?", "Mera parcel kahan hai?", "Order kab tak aayega?",
                     "Mujhe delivery track karni hai."]


@pytest.mark.parametrize("name", ["groq", "gemini"])
@pytest.mark.parametrize("text", HINGLISH_TRACKING)
def test_provider_labels_hinglish_tracking(name, text):
    """If the rules ever missed these (they don't: tests/test_hinglish_tracking.py), the model must say "track".
    A label is all the model returns, so it cannot supply an order id."""
    env = {**_settings(name), "LLM_PROVIDERS": name}
    result = lp.classify(nlu._messages([text]), nlu.parse_intent, env=env)
    _report(f"{name} {text!r}", env, result)
    assert result.provider == name and result.label == "track"


def test_gemini_answers_when_groq_fails(monkeypatch):
    """The fallback for real: Groq's request fails here (simulated in this test only, without calling Groq) and the
    chain must go on to a real Gemini call that returns a valid label. Production code is unchanged."""
    env = {**_settings("groq", "gemini"), "LLM_PROVIDERS": "groq,gemini"}
    real_request = lp._request

    def groq_down(provider, messages, timeout):
        if provider.name == "groq":
            raise lp._Failure(lp.NETWORK)
        return real_request(provider, messages, timeout)

    monkeypatch.setattr(lp, "_request", groq_down)
    result = lp.classify(MESSAGES, nlu.parse_intent, env=env)
    _report("fallback, Groq failure simulated", env, result)
    assert result.attempts[0] == lp.Attempt("groq", lp.NETWORK)
    assert result.provider == "gemini" and result.label == "track"
