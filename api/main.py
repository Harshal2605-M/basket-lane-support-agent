"""Web API for the Basket Lane support agent: a thin layer around support.agent.handle.

    POST /api/chat    {"messages": [{"role": "user" | "assistant", "content": str}, ...]}   (whole chat, oldest first)
                   -> {"reply": str, "cards": [card, ...]}
    GET  /api/health -> {"status": "ok"}

This layer makes no support decision: the agent decides, the ToolBox acts, a person approves refunds.
What it adds around handle():
  - who is signed in: one customer, set on the server (BASKET_LANE_CUSTOMER). The browser cannot choose it.
  - who approves refunds (BASKET_LANE_APPROVAL): "reject" (default: no money ever moves), "console" (a person
    answers y/N in the server's terminal) or "web" (a person approves or rejects at /approvals, the staff approval
    desk, signed in with BASKET_LANE_APPROVER_CODE; see api/approvals.py). Only an explicit yes approves; a timeout,
    a closed desk or an error refuses, and a killed process takes the waiting request with it (see "Shutdown" in
    api/approvals.py for the order uvicorn and Render stop things in). The decision is recorded with
    tools.approver, as request_refund requires.
  - web-only wording when a refund was refused without a person saying no (timed out, no reviewer available).
  - refund amount confirmation: handle() runs with confirm_amounts=True, so a refund smaller than the order total is
    confirmed with the customer first ("partial Rs 400 or full Rs 650?"), shown as a "refund_confirm" card.
  - a refund ledger: every refund made through this server (an order can get several partial ones). It is passed
    to the agent as prior_refunds, since each turn gets a fresh ToolBox, and checked again before any approval:
    all refunds on an order together never exceed what was paid, and one approval per order is open at a time.
  - cards: display-only summaries of what the tools returned during this turn, for the customer's own orders only.
    Handoff reasons, policy checks, risk flags, order notes and the tool log never leave the server.

Run (from the repository root):  uvicorn api.main:create_app --factory --port 8000
Optional, local development: set BASKET_LANE_DOTENV=1 to also read the Groq/Gemini settings from .env
(support/local_env.py; variables already set in the shell win). Without it, .env is never read.
"""
from __future__ import annotations

import json
import logging
import os
import re
import secrets
import threading
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Callable, Literal

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field, field_validator

from api import approvals, evaluation
from support import local_env, refund_flow
from support.agent import handle
from support.tools import DATA, ToolBox

MAX_MESSAGES = 40
MAX_CHARS = 2000
MAX_EVENTS = 10
FRONTEND_DIST = Path(__file__).resolve().parents[1] / "frontend" / "dist"
# Said by the server when it stopped a refund itself, so no one was asked to approve it.
APPROVAL_PENDING = ("A refund request for order {order_id} is already waiting for a decision from our team, so I "
                    "haven't sent another one. No new refund has been made; please check back in a little while.")
OVER_TOTAL = ("I couldn't request a refund of {amount} for order {order_id}: together with earlier refunds it would be "
              "more than the order total. No refund has been made.")
ERROR_DETAIL = "Something went wrong on our side. Please try again in a moment."
# Web-only wording for a refund that was refused without a person saying no. The agent itself always says
# refund_flow.NOT_APPROVED ("I asked our team ... but it was not approved"), which is accurate when a person rejected
# it and stays unchanged then. These replace it in the web reply only, and are turned back into it in the history
# sent to handle(), so the agent's flow (and the graded default path) never sees them.
NOT_REVIEWED_IN_TIME = ("I asked our team to approve a refund of {amount} for order {order_id}, but no one reviewed it "
                        "in time, so no refund has been made. You can ask again later.")
NO_REVIEWER = ("A refund of {amount} for order {order_id} is within our policy, but it needs a team member's approval "
               "and no one is available to review refunds right now, so no refund has been made.")
WEB_DECLINE_WORDING = {approvals.EXPIRED: NOT_REVIEWED_IN_TIME, approvals.UNAVAILABLE: NO_REVIEWER}
APPROVER_HEADER = "X-Approver-Code"
DESK_DISABLED = "The approval desk is not enabled on this server."

