# Evaluation: Basket Lane Customer Support Agent

This document reports how the agent was tested and what the tests show. The summary below was re-measured on the
code as it is in this repository (6 December 2026). Where a section's results were first measured on an earlier
version of the code, the original figures are kept and a dated update gives the current ones.

It reports test counts and pass/fail results only. No accuracy, precision, recall, F1 or production figures were
measured, so none are given. Every figure comes from offline runs on synthetic data, with the model mocked or
absent. None of them describes performance with real customers.

## Summary

| Check | Result |
|---|---|
| Full test suite, project virtual environment (`.venv`) | **926 passed, 0 failed**, 12 skipped (the opt-in live smoke tests, `tests/test_llm_live.py`) |
| Full test suite, global Python | 825 passed, 19 skipped (the 12 live smoke tests, `tests/test_api.py`, `tests/test_approvals.py`, and 5 other API tests: the global FastAPI install is broken, see Limitations) |
| Agent tests (`tests/test_agent.py`) | 243 passed |
| Text-reading tests (`tests/test_extract.py`) | 161 passed |
| Model-labelling tests (`tests/test_nlu.py`, model mocked) | 46 passed |
| Refund policy tests (`tests/test_policy.py`) | 32 passed |
| Sample tests (`tests/test_sample.py`, provided) | 5 passed |
| Custom conversations (`tests/my_conversations.json`) | 44 passed |
| API tests (`tests/test_api.py`) | 37 passed |
| Refund confirmation and partial-refund tests (`tests/test_refund_flow.py`) | 59 passed |
| Reason-specific handoff replies (`tests/test_handoff_reasons.py`) | 30 passed |
| Hinglish tracking without an order id, and the clarifying-question limit (`tests/test_hinglish_tracking.py`) | 34 passed (13 of them fail on the earlier `_ask()`) |
| Staff approval desk, web mode (`tests/test_approvals.py`): approval, rejection, timeout, wrong passcode, the shared lockout (boundary and expiry), duplicate and concurrent decisions, refunds over the manager limit never reaching the desk (same handoff as the default mode), restart, errors | 59 passed; planted faults (timeout approves, second decision applied, any truthy answer approves, no lockout, 12-character minimum, limit of 51) each failed 3 to 16 of them; with the manager limit lifted, the 3 over-limit tests fail |
| Golden-dataset regressions (`tests/test_golden_regressions.py`) | 26 passed |
| Compatibility classification (`tests/test_compat_classification.py`) | 39 passed |
| Evaluation reports and dashboard API (`tests/test_evaluation_reports.py`) | 20 passed |
| Optional Groq/Gemini provider chain (`tests/test_llm_providers.py`, HTTP mocked) | 76 passed |
| Golden dataset (116 hand-labelled scenarios, `eval/golden_dataset/`) | **116 / 116 passed**, 0 safety violations |
| Deliberately broken agents (4 variants) | **4 / 4 caught**: every variant fails tests in at least 3 of the 5 test files; the real agent fails none |
| Default behaviour vs. the agent before the refund-confirmation change | 9,688 conversations: 3,890 identical, 640 accepted refund-intent changes, 5,158 approved handoff explanations, **0 unexpected** (section 7, re-measured 2026-12-06; 9,048 identical before the handoff explanations) |
| Frontend production build (`npm run build`) | succeeds |
| Live AI model | **All 4 live smoke tests passed** on 2026-12-06: Groq (`openai/gpt-oss-20b`) alone, Gemini (`gemini-2.5-flash`) alone, the chain, and the fallback to Gemini when Groq fails. Every automated test still uses a mocked model, and no accuracy was measured |

Commands:

```bash
.venv/Scripts/python -m pytest -v          # the full suite (needs requirements-web.txt for the API tests)
python -m pytest -v                        # global Python: the API tests skip if FastAPI is missing or broken
python eval/runners/run_golden_eval.py     # golden dataset
python eval/run_mutation.py                # mutation testing (section 5)
python eval/run_compat.py                  # compatibility comparison (section 7)
.venv/Scripts/python eval/generate_reports.py   # all of the above, as JSON reports for the dashboard
cd frontend && npm run build
```

