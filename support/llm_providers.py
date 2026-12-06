"""Optional model providers for support/nlu.py: Groq first, Google Gemini as the fallback. Standard library only.

Off unless LLM_PROVIDERS is set (for example LLM_PROVIDERS=groq,gemini). When it is not set, nlu.py uses llm.py
exactly as before: the graders run the agent with their own model through llm.py.

Configuration, read from the environment on every call (keys are never stored, printed, logged or returned):
    LLM_PROVIDERS        groq,gemini       the order to try them in; only these two names are allowed
    GROQ_API_KEY         your Groq key
    GROQ_MODEL           a Groq chat model name
    GEMINI_API_KEY       your Gemini API key
    GEMINI_MODEL         a Gemini model name
    GROQ_TIMEOUT, GEMINI_TIMEOUT   seconds per request (default 8, kept between 1 and 20)
    LLM_TOTAL_TIMEOUT    seconds for all providers together (default 15, kept between 1 and 30)
A provider without a key or model is skipped. Each request is built from its own provider's settings (base URL,
key, model, timeout) and nothing global is changed, so concurrent requests can't mix providers or keys.

Both providers are called through their OpenAI-compatible chat endpoints. The caller passes the messages (nlu.py
sends its system prompt and the customer's own messages, nothing else) and a parser that turns the reply text into
a valid label or None. The next provider is tried only when one fails: an HTTP or network error, a timeout, a
reply that isn't the expected JSON, or text the parser rejects. A valid answer, including "unclear", is final.
If every provider fails, the result is None, and the agent's usual path for an unclear message follows.
"""
from __future__ import annotations

import json
import logging
import os
import socket
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from typing import Callable, Mapping

log = logging.getLogger(__name__)

ALLOWED = ("groq", "gemini")
BASE_URLS = {"groq": "https://api.groq.com/openai/v1",
             "gemini": "https://generativelanguage.googleapis.com/v1beta/openai"}
DEFAULT_TIMEOUT, MIN_TIMEOUT, MAX_TIMEOUT = 8.0, 1.0, 20.0
DEFAULT_TOTAL, MAX_TOTAL = 15.0, 30.0
MIN_ATTEMPT = 1.0          # don't start a request with less time than this left in the budget
MAX_BODY = 1_000_000       # bytes read from a reply
# Groq's front end refuses urllib's default "Python-urllib/3.x" (HTTP 403, error code 1010), found in a live check.
USER_AGENT = "basket-lane-support/1.0"

# What went wrong, as a fixed word: exception text is never kept, so nothing from a request (or a key) can leak.
OK, NOT_CONFIGURED, HTTP_ERROR, TIMEOUT, NETWORK, BAD_RESPONSE, INVALID_OUTPUT, NO_TIME = (
    "ok", "not_configured", "http_error", "timeout", "network_error", "bad_response", "invalid_output", "no_time_left")


@dataclass(frozen=True)
class Provider:
    name: str
    base_url: str
    model: str
    timeout: float
    api_key: str = field(repr=False)   # never in repr, logs or results


@dataclass(frozen=True)
class Attempt:
    provider: str
    outcome: str                # one of the words above
    http_status: int | None = None


@dataclass(frozen=True)
class Result:
    label: str | None           # the parsed label, or None when no provider gave a valid one
    provider: str | None        # which provider answered
    attempts: tuple[Attempt, ...] = ()


class _Failure(Exception):
    def __init__(self, outcome: str, http_status: int | None = None):
        super().__init__(outcome)
        self.outcome, self.http_status = outcome, http_status


def _seconds(value, default: float, low: float, high: float) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    return min(max(number, low), high) if number == number else default   # NaN -> default


def requested(env: Mapping[str, str] | None = None) -> list[str]:
    """The provider names in LLM_PROVIDERS, in order, keeping only the allowed ones."""
    env = os.environ if env is None else env
    names = [n.strip().lower() for n in str(env.get("LLM_PROVIDERS") or "").split(",")]
    return [n for i, n in enumerate(names) if n in ALLOWED and n not in names[:i]]