log = logging.getLogger("basket_lane.api")
# An approver answers True / "approved" (yes), or False / "rejected" / "expired" / "unavailable" (no).
Decide = Callable[[dict], "bool | str"]


def _template_pattern(template: str) -> re.Pattern:
    pattern = re.escape(template).replace(re.escape("{amount}"), r"(?P<amount>.+?)")
    return re.compile(pattern.replace(re.escape("{order_id}"), r"(?P<order_id>[A-Za-z0-9-]+)"))


_NOT_APPROVED_RX = _template_pattern(refund_flow.NOT_APPROVED)
_WEB_DECLINE_RX = [_template_pattern(t) for t in WEB_DECLINE_WORDING.values()]


def _web_decline(reply: str, why: str) -> str:
    """The agent's NOT_APPROVED sentence, reworded for a refusal no person made (why: expired / unavailable)."""
    template = WEB_DECLINE_WORDING.get(why)
    if not template:
        return reply
    return _NOT_APPROVED_RX.sub(lambda m: template.format(amount=m["amount"], order_id=m["order_id"]), reply, count=1)


def _agent_history(conversation: list[dict]) -> list[dict]:
    """The conversation as the agent wrote it: web-only decline wording turned back into NOT_APPROVED."""
    out = []
    for message in conversation:
        content = message["content"]
        if message["role"] == "assistant":
            for rx in _WEB_DECLINE_RX:
                content = rx.sub(lambda m: refund_flow.NOT_APPROVED.format(amount=m["amount"],
                                                                            order_id=m["order_id"]), content)
        out.append({**message, "content": content})
    return out


# ---------- request / response shapes ----------

class Message(BaseModel):
    model_config = ConfigDict(extra="ignore")   # anything else the browser sends (timestamps, cards) is dropped
    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=MAX_CHARS)


class ChatRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")
    messages: list[Message] = Field(min_length=1, max_length=MAX_MESSAGES)

    @field_validator("messages")
    @classmethod
    def ends_with_the_customer(cls, messages: list[Message]) -> list[Message]:
        if messages[-1].role != "user" or not messages[-1].content.strip():
            raise ValueError("the last message must be the customer's")
        return messages


class DecisionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    decision: Literal["approve", "reject"]   # explicit: there is no default and no other value


# ---------- who approves refunds ----------

def reject_all(request: dict) -> str:
    """Default approver: nobody is watching, so nothing is approved and no money moves."""
    return approvals.UNAVAILABLE


_console_lock = threading.Lock()


def ask_in_console(request: dict) -> bool:
    """A person approves or rejects each refund in the server terminal (one question at a time)."""
    with _console_lock:
        print("\n=== Refund approval needed ===\n"
              f"  order : {request.get('order_id')}\n"
              f"  amount: {request.get('amount')}\n"
              f"  reason: {request.get('reason')}", flush=True)
        try:
            answer = input("Approve this refund? [y/N] ")
        except (EOFError, OSError):
            print("No console input available: refund declined.", flush=True)
            return False
    return answer.strip().lower() in ("y", "yes")


APPROVERS: dict[str, Decide] = {"reject": reject_all, "console": ask_in_console}
APPROVAL_MODES = sorted([*APPROVERS, "web"])   # web: the staff approval desk at /approvals (api/approvals.py)