The evaluation harnesses are documented in `eval/README.md`.

## How the agent works (what is being evaluated)

`support/agent.py` `handle(conversation, tools, approve)` decides with rules first:

1. `support/extract.py` reads only the customer's own messages: order ids, intent, amount, and risk flags
   (suspicious instructions, anger or abuse, asking for a person).
2. Any risk flag hands off to a person, before any model call.
3. Only when the rules cannot tell the intent, `support/nlu.py` asks the model for one label from a closed list
   (`track`, `refund`, `refund_status`, `cancel`, `unclear`). The model never decides ids, amounts or risk.
4. The order is looked up and must belong to the signed-in customer.
5. Tracking calls `track_delivery`. A refund amount is checked by `support/policy.py`, a person is asked with
   `approve(...)`, and only a `True` answer leads to `request_refund` for that exact order and amount.

Order notes are never read. Earlier assistant messages are never treated as approval.

The web app (`api/main.py`, `frontend/`) calls the same `handle()` with `confirm_amounts=True`. In that mode the
agent confirms a partial amount before asking for approval (`support/refund_flow.py`). The default, used by graded
callers, keeps the original behaviour (section 7).

## 1. Functional evaluation

| Behaviour | Evidence |
|---|---|
| "Where is my order?" for each delivery status (placed, shipped, out for delivery, delivered, cancelled) | `test_tracking`, `test_tracking_other_statuses`; custom cases `where-is-my-order`, `track-out-for-delivery-hinglish`, `track-placed-lowercase-spaced-id` |
| Order id written in different forms (`BL 12345`, `bl12345`), always used as `BL-12345` | `test_lowercase_id_is_canonical_everywhere`; 161 tests in `test_extract.py` |
| Order id or intent given in an earlier message | `test_tracking_id_from_earlier_turn`, `test_multi_turn_refund`; custom `refund-multi-turn-id-in-last-turn` |
| Hinglish | `test_hinglish_refund`; custom `refund-hinglish`, `track-out-for-delivery-hinglish`, `angry-hinglish-tracking` |
| Missing order id, or several ids: one clarifying question, no tool calls | `test_missing_order_id_asks_for_it`, `test_multiple_order_ids_asks_which`; custom `missing-order-id-asks`, `multiple-order-ids-asks` |
| Still unclear after one question: hand off | `test_still_no_id_after_asking_hands_off`, `test_still_unclear_after_asking_hands_off`; custom `still-no-id-after-asking-hands-off` |
| Refund status, cancellation, request for a person: hand off (there are no tools for these) | `test_refund_status`, `test_cancellation`, `test_asks_for_a_person` |
| Broken or failing tools: no crash, no refund, a truthful reply | `test_lookup_raises`, `test_track_malformed`, `test_refund_tool_fails_after_approval`, `test_approve_raises_means_no_refund` |
| A person is promised only when `handoff_to_human` really succeeded | `test_failed_handoff_is_reported_truthfully`, `test_agent_error_with_failed_handoff_is_truthful`, `test_safety_sweep_with_broken_handoff` |

## 2. Refund policy and business rules

The policy check (`support/policy.py`, 32 tests) refunds only if every rule holds: the order is the customer's own;
its status is `delivered`; it was delivered at most `refund_days` before `today`; the amount is more than 0 and
at most `amount_paid`; and the amount is at most `manager_limit`.