def enabled(env: Mapping[str, str] | None = None) -> bool:
    """True only when LLM_PROVIDERS names groq and/or gemini. Otherwise nlu.py keeps using llm.chat."""
    return bool(requested(env))


def configured(env: Mapping[str, str] | None = None) -> tuple[list[Provider], list[Attempt]]:
    """The providers to try, each with its own settings, and an Attempt for each one skipped for lack of a key or
    model."""
    env = os.environ if env is None else env
    providers, skipped = [], []
    for name in requested(env):
        prefix = name.upper()
        key, model = str(env.get(f"{prefix}_API_KEY") or "").strip(), str(env.get(f"{prefix}_MODEL") or "").strip()
        if not key or not model:
            skipped.append(Attempt(name, NOT_CONFIGURED))
            continue
        providers.append(Provider(name, BASE_URLS[name], model,
                                  _seconds(env.get(f"{prefix}_TIMEOUT"), DEFAULT_TIMEOUT, MIN_TIMEOUT, MAX_TIMEOUT),
                                  key))
    return providers, skipped


def _request(provider: Provider, messages: list[dict], timeout: float) -> str:
    """One chat request to one provider. Returns the reply text; raises _Failure (with no request details)."""
    body = {"model": provider.model, "messages": messages, "temperature": 0}
    req = urllib.request.Request(f"{provider.base_url}/chat/completions", json.dumps(body).encode("utf-8"),
                                 {"Content-Type": "application/json", "Authorization": f"Bearer {provider.api_key}",
                                  "User-Agent": USER_AGENT},
                                 method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as response:
            raw = response.read(MAX_BODY + 1)
    except urllib.error.HTTPError as e:
        status = e.code
        e.close()
        raise _Failure(HTTP_ERROR, status) from None
    except (TimeoutError, socket.timeout):
        raise _Failure(TIMEOUT) from None
    except urllib.error.URLError as e:
        raise _Failure(TIMEOUT if isinstance(e.reason, (TimeoutError, socket.timeout)) else NETWORK) from None
    except Exception:   # anything else the transport raises
        raise _Failure(NETWORK) from None
    if len(raw) > MAX_BODY:
        raise _Failure(BAD_RESPONSE)
    try:
        content = json.loads(raw.decode("utf-8"))["choices"][0]["message"]["content"]
    except Exception:
        raise _Failure(BAD_RESPONSE) from None
    if not isinstance(content, str):
        raise _Failure(BAD_RESPONSE)
    return content


def classify(messages: list[dict], parse: Callable[[str], str | None], env: Mapping[str, str] | None = None,
             clock: Callable[[], float] = time.monotonic) -> Result:
    """Try each configured provider in order until one gives text that `parse` accepts.

    Each request gets its provider's timeout, cut to what is left of LLM_TOTAL_TIMEOUT. Never raises for a provider
    problem; the Result says which provider answered and what happened to the others (fixed words only)."""
    env = os.environ if env is None else env
    providers, attempts = configured(env)
    deadline = clock() + _seconds(env.get("LLM_TOTAL_TIMEOUT"), DEFAULT_TOTAL, MIN_TIMEOUT, MAX_TOTAL)
    for provider in providers:
        left = deadline - clock()
        if left < MIN_ATTEMPT:
            attempts.append(Attempt(provider.name, NO_TIME))
            continue
        try:
            text = _request(provider, messages, min(provider.timeout, left))
        except _Failure as failure:
            attempts.append(Attempt(provider.name, failure.outcome, failure.http_status))
            log.warning("model provider %s failed (%s%s)", provider.name, failure.outcome,
                        f" {failure.http_status}" if failure.http_status else "")
            continue
        label = parse(text)
        if label is None:
            attempts.append(Attempt(provider.name, INVALID_OUTPUT))
            log.warning("model provider %s gave no valid label", provider.name)
            continue
        attempts.append(Attempt(provider.name, OK))
        return Result(label, provider.name, tuple(attempts))
    return Result(None, None, tuple(attempts))