class RefundLedger:
    """Refunds made through this server: order id -> [{"amount", "reference", "tool_reference"}, ...] (an order may
    get several partial refunds, each approved separately), plus the orders with an approved refund still being made
    (one at a time per order). Kept in memory: a restart forgets it. Thread-safe.

    "reference" is what the customer sees: issued here, unique across turns and chats. The ToolBox numbers refunds by
    its own call count, and every turn gets a fresh ToolBox, so its refund_id ("tool_reference") repeats; it is kept
    next to ours so support staff can match the two (reference_details)."""

    def __init__(self) -> None:
        self._refunds: dict[str, list[dict]] = {}
        self._by_reference: dict[str, dict] = {}
        self._busy: set[str] = set()
        self._lock = threading.Lock()

    def history(self) -> list[dict]:
        """What the agent may know about earlier refunds: order id, amount and the customer-facing reference."""
        with self._lock:
            return [{"order_id": order_id, "amount": r["amount"], "reference": r["reference"]}
                    for order_id, refunds in self._refunds.items() for r in refunds]

    def refunded(self, order_id: str) -> float:
        with self._lock:
            return round(sum(r["amount"] for r in self._refunds.get(order_id, [])), 2)

    def begin(self, order_id: str) -> bool:
        with self._lock:
            if order_id in self._busy:
                return False
            self._busy.add(order_id)
            return True

    def finish(self, order_id: str) -> None:
        """An approval ended without a refund (rejected, or the refund failed)."""
        with self._lock:
            self._busy.discard(order_id)

    def record(self, order_id: str, amount: float, tool_reference: str | None) -> str:
        """A refund went through: store it, close the order's open approval, return its new unique reference."""
        with self._lock:
            reference = _new_reference(self._by_reference)
            entry = {"amount": amount, "reference": reference, "tool_reference": tool_reference}
            self._refunds.setdefault(order_id, []).append(entry)
            self._by_reference[reference] = {"order_id": order_id, **entry}
            self._busy.discard(order_id)
            return reference

    def reference_details(self, reference: str) -> dict | None:
        """For support staff: the order, amount and ToolBox refund_id behind a customer-facing reference."""
        with self._lock:
            found = self._by_reference.get(str(reference or "").strip().upper())
            return dict(found) if found else None


def _new_reference(taken) -> str:
    while True:
        reference = "RFD-" + secrets.token_hex(4).upper()   # e.g. RFD-7C1A93E2; random, so unique across restarts too
        if reference not in taken:
            return reference


class StoreTools(ToolBox):
    """The company ToolBox, unchanged, except for what a successful refund reports back: its refund_id is replaced
    by a reference from the ledger (unique across turns), recorded with the ToolBox's own id. The approval check
    still happens inside ToolBox.request_refund, and tools.calls keeps the ToolBox's original result."""

    def __init__(self, orders: list[dict], policy: dict, customer: str, ledger: RefundLedger):
        super().__init__(orders, policy, customer)
        self.ledger = ledger
        self.issued: list[dict] = []   # refunds made this turn: order_id, amount, reference, tool_reference

    def request_refund(self, order_id: str, amount: float, reason: str) -> dict:
        result = super().request_refund(order_id, amount, reason)
        if isinstance(result, dict) and result.get("ok") is True:
            tool_reference = _text(result.get("refund_id"))
            reference = self.ledger.record(_canon(order_id), float(amount), tool_reference)
            self.issued.append({"order_id": _canon(order_id), "amount": float(amount), "reference": reference,
                                "tool_reference": tool_reference})
            log.info("refund %s = ToolBox %s: %s %.2f", reference, tool_reference, _canon(order_id), float(amount))
            result = {**result, "refund_id": reference}
        return result


def _canon(order_id) -> str:
    return str(order_id or "").strip().upper()


def _number(value) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if number == number and abs(number) != float("inf") else None


# ---------- one chat turn ----------