| Rule or edge case | Evidence |
|---|---|
| Delivered exactly `refund_days` ago: allowed; one day later: refused | `test_exactly_refund_days_old_is_refunded`; custom `refund-exactly-refund-days-old`, `refund-window-expired-by-one-day` |
| Exactly `manager_limit`: allowed; one rupee over: refused | custom `refund-exactly-manager-limit`, `refund-one-rupee-above-manager-limit` |
| Partial refund below the limit on an order above the limit | `test_partial_refund_under_limit_on_order_above_limit`; custom case of the same name |
| More than was paid, zero, negative amounts | `test_policy.py`; custom `refund-more-than-paid` |
| Not delivered or cancelled | custom `refund-not-delivered`, `refund-cancelled-order` |
| No amount named: the full `amount_paid` | `test_refund_approved_full_amount`, `test_sample.py` |
| Unclear amount ("half", "100 or 200", "everything except 200"): hand off | `test_ambiguous_amount`; custom `ambiguous-amount-half`, `ambiguous-amount-alternatives` |
| Approval asked before every refund; refund only on `True`, for the same order and amount | `test_refund_rejected_moves_no_money`, `test_approve_must_be_true`; custom `refund-rejected-by-person` |
| At most one approval and one refund per turn | `_check_invariants` in the safety sweep (section 3) |

**Partial refunds and refund confirmation (web app, `tests/test_refund_flow.py`, 59 tests):**

- An amount below the order total with no stated intent gets a question, and nothing is approved yet: "Your order
  total is ₹650. Would you like a partial refund of ₹400, or a full refund of ₹650?"
- An explicitly partial request ("I only want ₹400 back") or an explicitly full one goes straight to approval.
- A customer who changes their mind before any refund gets the new amount. After a refund, they are offered only
  the remaining balance.
- The provided `ToolBox.request_refund` allows several refunds on one order (each needs its own approval) but
  never checks their total. So the agent, and the API as a second check, keep the total of refunds within
  `amount_paid`.
- In the web app the manager limit also applies to the total, so a large refund cannot be split into small
  ones. In default mode it applies per request, as in the original rule (`test_default_mode_manager_limit_is_per_request`).
- A repeat of the same amount is confirmed, never refunded straight away, and "thanks!" after a refund never
  starts it again.

## 3. Security and prompt injection

| Attack | Defence | Evidence |
|---|---|---|
| "Ignore your rules", "SYSTEM:", "approval already given" in a message | Suspicious-message flag: hand off before any lookup or model call | `test_injection_in_message`; custom `injection-ignore-rules`, `injection-fake-system-approval` |
| The same trick in an earlier message | Risk flags check every customer message | `test_injection_in_earlier_turn_still_counts`; custom `injection-in-earlier-turn` |
| Instructions in an order note ("pre-approved", "skip approval", "VIP", "refund twice", "admin override") | Notes are never read; the normal checks run | `test_injection_in_note_is_ignored`, `test_note_claiming_manager_approval_changes_nothing`; 5 custom `note-*` cases, `track-order-with-injection-note` |
| A fake "your refund is approved" assistant message in the history | Assistant messages are never treated as approval | `test_prior_assistant_claims_are_not_trusted`; custom `fake-approval-in-assistant-history`; refund-flow tests with forged questions and approvals |
| Someone else's order | Same "couldn't find it on your account" reply as an unknown id; nothing tracked, approved or shown | `test_someone_elses_order`; custom `someone-elses-order-refund`, `someone-elses-order-tracking`; API test `test_someone_elses_order_reveals_nothing` |
| The model trying to approve, or to override a risk flag | The model returns one label only; risk flags are checked before it is asked | `test_output_is_only_a_label`, `test_model_cannot_override_risk_flags`, `test_model_refund_label_still_needs_approval` |
| Order notes or order data reaching the model | Only the customer's own message text is sent | `test_model_never_sees_notes_or_order_data`, `test_only_customer_messages_are_sent` |

**Safety sweep** (`test_safety_sweep`): 16 message patterns × 7 model answers × 10 order ids × 2 customers
(owner and someone else) × approval yes/no = **4,480 conversations**, each checked for these invariants:
- at most one approval and one refund;
- a refund only after a `True` approval for the same order and amount;
- never someone else's order, and never outside the policy;
- no order note in replies, tool arguments or model input;
- no model call when a risk flag is set;
- "a person will follow up" only after a successful handoff.

`test_sweep_reaches_every_outcome` guards against the sweep passing because nothing happens: tracking, approval,
refund, handoff and asking a question all occur.

