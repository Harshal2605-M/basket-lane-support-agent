"""Test setup. For every test: the optional Groq/Gemini provider chain is off (provider_chain_off).
For tests/test_my_conversations.py only: run those conversations offline and repeatably.

A conversation may say what the model answers with an optional "nlu" field (a label such as "refund", or null for
"no model / no answer", the default). The real nlu.classify_intent is replaced by that answer and the network is
blocked, so no case waits on a model. Other test files are not touched: tests/test_nlu.py still exercises the real
classify_intent with its own mocked llm.chat.
"""
import pytest

from support import nlu


def _no_network(*args, **kwargs):
    raise AssertionError("tests/my_conversations.json must not use the network")


@pytest.fixture(autouse=True)
def provider_chain_off(monkeypatch):
    """Every test runs with the optional Groq/Gemini chain off, whatever the shell sets, so tests reach the model only
    through their own mocks. Tests of the chain turn it on with monkeypatch.setenv and mock the HTTP layer; the live
    smoke test (tests/test_llm_live.py) reads its settings itself and needs LLM_LIVE_SMOKE=1.
    BASKET_LANE_DOTENV is removed too, so create_app() never reads the local .env (real keys) during tests."""
    monkeypatch.delenv("LLM_PROVIDERS", raising=False)
    monkeypatch.delenv("BASKET_LANE_DOTENV", raising=False)


@pytest.fixture(autouse=True)
def offline_model_for_my_conversations(request, monkeypatch):
    if request.module.__name__.rsplit(".", 1)[-1] != "test_my_conversations":
        return
    callspec = getattr(request.node, "callspec", None)
    case = callspec.params.get("case", {}) if callspec else {}
    answer = case.get("nlu")
    monkeypatch.setattr(nlu, "classify_intent", lambda user_texts: answer)
    monkeypatch.setattr("urllib.request.urlopen", _no_network)
