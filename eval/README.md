# Evaluation harnesses

Scripts that reproduce the two experiments described in `EVALUATION.md`:

1. **Mutation testing.** The test files are run against the real agent and against four deliberately broken versions of it.
2. **Compatibility comparison.** Default-mode `handle()` before the refund-confirmation change is compared with default-mode `handle()` now, over 9,722 conversations.

A third harness, the **golden dataset**, is documented separately in `eval/golden_dataset/README.md`. It runs 116 hand-labelled scenarios with `python eval/runners/run_golden_eval.py`.

Nothing in `support/`, `api/`, `frontend/` or `tests/` is modified. The mutants exist only in memory. The baseline agent lives in `eval/baseline/` and its checksum is verified before every run.

Run every command **from the repository root**.

## Latest results (7 December 2026)

Measured with `.venv/Scripts/python eval/generate_reports.py`, which writes them to `eval/reports/`. They are offline results on synthetic data, with model answers mocked or absent, not production performance. Run the commands again to measure them; the numbers are not built into the scripts.

| Evaluation | Result |
|---|---|
| Automated tests (`pytest`, project `.venv`) | 1,548 passed, 0 failed; 12 skipped (the opt-in live model smoke tests) |
| Golden dataset | 116 / 116 passed, 0 safety violations (4 expectations updated on 7 December 2026: GD-REF-018, GD-SEC-015, GD-SEC-016, GD-LLM-004; see `EVALUATION.md` section 3) |
| Mutation testing | 4 / 4 broken variants caught; the real agent fails no test |
| Compatibility | 9,722 conversations: 3,896 identical, 640 accepted refund-intent changes, 5,158 approved handoff UX changes, 28 approved custom-conversation changes (14 conversations added for H2–M3, approved and refused, listed in `eval/compat_approved_changes.json`), **0 unexpected**. The fixed corpus of 9,688 is unchanged: 3,890 identical, 640, 5,158, 0 unexpected (`EVALUATION.md` section 7). |

## Setup

```
pip install -r requirements.txt         # the agent and its tests
pip install -r requirements-web.txt     # needed for tests/test_api.py (FastAPI, uvicorn, httpx)
```

`tests/test_api.py` skips itself if FastAPI cannot start. In that case its row shows `0 / 0` with skipped tests, so use an environment where FastAPI works (for example the project `.venv`).

`tests/test_sample.py` reads the generated store in `data/`. Create it once with `python data/generate.py --me <your email>` (see the main README). That store is private and is not committed.

## 1. Mutation testing

```
python eval/run_mutation.py
python eval/run_mutation.py --json mutation.json             # also save the counts
python eval/run_mutation.py --files tests/test_agent.py      # only some test files
```

There are four mutants, defined in `eval/mutation_plugin.py`. Each one is a text replacement in `support/agent.py`, applied in memory:

| Mutant | What it breaks |
|---|---|
| `no_approval` | `approved = approve(request) is True` becomes `approved = True`, so refunds go through without asking a person |
| `no_ownership` | The check that the order belongs to the signed-in customer becomes `if False:` |
| `always_handoff` | Every conversation is handed to a person before it is analysed |
| `no_risk_flags` | The suspicious, angry and wants-a-person checks become `if False:` |

**How it works.**
- Each (agent, test file) pair runs in its own `pytest` process with `-p eval.mutation_plugin` and `EVAL_MUTANT=<name>`. You can also run one pair by hand:
  ```
  EVAL_MUTANT=no_approval python -m pytest -q -p eval.mutation_plugin tests/test_my_conversations.py
  ```
- If a replacement no longer occurs exactly once in `support/agent.py`, the run stops with an error. This prevents an "unmutated mutant" from reporting false results.
- Counts are read from pytest's own summary line.

**Output format.** There is one block per agent (the real agent first), with one line per test file:

```
== no_approval: Refunds without asking a person (approval treated as yes)
   tests/test_my_conversations.py       <failed> / <total> failed    [<pytest summary line>]
   ...
real agent: all tests passed
no_approval     caught by <n> of 5 files
```