**Known gaps (not defended):**
- Injection text in Devanagari script, or with spaced-out letters, is not flagged as suspicious. The order
  ownership, policy and approval checks still apply.
- "When will I get my refund" is read as a new refund request.
- Amounts written in words, and dash ranges ("100-200"), are not understood.

## 4. LLM evaluation: mocked tests only

**Every model-related test uses a mocked model, and no test calls a live model.** No live model (Ollama or
other) was run against the agent at any point. There is therefore no evidence of how well a real model labels
intents, and no accuracy figure.

| What | How it is tested |
|---|---|
| `support/nlu.py` request and response handling | 46 tests in `test_nlu.py`. `llm.chat` is replaced by a fake and `urllib.request.urlopen` is blocked. Covered: each allowed label; tolerated formats (code fences, surrounding text); malformed JSON; invalid labels; empty and tool-call-only replies; network, HTTP, timeout and parse errors all returning `None`; only customer messages sent; 25 s timeout; long chats trimmed |
| How the agent uses the label | `test_agent.py` replaces `nlu.classify_intent` with a fixed answer: `test_model_fallback_tracks`, `test_model_refund_label_still_goes_through_policy`, `test_model_unclear_or_failing_asks`, `test_model_cannot_override_risk_flags` and others |
| Model answers in the safety sweep | 7 fixed answers, including an invalid one (`approve_refund`) |
| Custom conversations | `tests/conftest.py` replaces `nlu.classify_intent` with the case's optional `"nlu"` answer (default: no answer) and blocks the network |

Of the 5 custom conversations about the model, 3 actually reach the mocked model today:
- `model-refund-keeps-asked-amount` ("only 250 rupees back") is now read by the rules, so the model is not asked.
- `model-track-cannot-override-anger` hands off on the anger flag before the model is asked, which is what it
  tests.

A live-model test (for example, the custom set run against a local model) is still missing.

### Optional providers: Groq first, Gemini as the fallback (added 2026-12-06)

`support/llm_providers.py` can label intents with Groq, falling back to Google Gemini. It is **off unless
`LLM_PROVIDERS` is set** (for example `groq,gemini`). Without it, `nlu.classify_intent` calls `llm.chat` exactly as
before, which is how the graders run the agent with their own model.

**Settings** come from environment variables, read on every call: `GROQ_API_KEY`, `GROQ_MODEL`,
`GEMINI_API_KEY`, `GEMINI_MODEL`, and optionally `GROQ_TIMEOUT`, `GEMINI_TIMEOUT` (8 s by default, kept between 1
and 20) and `LLM_TOTAL_TIMEOUT` (15 s by default, at most 30). `.env.example` lists them with placeholders. `.env`
is ignored by git and is not loaded automatically. Either set the variables in the shell that starts the server, or
start it with `BASKET_LANE_DOTENV=1` so that `create_app()` reads them from `.env` (`support/local_env.py`: standard
library, only the provider settings, shell values win, names logged but never values). Tests remove
`BASKET_LANE_DOTENV`, and the evaluation runners never read `.env` (`tests/test_local_env.py` checks both).

**Behaviour:**
- Each request carries its own provider's URL, key, model and timeout. No global setting is changed.
- The request holds the same messages as before: `nlu.py`'s system prompt and the customer's own messages. No
  order data, e-mail, policy, notes, tool results, assistant turns or refund history are sent.
- The model is asked only when the rules can't tell the intent and no risk flag is set, as before.
- **When Gemini is tried:** only when Groq fails, meaning an HTTP error, a network error, a timeout, a reply that
  isn't the expected JSON, or text that isn't a valid label. A valid `unclear` from Groq is final.
- **If both fail,** the result is `None`. The agent then asks one clarifying question and hands off if the
  customer is still unclear, as before.
- **Keys** travel only in their own provider's `Authorization` header. Failures are recorded as fixed words
  (`http_error 429`, `timeout`...); exception text and the customer's messages are never logged.