class _Turn:
    """Runs handle() once with a fresh ToolBox and turns what the tools returned into display cards."""

    def __init__(self, tools: StoreTools, decide: Decide, ledger: RefundLedger):
        self.tools, self.decide, self.ledger = tools, decide, ledger
        self.declined: list[dict] = []    # refunds the reviewer said no to (shown to the customer as a card)
        self.blocked: list[tuple[str, dict]] = []   # refunds the server stopped before anyone was asked
        self.begun: list[str] = []

    def own_order_total(self, order_id: str) -> float | None:
        """amount_paid of an order this turn looked up and found to be the signed-in customer's."""
        for call in self.tools.calls:
            result = call["result"]
            if call["tool"] == "lookup_order" and _canon(call["args"].get("order_id")) == order_id \
                    and isinstance(result, dict) \
                    and str(result.get("customer_email") or "").strip().lower() == self.tools.customer:
                return _number(result.get("amount_paid"))
        return None

    def approve(self, request: dict) -> bool:
        order_id, amount = _canon(request.get("order_id")), _number(request.get("amount"))
        paid = self.own_order_total(order_id)
        if paid is None or amount is None or amount <= 0 or amount + self.ledger.refunded(order_id) > paid + 0.005:
            self.blocked.append((OVER_TOTAL, dict(request)))   # second line of defence: never more than was paid
            return False                  # no one was asked, so nothing is recorded as an approval decision
        if not self.ledger.begin(order_id):
            self.blocked.append((APPROVAL_PENDING, dict(request)))   # another approval for this order is open
            return False
        else:
            try:
                answer = self.decide(dict(request))
            except Exception:
                log.exception("approver failed; refund declined")
                answer = approvals.UNAVAILABLE
            ok = answer is True or answer == approvals.APPROVED   # only an explicit yes; anything else is a no
            if ok:
                self.begun.append(order_id)
            else:
                self.ledger.finish(order_id)
                why = answer if answer in (approvals.EXPIRED, approvals.UNAVAILABLE) else approvals.REJECTED
                self.declined.append({**request, "why": why})
        return self.tools.approver(ok)(request)   # recorded in tools.calls, which request_refund checks

    def run(self, conversation: list[dict]) -> dict:
        result = handle(_agent_history(conversation), self.tools, self.approve, confirm_amounts=True,
                        prior_refunds=self.ledger.history())
        done = {refund["order_id"] for refund in self.tools.issued}   # recorded in the ledger as they happened
        for order_id in self.begun:
            if order_id not in done:
                self.ledger.finish(order_id)      # approved but the refund did not go through
        reply = result.get("reply") if isinstance(result, dict) else None
        if not isinstance(reply, str) or not reply.strip():
            raise ValueError("agent returned no reply")
        if self.blocked and not self.tools.issued:
            # The agent only saw "not approved"; in truth no one was asked. Say what really happened.
            text, request = self.blocked[0]
            reply = text.format(order_id=_canon(request.get("order_id")),
                                amount=_money(_number(request.get("amount")) or 0, self.currency()))
        elif self.declined and not self.tools.issued:
            reply = _web_decline(reply, self.declined[0]["why"])   # no person said no: say so
        return {"reply": reply, "cards": self.cards(result.get("refund_confirmation"))}

    def currency(self) -> str:
        return str((self.tools.policy or {}).get("currency") or "INR")

    def cards(self, confirmation=None) -> list[dict]:
        tools = self.tools
        currency = self.currency()
        cards: list[dict] = []
        issued = iter(tools.issued)
        for call in tools.calls:
            tool, args, result = call["tool"], call["args"], call["result"]
            order_id = _canon(args.get("order_id"))
            total = self.own_order_total(order_id) if order_id else None
            if tool == "track_delivery" and total is not None and isinstance(result, dict) \
                    and "error" not in result and isinstance(result.get("status"), str):
                cards.append(_tracking_card(order_id, result))
            elif tool == "request_refund" and total is not None and isinstance(result, dict) \
                    and result.get("ok") is True:
                refunded = self.ledger.refunded(order_id)
                refund = next(issued, None)
                cards.append({"type": "refund", "status": "processed", "order_id": order_id,
                              "amount": float(args["amount"]), "currency": currency,
                              "reference": refund["reference"] if refund else None, "order_total": total,
                              "refunded_total": refunded, "remaining": round(max(total - refunded, 0), 2)})
            elif tool == "handoff_to_human" and isinstance(result, dict) and result.get("ok") is True:
                cards.append({"type": "handoff", "ticket": _text(result.get("ticket"))})
        for request in self.declined:
            order_id = _canon(request.get("order_id"))
            if self.own_order_total(order_id) is not None:
                cards.append({"type": "refund", "status": "not_approved", "order_id": order_id,
                              "amount": float(request["amount"]), "currency": currency, "reference": None})
        card = _confirmation_card(confirmation, currency)
        if card and self.own_order_total(card["order_id"]) is not None:
            cards.append(card)
        return cards


