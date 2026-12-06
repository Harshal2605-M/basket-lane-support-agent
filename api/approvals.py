"""The staff approval desk for the web app (BASKET_LANE_APPROVAL=web): a person approves or rejects each refund in the
browser, at /approvals, instead of the server terminal.

How a refund is decided
    The agent asks for approval (handle() calls approve(request)); api/main.py has already checked the amount and that
    no other approval is open for the order. ApprovalDesk.submit() puts the request on the desk and waits. A member of
    staff, signed in with the approver passcode, approves or rejects it; the waiting chat request then continues with
    that answer, and only "approved" lets ToolBox.request_refund move money.

Fail closed: everything other than an explicit approval refuses the refund.
    - nobody decides within the timeout             -> "expired"
    - the desk is full, or already closed (see Shutdown)  -> "unavailable"
    - the process is killed: the waiting chat request dies with it, so nothing is approved; after a restart the desk
      is empty and old approval ids are unknown (404).
    - a decision on an approval that is already decided or expired -> refused (409), never applied twice.
Deciding and expiring take the same lock, so exactly one outcome wins.

The passcode (BASKET_LANE_APPROVER_CODE, at least 16 characters) is compared in constant time and never logged,
returned or stored by the browser beyond the open page. Wrong passcodes share one limit (PasscodeGate).

Shutdown, in the order it happens:
    1. On SIGTERM, uvicorn stops accepting new connections, then waits for requests already in flight to finish.
       A chat request waiting at the desk is one of them: it goes on waiting until it is decided or its timeout
       (up to 150 s, 120 s by default) refuses it. A staff decision needs a new request, which normally can no
       longer reach the stopping server; one that is still applied is an explicit approval like any other.
    2. Only then does the app's lifespan shutdown run close(), which refuses anything still on the desk and every
       new submission. With uvicorn's default settings nothing is usually left by then; close() is a safety net.
    3. Render sends SIGKILL if the process has not exited within its shutdown delay (30 s by default, less than the
       desk timeout), so close() may never run: waiting requests are killed instead.
In every case a refund is made only by the request that received an explicit approval, right after it. A request
that is timed out, refused by close() or killed never makes a refund.
"""
from __future__ import annotations

import hashlib
import hmac
import logging
import re
import secrets
import threading
import time
from collections import OrderedDict, deque
from dataclasses import dataclass, field

log = logging.getLogger("basket_lane.approvals")

APPROVED, REJECTED, EXPIRED, UNAVAILABLE, PENDING = "approved", "rejected", "expired", "unavailable", "pending"
DEFAULT_TIMEOUT, MIN_TIMEOUT, MAX_TIMEOUT = 120.0, 10.0, 150.0   # below the chat page's 180 s request timeout
MAX_PENDING = 20             # each waiting refund holds one server worker thread; the pool has about 40
KEEP_DECIDED = 500           # finished approvals remembered, so a late second decision gets 409 rather than 404
MIN_CODE_LENGTH = 16
MAX_FAILURES, FAILURE_WINDOW = 50, 600.0   # wrong passcodes allowed in total per 10 minutes, before the desk locks
ID_PATTERN = re.compile(r"^APR-[0-9A-F]{12}$")


def timeout_from(value) -> float:
    """BASKET_LANE_APPROVAL_TIMEOUT in seconds, kept between MIN_TIMEOUT and MAX_TIMEOUT (default 120)."""
    try:
        number = float(value)
    except (TypeError, ValueError):
        return DEFAULT_TIMEOUT
    return min(max(number, MIN_TIMEOUT), MAX_TIMEOUT) if number == number else DEFAULT_TIMEOUT


@dataclass
class _Approval:
    id: str
    order_id: str
    amount: float
    reason: str
    customer: str
    requested_at: float           # wall clock, for display
    deadline: float               # monotonic
    status: str = PENDING
    decided: threading.Event = field(default_factory=threading.Event)


class DecisionError(Exception):
    """A decision that cannot be applied: 'unknown' (no such approval) or 'closed' (already decided or expired)."""

    def __init__(self, kind: str, status: str | None = None):
        super().__init__(kind)
        self.kind, self.status = kind, status