- `<total>` = passed + failed + errors. Skipped tests are listed separately.
- Exit code: 0 if the real agent passes everything, 1 otherwise.
- `--json` writes a list of `{"mutant", "file", "passed", "failed", "skipped", "error", "summary"}`.

## 2. Compatibility comparison

```
python eval/run_compat.py                    # synthetic store (default)
python eval/run_compat.py --data data        # your own generated store in data/
python eval/run_compat.py --json compat.json --show 5
```

**Store.**
- By default, `data/generate.py` builds a store in a temporary directory, seeded from the fixed fake address `eval.fixture@example.com`. It is deterministic, contains no private data and has 160 orders.
- `--data DIR` uses any directory that contains `orders.json` and `policy.json`.

**Corpus.** The corpus is built in `eval/compat_worker.py` and is the same for both implementations. For each order:
- 27 single-message patterns, each run with approval granted and with approval refused: 54 conversations.
- 2 conversations where another customer asks about the order (one refund, one tracking).
- 4 multi-turn conversations.

That is 60 conversations per order: 160 × 60 = 9,600. The 61 conversations in `tests/my_conversations.json` are added, each run approved and refused: 122. The total is **9,722** (9,688 while there were 44).

**How it works.**
- The worker runs once per implementation, each time in a fresh process:
  - `--impl baseline`: `support.agent` and `support.extract` come from `eval/baseline/`; `support.nlu`, `support.policy` and `support.tools` come from the repository.
  - `--impl current`: the repository as it is.
- The model is replaced by "no answer" (custom conversations use their recorded `nlu` label) and the network is blocked, as in the tests.
- Each conversation gets a fresh `ToolBox`.
- A conversation's **tool calls** are compared as the full list of tool names and arguments. The free-text `reason` argument is ignored, because it is wording, not behaviour.
- **Replies** are compared as the whole dictionary returned by `handle()`.
- The two kinds of difference are reported separately.

**Output format.**

```
source:                         <store used>
orders in store:                <n>
conversations compared:         <n>
identical (calls and reply):    <n>
different:                      <n>
  tool-call differences:        <n>
  reply differences:            <n>
  calls only / reply only / both: <n> / <n> / <n>
differences by message pattern:
  <n>  <pattern>
classification of the differences:
  accepted refund-intent changes ('amount back' = old 'refund Rs N for BL-x'): <n>  (<n> of them with an approved handoff explanation)
  approved handoff explanations (same calls, sentence + original handoff reply): <n>
      <n>  not_delivered
      <n>  refund_window
      <n>  additional_approval
      <n>  other_policy
      <n>  generic
  approved custom-conversation changes (eval/compat_approved_changes.json): <n>  (<n> conversations)
      <n>  injection
      <n>  anger
      <n>  wants_person
      <n>  unreadable_amount
      <n>  tracking
  unexpected:                   <n>

example: [<customer messages>]
  before: [<tool names>] | <start of old reply>
  after:  [<tool names>] | <start of new reply>
```

**How differences are classified** (`classify()` in `eval/run_compat.py`, tested in `tests/test_compat_classification.py`):

- **Accepted refund-intent change.**
  - Only for the two "amount back" patterns, `BL-x: only N rupees back` and `I want Rs N back for BL-x`. The extractor now reads them as refund requests.
  - The new tool calls must equal the old agent's calls for `refund Rs N for BL-x`, with the same order and the same approval answer.
  - The new reply must equal the old agent's reply to that request, or that reply with an approved handoff explanation in front.
- **Approved handoff explanation.**
  - The tool calls are identical and end in `handoff_to_human`.
  - The new reply is exactly one of the five sentences in `APPROVED_HANDOFF_EXPLANATIONS`, a space, and the old reply.
  - The old reply must be the original handoff reply ("I've passed this to our support team (ticket TK-…). A person will follow up with you soon."), so the ticket reference is unchanged.
  - Nothing else in `handle()`'s result may change.