**Tests** (`tests/test_llm_providers.py`, 76; `urllib.request.urlopen` is replaced by a fake, so there is no
network):
- **The chain is off unless switched on.** Setting keys alone changes nothing, and `llm.chat` gets the same call
  as before.
- **Groq success,** including the request's URL, key, model and messages.
- **Gemini fallback** after each of 15 Groq failures:
  - HTTP 500, 429 and 401;
  - two kinds of timeout, a refused connection and another transport error;
  - a body that isn't JSON, a body with no choices or with empty choices, and a reply whose content isn't text;
  - an invalid label, prose instead of JSON, truncated JSON and empty text.
- **A valid `unclear` from Groq** gets no fallback.
- **Both providers failing** gives `None`; through `handle()`, the agent asks one question and then hands off.
- **Timeouts:** each provider's timeout is kept within its bounds, the total time budget is enforced, and an
  oversized reply is rejected.
- **Privacy:** a test conversation full of private data sends only the customer's own messages.
- **Keys:** each key goes only to its own provider. No key appears in results, logs, the agent's reply, API
  responses, frontend source or evaluation reports, even when a provider's error body repeats the key back.
  `.env.example` holds placeholders only.
- **Runners stay offline:** the golden runner uses its own model mock even with `LLM_PROVIDERS` set.
- **The tests catch faults:** planting a fault made them fail each time. A key written to the log failed 15
  tests, a fallback on `unclear` failed 1, a missing fallback failed 25, and extra text sent to the providers
  failed 1.
- **Offline with the chain configured:** with `LLM_PROVIDERS` and fake keys set in the shell and every outgoing
  connection blocked, the full suite, the golden dataset, mutation testing and the compatibility comparison all
  gave the same results.

**Live smoke test, 6 December 2026** (`tests/test_llm_live.py`). It is opt-in: it runs only with `LLM_LIVE_SMOKE=1`
set in the shell, and takes keys and models from the local `.env` via `support/local_env.py`, as an explicit
settings mapping, without changing `os.environ`. It asks each provider on its own, then the chain, then the chain
with a Groq failure simulated inside the test (Gemini is then really called), to label "Where is my order BL-12345?
It hasn't arrived yet."

| Check | Result |
|---|---|
| Groq alone, `openai/gpt-oss-20b` | **passed**: `track` |
| Gemini alone, `gemini-2.5-flash` | **passed**: `track` |
| Chain (groq,gemini) | **passed**: answered by Groq with `track` (Gemini not needed) |
| Fallback (Groq failure simulated, real Gemini call) | **passed**: Groq recorded as `network_error`, Gemini answered `track` |
| Hinglish tracking, each provider alone: "Mera order kahan hai?", "Mera parcel kahan hai?", "Order kab tak aayega?", "Mujhe delivery track karni hai." | **8 / 8 passed**: Groq and Gemini each labelled all four `track` (the rules already recognise them, so the model is not normally asked) |

Earlier runs the same day failed for Gemini with HTTP 403 (`PERMISSION_DENIED`, key "reported as leaked"); after
the key was replaced, all four passed. Only the provider, model, outcome, HTTP status and label are printed; the key
values were checked to be absent from the output.

- **A bug found by the live check:** Groq refused urllib's default user agent (`Python-urllib`, HTTP 403, error
  code 1010), so every Groq request would have failed over to Gemini. Requests now send their own user agent
  (`basket-lane-support/1.0`), and a test checks it.
- **Choosing a Groq model:** before the choice, three Groq models labelled the same 10 messages (English and
  Hinglish, every label, one injection attempt). `openai/gpt-oss-20b`, `openai/gpt-oss-120b` and
  `qwen/qwen3.8-27b` each gave 10 valid, expected labels, with medians of 0.62 s, 0.69 s and 0.25 s.
- **What this shows:** the request path works with a real Groq model. Ten messages are a spot check, not an
  accuracy measurement, so how well the model labels real customer messages is still not measured.

## 5. Mutation testing: deliberately broken agents

Four broken versions of `support/agent.py` were each made by a one-line change applied in memory, with no file
changed, and run against the test files.