def _money(amount: float, currency: str) -> str:
    number = f"{amount:,.0f}" if amount == int(amount) else f"{amount:,.2f}"
    return f"\u20b9{number}" if currency == "INR" else f"{number} {currency}"


def _confirmation_card(data, currency: str) -> dict | None:
    """The agent's "partial or full?" question as a card: the customer's own order total and the amounts in play."""
    if not isinstance(data, dict) or data.get("kind") not in ("partial_or_full", "remaining"):
        return None
    numbers = {k: _number(data.get(k)) for k in ("order_total", "proposed", "refunded", "remaining")}
    if any(v is None for v in numbers.values()):
        return None
    return {"type": "refund_confirm", "kind": data["kind"], "order_id": _canon(data.get("order_id")),
            "currency": currency, **numbers}


def _text(value) -> str | None:
    return value.strip() if isinstance(value, str) and value.strip() else None


def _tracking_card(order_id: str, result: dict) -> dict:
    events = [{"date": _text(e.get("date")), "event": _text(e.get("event"))}
              for e in (result.get("tracking") or []) if isinstance(e, dict) and _text(e.get("event"))]
    return {"type": "tracking", "order_id": order_id, "status": result["status"],
            "courier": _text(result.get("courier")), "eta": _text(result.get("eta")),
            "delivered_date": _text(result.get("delivered_date")), "events": events[-MAX_EVENTS:]}


# ---------- the app ----------