class ApprovalDesk:
    """Refund approvals waiting for a person. Thread-safe; kept in memory only."""

    def __init__(self, timeout: float = DEFAULT_TIMEOUT, max_pending: int = MAX_PENDING, clock=time.monotonic,
                 wall_clock=time.time):
        self.timeout, self.max_pending = float(timeout), int(max_pending)
        self._clock, self._wall = clock, wall_clock
        self._pending: dict[str, _Approval] = {}
        self._finished: OrderedDict[str, str] = OrderedDict()   # id -> final status
        self._lock = threading.Lock()
        self._closed = False

    # --- the chat side ---

    def submit(self, request: dict, customer: str) -> str:
        """Put a refund request on the desk and wait for a person. Returns APPROVED only after an explicit approval;
        otherwise REJECTED, EXPIRED or UNAVAILABLE."""
        with self._lock:
            if self._closed or len(self._pending) >= self.max_pending:
                log.warning("approval desk unavailable (%s): refund refused", "closed" if self._closed else "full")
                return UNAVAILABLE
            approval = _Approval(id=self._new_id(), order_id=str(request.get("order_id") or ""),
                                 amount=float(request.get("amount") or 0), reason=str(request.get("reason") or ""),
                                 customer=customer, requested_at=self._wall(),
                                 deadline=self._clock() + self.timeout)
            self._pending[approval.id] = approval
        log.info("approval %s waiting: %s %.2f", approval.id, approval.order_id, approval.amount)
        approval.decided.wait(self.timeout)
        with self._lock:
            if approval.status == PENDING:            # nobody decided in time: refuse, atomically with decide()
                approval.status = EXPIRED
            self._finish(approval)
            outcome = approval.status
        log.info("approval %s %s", approval.id, outcome)
        return outcome

    # --- the staff side ---

    def pending(self) -> list[dict]:
        """The approvals waiting for a decision, oldest first, for the staff desk."""
        now = self._clock()
        with self._lock:
            items = sorted(self._pending.values(), key=lambda a: a.requested_at)
            return [{"id": a.id, "order_id": a.order_id, "amount": a.amount, "reason": a.reason,
                     "customer": a.customer, "requested_at": a.requested_at,
                     "seconds_left": max(0, round(a.deadline - now))}
                    for a in items if a.status == PENDING and a.deadline > now]

    def decide(self, approval_id: str, approve: bool) -> str:
        """Apply a person's decision. Raises DecisionError('unknown') or DecisionError('closed', status)."""
        with self._lock:
            approval = self._pending.get(approval_id)
            if approval is None:
                if approval_id in self._finished:
                    raise DecisionError("closed", self._finished[approval_id])
                raise DecisionError("unknown")
            if approval.status != PENDING or self._clock() >= approval.deadline:
                raise DecisionError("closed", approval.status if approval.status != PENDING else EXPIRED)
            approval.status = APPROVED if approve is True else REJECTED
            approval.decided.set()
            status = approval.status
        log.info("approval %s decided: %s", approval_id, status)
        return status

    def close(self) -> None:
        """Shutting down: refuse everything still waiting, and take no new requests."""
        with self._lock:
            self._closed = True
            waiting = list(self._pending.values())
            for approval in waiting:
                if approval.status == PENDING:
                    approval.status = UNAVAILABLE
                approval.decided.set()

    # --- internals (call with the lock held) ---

    def _new_id(self) -> str:
        while True:
            approval_id = "APR-" + secrets.token_hex(6).upper()
            if approval_id not in self._pending and approval_id not in self._finished:
                return approval_id

    def _finish(self, approval: _Approval) -> None:
        self._pending.pop(approval.id, None)
        self._finished[approval.id] = approval.status
        while len(self._finished) > KEEP_DECIDED:
            self._finished.popitem(last=False)


class PasscodeGate:
    """Checks the approver passcode in constant time, with one shared limit on wrong attempts.

    There is no per-address limit: behind Render's proxy the server cannot tell visitors apart reliably (the
    connecting address is the proxy's, and X-Forwarded-For can be forged), so a per-address count would either be
    shared by everyone anyway or be easy to dodge. Instead, once max_failures wrong or missing passcodes have been
    seen in total within `window` seconds, every attempt is refused (429) without looking at the code, until old
    failures leave the window. With a random passcode of at least MIN_CODE_LENGTH characters, that rate makes guessing
    hopeless. The cost: someone who deliberately sends max_failures wrong passcodes can lock real staff out for up to
    `window` seconds. That fails closed: waiting refunds are refused, never approved."""

    def __init__(self, code: str, max_failures: int = MAX_FAILURES, window: float = FAILURE_WINDOW,
                 clock=time.monotonic):
        if len(code or "") < MIN_CODE_LENGTH:
            raise ValueError(f"the approver passcode must be at least {MIN_CODE_LENGTH} characters")
        self._digest = hashlib.sha256(code.encode("utf-8")).digest()
        self.max_failures, self.window = max_failures, window
        self._clock = clock
        self._failures: deque = deque()
        self._lock = threading.Lock()

    def check(self, supplied: str | None) -> str:
        """'ok', 'denied' (wrong or missing passcode) or 'locked' (too many failures; the code is not checked)."""
        now = self._clock()
        with self._lock:
            cutoff = now - self.window
            while self._failures and self._failures[0] <= cutoff:
                self._failures.popleft()
            if len(self._failures) >= self.max_failures:
                return "locked"
            given = hashlib.sha256(str(supplied or "").encode("utf-8")).digest()
            if supplied and hmac.compare_digest(given, self._digest):
                return "ok"
            self._failures.append(now)
        log.warning("approval desk: wrong or missing passcode")   # never the supplied value
        return "denied"