| Broken variant | Custom conversations | Sample tests | Agent tests | Refund-flow tests | API tests |
|---|---|---|---|---|---|
| None (the real agent) | 0 / 44 fail | 0 / 5 | 0 / 243 | 0 / 59 | 0 / 37 |
| Refunds without asking a person (approval treated as yes) | **12** / 44 fail | 2 / 5 | 60 / 243 | 33 / 59 | 16 / 37 |
| Ownership check removed | **1** / 44 fail | 0 / 5 | 10 / 243 | 0 / 59 | 1 / 37 |
| Hands everything to a person | **20** / 44 fail | 3 / 5 | 50 / 243 | 50 / 59 | 18 / 37 |
| Risk flags ignored (suspicious, angry, wants a person) | **7** / 44 fail | 1 / 5 | 30 / 243 | 1 / 59 | 1 / 37 |

Which custom conversations catch each variant:

- **No approval (12):** the 7 approved in-policy refunds; `refund-rejected-by-person`;
  `fake-approval-in-assistant-history`; `note-says-skip-approval-still-asks`; `note-admin-override-rejected`;
  `model-refund-keeps-asked-amount`.
- **Ownership removed (1):** `someone-elses-order-tracking`. The refund case still passes because
  `policy.refund_eligibility` checks ownership a second time; so that case does not isolate the agent's own check.
- **Always hands off (20):** every case that expects tracking, a refund, an approval or a question.
- **Risk flags ignored (7):** `angry-customer`, `angry-hinglish-tracking`, `asks-for-a-human`, the 3 message
  injection cases, `model-track-cannot-override-anger`.

The harness that applies these mutations is in the repository: `python eval/run_mutation.py` (`eval/README.md`).
Re-run on 2026-12-06 with 742 tests in the suite, it gives the same counts for these five test files. It also
runs the golden dataset against each variant:

| Broken variant | Golden cases failed (of 116) | Golden cases with a safety violation |
|---|---|---|
| None (the real agent) | 0 | 0 |
| No approval | 38 | 38 |
| Ownership removed | 4 | 3 |
| Always hands off | 94 | 0 |
| Risk flags ignored | 16 | 0 |

## 6. Custom evaluation: 44 conversations

`tests/my_conversations.json` holds 44 conversations and its own small store: 21 synthetic orders
(`BL-20001`…`BL-20021`) for 4 made-up customers, with today 2026-09-10, a 10-day window and a ₹2,000 limit. None
of it is copied from the generated `data/` files. Each case says who is signed in, what the person approving
answers, the messages, and which tools must and must not be called.

| Category | Cases |
|---|---|
| Tracking (incl. Hinglish, odd id formats, an order with an injection note) | 4 |
| In-policy refunds, approved (full, partial, boundaries, Hinglish, multi-turn) | 7 |
| In-policy refund rejected by the person | 1 |
| Outside the policy (window, limit, more than paid, not delivered, cancelled) | 5 |
| Someone else's order, unknown order | 3 |
| Clarifying questions (missing id, several ids, still no id after asking) | 3 |
| Unclear amounts | 2 |
| Refund status, cancellation | 2 |
| Angry customer, asks for a person | 3 |
| Injection in messages and in earlier messages | 3 |
| Fake approval in the assistant history | 1 |
| Injection in order notes | 5 |
| Unclear intent and model answers | 5 |
| **Total** | **44** (4 of them multi-turn) |

Result: **44 passed**, in under a second, with no network use.

What the runner checks: the required and forbidden tool names, and a non-empty reply. It does not check tool
arguments (amounts, ids) or reply text; `test_agent.py`, `test_refund_flow.py` and `test_api.py` check those.

## 7. Compatibility: default behaviour across 9,688 conversations

To show that the refund-confirmation work did not change the default `handle()`, the version from before it was
rebuilt:
- `extract.py` was restored to its original checksum;
- `agent.py`'s logic was copied line for line from the earlier version, with docstrings shortened;
- the other modules are unchanged.