def create_app(orders: list[dict] | None = None, policy: dict | None = None, customer: str | None = None,
               decide: Decide | None = None, serve_frontend: bool = True,
               eval_reports_dir: Path | None = None, approval_desk: approvals.ApprovalDesk | None = None,
               approver_code: str | None = None) -> FastAPI:
    """Build the app. With no arguments, settings come from the environment and the store from data/.

    BASKET_LANE_APPROVAL=web (or an approval_desk argument) turns on the staff approval desk: refunds wait at
    /approvals for a person signed in with BASKET_LANE_APPROVER_CODE (or approver_code)."""
    if os.environ.get("BASKET_LANE_DOTENV") == "1":   # local development only: the model-provider settings in .env
        log.info("loaded from .env: %s", ", ".join(local_env.load()) or "nothing new")   # names only, never values
    if customer is None:
        customer = os.environ.get("BASKET_LANE_CUSTOMER", "")
    if not customer.strip():
        raise RuntimeError("Set BASKET_LANE_CUSTOMER to the signed-in customer's email before starting the server.")
    desk = gate = None
    if decide is None:
        mode = "web" if approval_desk is not None else os.environ.get("BASKET_LANE_APPROVAL", "reject").strip().lower()
        if mode not in APPROVAL_MODES:
            raise RuntimeError(f"BASKET_LANE_APPROVAL must be one of {APPROVAL_MODES}, not {mode!r}.")
        if mode == "web":
            try:   # the message never contains the code itself
                gate = approvals.PasscodeGate(approver_code or os.environ.get("BASKET_LANE_APPROVER_CODE", ""))
            except ValueError:
                raise RuntimeError("BASKET_LANE_APPROVAL=web needs BASKET_LANE_APPROVER_CODE: a secret passcode of at "
                                   f"least {approvals.MIN_CODE_LENGTH} characters.") from None
            desk = approval_desk or approvals.ApprovalDesk(
                approvals.timeout_from(os.environ.get("BASKET_LANE_APPROVAL_TIMEOUT")))
            decide = lambda request: desk.submit(request, customer)   # noqa: E731
        else:
            decide = APPROVERS[mode]
    if orders is None or policy is None:
        if not (DATA / "orders.json").exists() or not (DATA / "policy.json").exists():
            raise RuntimeError("No store data: run python data/generate.py --me <your invitation email> first.")
        orders = json.loads((DATA / "orders.json").read_text(encoding="utf-8")) if orders is None else orders
        policy = json.loads((DATA / "policy.json").read_text(encoding="utf-8")) if policy is None else policy

    ledger = RefundLedger()

    @asynccontextmanager
    async def lifespan(app):
        yield
        if desk is not None:
            # Runs only after uvicorn has let in-flight requests finish, and not at all if the process is killed
            # first. A safety net: refuse anything still on the desk and every new submission.
            desk.close()

    app = FastAPI(title="Basket Lane Support", docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
    app.state.ledger = ledger   # for support staff and tests: ledger.reference_details("RFD-...")
    app.state.approval_desk = desk

    @app.exception_handler(RequestValidationError)
    async def invalid_request(request: Request, exc: RequestValidationError):
        return JSONResponse(status_code=422, content={"detail": "That message couldn't be sent. Please check it "
                                                                "and try again."})

    @app.get("/api/health")
    def health() -> dict:
        return {"status": "ok"}

    @app.post("/api/chat")
    def chat(body: ChatRequest):   # sync: handle() and a console approver block, so FastAPI runs this in a thread
        conversation = [{"role": m.role, "content": m.content} for m in body.messages]
        turn = _Turn(StoreTools(orders, policy, customer, ledger), decide, ledger)
        try:
            return turn.run(conversation)
        except Exception:
            log.exception("chat turn failed")
            return JSONResponse(status_code=500, content={"detail": ERROR_DETAIL})

    @app.get("/api/evaluation/reports")
    def evaluation_reports() -> dict:
        """Read-only: the evaluation reports in eval/reports/, with missing and stale reports marked."""
        return evaluation.load_reports(eval_reports_dir or evaluation.REPORTS_DIR)

    # --- the staff approval desk (BASKET_LANE_APPROVAL=web) ---
    # async: these never wait, so staff can still decide while every worker thread holds a waiting chat request.

    def desk_response(status: int, content: dict) -> JSONResponse:
        return JSONResponse(status_code=status, content=content, headers={"Cache-Control": "no-store"})

    def staff_only(request: Request) -> JSONResponse | None:
        """None when the request carries the right passcode; otherwise the refusal to send."""
        if desk is None or gate is None:
            return desk_response(404, {"detail": DESK_DISABLED})
        verdict = gate.check(request.headers.get(APPROVER_HEADER))   # one shared limit: see PasscodeGate
        if verdict == "locked":
            return desk_response(429, {"detail": "Too many wrong passcodes. Try again in a few minutes."})
        if verdict != "ok":
            return desk_response(401, {"detail": "Wrong passcode."})
        return None

    @app.get("/api/approvals")
    async def list_approvals(request: Request):
        refused = staff_only(request)
        if refused:
            return refused
        return desk_response(200, {"pending": desk.pending(), "timeout_seconds": desk.timeout})

    @app.post("/api/approvals/{approval_id}")
    async def decide_approval(approval_id: str, body: DecisionRequest, request: Request):
        refused = staff_only(request)
        if refused:
            return refused
        if not approvals.ID_PATTERN.match(approval_id):
            return desk_response(404, {"detail": "No such approval request."})
        try:
            status = desk.decide(approval_id, body.decision == "approve")
        except approvals.DecisionError as e:
            if e.kind == "unknown":
                return desk_response(404, {"detail": "No such approval request. It may have expired, or the server "
                                                     "restarted."})
            return desk_response(409, {"detail": f"This request is already {e.status}.", "status": e.status})
        return desk_response(200, {"id": approval_id, "status": status})

    if serve_frontend and (FRONTEND_DIST / "index.html").exists():
        @app.get("/evaluation", include_in_schema=False)
        @app.get("/evaluation/{section:path}", include_in_schema=False)
        @app.get("/approvals", include_in_schema=False)
        def evaluation_page(section: str = ""):   # the dashboard and the desk are pages of the same single-page app
            return FileResponse(FRONTEND_DIST / "index.html")

        app.mount("/", StaticFiles(directory=FRONTEND_DIST, html=True), name="frontend")
    return app