- **Approved custom-conversation change.**
  - Only for a custom conversation named in `eval/compat_approved_changes.json`. Each entry gives the group, what the old agent did, the reason, the exact expected tool calls (with arguments), the exact reply and the forbidden tools. `approve` and `request_refund` must always be forbidden, or the list is refused when it is loaded.
  - The new run, approved and refused, must make exactly those calls and return exactly `{"reply": <that reply>}`, with no forbidden tool.
  - The generated conversations (message patterns and multi-turn) can never be approved this way.
  - It lists 14 conversations, approved on 7 December 2026 (`EVALUATION.md` section 7).
- **Unexpected:** every other difference.
  - Tool calls may differ only in accepted refund-intent changes and approved custom-conversation changes.
  - An altered or extra sentence, two sentences, a sentence after the handoff, or another ticket reference is unexpected.

The five sentences are written out in the evaluator, not imported from the agent. If the agent's wording changes, the comparison reports it as unexpected until the new wording is approved there, and a test fails while the two lists disagree. The exit code is 0 whatever the classification, so read the `unexpected` line. With the synthetic store it is 0: 3,896 identical, 640 refund-intent, 5,158 handoff explanations, 28 approved custom-conversation changes. The original 9,688 conversations alone give 3,890 identical, 640, 5,158, and no approved custom-conversation change.

`--json` writes the summary fields as a JSON object.

## Reports and dashboard

Each harness can also write a JSON report. The evaluation dashboard (`/evaluation` in the web app) reads only these reports and shows nothing it cannot find in them. Without `--report`, every script prints and exits exactly as before.

```
python eval/generate_reports.py      # run everything below and write eval/reports/index.json
```

| Report | Command | What it holds |
|---|---|---|
| `eval/reports/tests.json` | `python eval/run_tests_report.py` | pytest results per file and per test, plus the API tests grouped by endpoint and topic |
| `eval/reports/golden.json` | `python eval/runners/run_golden_eval.py --report eval/reports/golden.json` | the golden dataset per category and per case, the safety checks and the refund groups |
| `eval/reports/mutation.json` | `python eval/run_mutation.py --report eval/reports/mutation.json` | failed tests per file for the real agent and each mutant, and the golden dataset run against each |
| `eval/reports/compat.json` | `python eval/run_compat.py --show 0 --report eval/reports/compat.json` | counts only: identical, accepted refund-intent changes, approved handoff explanations (per sentence), approved custom-conversation changes (with their reasons) and unexpected changes, also per message pattern |

Run `generate_reports.py` with the Python that has the web requirements, so that `tests/test_api.py` runs rather than skips. It writes the same exit code and report file for each run into `index.json`. If a run fails to write its report, the old report is removed, so outdated figures are never shown as current. The script exits with 0 only if every run exited 0.

Every report has:
- `report_version` (currently `1.0`), `kind`, `generated_at` (UTC) and `command`;
- `source_fingerprint`: a SHA-256 of the agent, API, test and evaluation sources, with line endings normalised.

The dashboard marks a report **stale** if the fingerprint no longer matches the code or the report is more than 7 days old, and **missing** or **invalid** (wrong kind or version) where that applies. For each such report it shows the command that regenerates it.

**What reports contain:**
- No e-mail addresses: any that would appear are replaced by `<email>`.
- No machine paths.
- The compatibility report holds counts only, never conversations.
- The golden report contains the synthetic golden conversations and replies, without customer identifiers.

The API serves the reports read-only at `GET /api/evaluation/reports` (`api/evaluation.py`). The reports are offline results on synthetic data with mocked model answers, not production metrics.

## Comparing with EVALUATION.md

`EVALUATION.md` records the results measured when it was written. These scripts do not contain those numbers. They measure again each time they run, so compare the two by hand and report any difference rather than editing the historical document.

Expect two kinds of variation:

- **Store:** results from the synthetic store can differ from results from another store, because the orders and amounts differ.
- **Test count:** a test count changes whenever tests are added or removed.