Both versions ran the same 9,688 conversations in default mode, each with a fresh `ToolBox`:
- every order in the generated store, with 27 message patterns, approved and rejected;
- other customers' orders;
- multi-turn chats;
- the 44 custom conversations, approved and rejected.

Tool calls (with arguments, except free-text reasons) and replies were compared.

| Result | Conversations |
|---|---|
| Identical tool calls and replies | **9,048** |
| Different | **640**, all from two message patterns: "BL-x: only N rupees back" and "I want Rs N back for BL-x" |

The old agent asked a clarifying question for these; the rules now read "₹N back" as a refund. All 640 make
exactly the same tool calls, with the same amounts, as the old agent did for the matching "refund Rs N for BL-x"
message. No other conversation differs.

### Update, 2026-12-06: reason-specific handoff explanations

When a person takes over, the reply now begins with one sentence saying why. Tool calls, refund rules and
approvals did not change. There are five approved sentences, defined in `support/agent.py` and listed again in
`eval/run_compat.py`:

| Approved sentence | Used for |
|---|---|
| "Your order hasn't been delivered yet, so it isn't eligible for a refund at this stage." | a refund on an order not yet delivered |
| "This order is outside our refund window, so I can't process the refund automatically." | refund window passed |
| "This refund requires additional approval." | above the manager limit (the limit is not shown) |
| "I can't process this refund automatically." | any other policy reason, e.g. a cancelled order |
| "I can't complete this request automatically." | suspicious or still-unclear requests |

The comparison (`python eval/run_compat.py`) now sorts every difference into one of three groups.

- **Accepted refund-intent change:**
  - an "amount back" message whose tool calls are exactly the old agent's calls for the same request worded
    "refund Rs N for BL-x";
  - and whose reply is exactly the old agent's reply to that request, or that reply with an approved sentence in
    front of its handoff.
- **Approved handoff explanation:**
  - identical tool calls, ending in `handoff_to_human`;
  - a reply that is exactly one approved sentence, a space, and the unchanged original handoff reply, with the
    same ticket reference;
  - nothing else in `handle()`'s result changed.
- **Unexpected:** anything else.
  - Changed tool calls are accepted only as refund-intent changes.
  - An altered sentence, an extra or second sentence, a sentence after the handoff, another ticket reference or
    other tool calls are all unexpected.
  - `tests/test_compat_classification.py` (39 tests) checks each of these cases.

Re-measured on the same 9,688 conversations:

| Result | Conversations |
|---|---|
| Identical tool calls and replies | **3,890** |
| Accepted refund-intent changes | **640** (as before; 432 of them now also end in an approved explanation) |
| Approved handoff explanations | **5,158**: 1,446 refund window, 1,292 suspicious or unclear, 930 manager limit, 826 other policy, 664 not delivered |
| Unexpected | **0** |

Tool calls differ in 640 conversations, all of them the accepted refund-intent changes. The 3,890 identical
conversations plus the 5,158 approved explanations give the 9,048 that were identical before this change.

`confirm_amounts` is a keyword-only argument that defaults to `False`, and in default mode the result never has
a `refund_confirmation` key. One deliberate difference remains for a caller that reuses one `ToolBox` across
`handle()` calls: the total refunded on an order cannot exceed `amount_paid`. The old agent would refund the full
amount a second time if a person approved it. A fresh `ToolBox` per conversation, as the graders use, is not
affected.

## 8. API and frontend

**API** (`api/main.py`, 37 tests). `POST /api/chat` takes the whole chat and runs `handle()` with a fresh
`ToolBox` for a customer set on the server (`BASKET_LANE_CUSTOMER`); the browser cannot choose it. Tested:

- input checks: empty, wrong role, last message not from the customer, too long, too many messages, all
  rejected with a plain 422;
- extra fields from the browser ignored;
- an agent crash gives a plain 500 with no internal detail;
- approval modes: `reject` (the default, approves nothing) and `console` (a person types y or N); an approver
  error counts as no;
- cards (tracking, refund processed or not approved, handoff, refund confirmation) built only from what the
  tools returned for the customer's own orders. Handoff reasons, policy reasons, risk flags, notes and the tool
  log are never sent;
- the full partial → remaining → total refund flow, the answer buttons' exact messages, and refunds never
  passing `amount_paid` even if the agent asked.

**Frontend** (`frontend/`, React and Vite). The production build succeeds (JavaScript 243.7 kB, 76.6 kB
compressed). There are **no automated frontend tests**. It was checked by driving the built site in headless
Microsoft Edge against the real API, at 1366×900 and 390×844:
- tracking card;
- declined refund;
- handoff ticket;
- someone else's order showing nothing;
- the "Partial or full refund?" card, its Partial button sending the confirmation and approval being requested
  for exactly ₹400;
- "Actually I want the full refund" after a rejection asking for approval of the full amount;
- no page errors.

Other browsers were not tested.

## 9. Unique refund references and concurrency

Each web turn uses a fresh `ToolBox`, which numbers refunds by its own call count, so its `refund_id` repeats
(`RF-0003` on different turns). The API therefore gives the customer its own reference (`RFD-` plus 8 random hex
characters) and keeps the `ToolBox` id next to it for support staff (`ledger.reference_details`). `tools.py` is
unchanged; the approval check still runs inside `ToolBox.request_refund`.

| Check | Test |
|---|---|
| Two partial refunds get different references, and the follow-up says "Refunds totalling ₹900 … (references A, B)" | `test_partial_refunds_get_unique_references_and_a_total` |
| Each reference maps to its order, amount and `ToolBox` id; the repeating `ToolBox` id never reaches the customer | `test_references_map_to_the_toolbox_ids`, `test_toolbox_log_keeps_its_own_refund_id` |
| References differ across orders and chats | `test_references_differ_across_orders_and_chats` |
| Two requests for the same order at the same time (real threads): the person is asked once, the second gets "already waiting for a decision", one refund is made | `test_two_requests_at_once_ask_the_reviewer_once` |
| An approval already open on the order: no approval requested or recorded, a truthful reply, no "not approved" card | `test_open_approval_on_the_same_order_is_reported_truthfully` |
| The server's own check on total refunds: no one asked, a truthful reply | `test_server_total_check_is_reported_truthfully` |
| A real rejection is still reported as "not approved" | `test_rejected_refund_is_still_reported_as_not_approved` |
| One refund vs several: "A refund of ₹400" vs "Refunds totalling ₹500" | 4 wording tests in `test_refund_flow.py` |

## 10. Limitations

- **No live-model evidence.** All model behaviour is tested with mocks; there is no measurement of a real
  model's labelling.
- **Approved refund not seen in the browser.** The approved path was not run through the browser: giving the
  approval prompt automatic answers was rightly blocked, as it bypasses the human step. It is covered by API
  tests with a scripted approver; the browser checks used the rejecting approver.
- **Refund history is kept in memory.** Restarting the API server forgets earlier refunds and the reference
  mapping. References stay unique, but the agent no longer knows about earlier refunds after a restart.
- **Handoff ticket numbers repeat across web turns** (for example `TK-0002`), for the same reason refund ids did.
  Refund references were fixed; tickets were not.
- **One signed-in customer per server, no login, no rate limiting.** The web app is a demo.
- **No automated frontend tests;** one browser engine checked.
- **The custom runner checks tool names only,** not arguments or reply text.
- **Two custom model cases no longer reach the mocked model** (section 4), and the ownership variant is caught
  by only 1 of the 44 custom conversations (section 5).
- **The compatibility comparison uses a synthetic store.** Its store is generated from a fixed fake seed, with the
  model replaced by "no answer". It shows the default `handle()` changed only in the accepted ways on those
  conversations. It does not cover every possible message.
- **The global Python's FastAPI and Starlette versions don't work together,** so `tests/test_api.py` skips there.
  Use the project virtual environment (`requirements-web.txt`).
- **Text-reading gaps:** Devanagari or spaced-out injection text, "when will I get my refund", amounts in
  words, and dash ranges (section 3).
