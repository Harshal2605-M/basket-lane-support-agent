"""The staff approval desk (api/approvals.py) and its web wiring (BASKET_LANE_APPROVAL=web in api/main.py).

A refund is made only after a person explicitly approves it; a timeout, a full or closed desk, a restart or an error
refuses it. Decisions are applied once. The passcode is checked in constant time, rate limited, and never appears in
responses or logs. Offline: the model is mocked and the network is blocked."""
import logging
import threading
import time

import pytest

fastapi = pytest.importorskip("fastapi")
pytest.importorskip("httpx")
try:
    fastapi.FastAPI()
except TypeError:   # as in tests/test_api.py: an old FastAPI next to Starlette 1.x cannot build any app
    pytest.skip("the installed FastAPI and Starlette don't work together: use the venv with requirements-web.txt",
                allow_module_level=True)
from fastapi.testclient import TestClient  # noqa: E402

from api import approvals, main  # noqa: E402
from support import nlu, refund_flow  # noqa: E402

ME = "meera.joshi@example.com"
POLICY = {"store": "Basket Lane", "today": "2026-09-10", "currency": "INR", "refund_days": 10, "manager_limit": 2000}
CODE = "correct-horse-battery-42"
HEADERS = {main.APPROVER_HEADER: CODE}


def _order(order_id, paid, delivered="2026-09-06", status="delivered"):
    return {"order_id": order_id, "customer_email": ME, "customer_name": "Meera Joshi", "city": "Pune",
            "items": [{"name": "Steel bottle", "qty": 1, "price": paid}], "amount_paid": paid, "status": status,
            "order_date": "2026-08-25", "delivered_date": delivered, "courier": "Swift Couriers", "eta": None,
            "note": "", "tracking": [{"date": "2026-08-25", "event": "Order placed"}]}


ORDERS = [_order("BL-30002", 900), _order("BL-30006", 700)]


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    monkeypatch.setattr(nlu, "classify_intent", lambda user_texts: None)
    monkeypatch.setattr("urllib.request.urlopen", lambda *a, **k: pytest.fail("network used"))
    monkeypatch.delenv("BASKET_LANE_APPROVER_CODE", raising=False)
    monkeypatch.delenv("BASKET_LANE_APPROVAL", raising=False)


def web_app(timeout=5.0, **desk_args):
    desk = approvals.ApprovalDesk(timeout=timeout, **desk_args)
    app = main.create_app(ORDERS, POLICY, ME, serve_frontend=False, approval_desk=desk, approver_code=CODE)
    return app, desk, TestClient(app)


def ask_for_refund(client, text="refund BL-30002", history=()):
    """Send a chat turn in a background thread (it waits for the desk). Returns (thread, result holder)."""
    out = {}

    def run():
        out["response"] = client.post("/api/chat", json={"messages": [*history, {"role": "user", "content": text}]})
    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    return thread, out


def wait_for_pending(client, count=1, timeout=5.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        pending = client.get("/api/approvals", headers=HEADERS).json()["pending"]
        if len(pending) >= count:
            return pending
        time.sleep(0.02)
    raise AssertionError("no pending approval appeared")


def finish(thread, out):
    thread.join(10)
    assert not thread.is_alive(), "the chat request is still waiting"
    response = out["response"]
    assert response.status_code == 200, response.text
    return response.json()


def run_desk(desk, request=None, customer=ME):
    out = {}
    thread = threading.Thread(target=lambda: out.setdefault("outcome", desk.submit(
        request or {"order_id": "BL-1", "amount": 100.0, "reason": "in policy"}, customer)), daemon=True)
    thread.start()
    return thread, out


def wait_desk(desk, count=1):
    deadline = time.monotonic() + 5
    while len(desk.pending()) < count:
        assert time.monotonic() < deadline, "nothing reached the desk"
        time.sleep(0.01)
    return desk.pending()


# ---------- ApprovalDesk ----------

@pytest.mark.parametrize("approve, outcome", [(True, approvals.APPROVED), (False, approvals.REJECTED)])
def test_the_person_decides(approve, outcome):
    desk = approvals.ApprovalDesk(timeout=5)
    thread, out = run_desk(desk)
    item = wait_desk(desk)[0]
    assert approvals.ID_PATTERN.match(item["id"])
    assert {k: item[k] for k in ("order_id", "amount", "reason", "customer")} == {
        "order_id": "BL-1", "amount": 100.0, "reason": "in policy", "customer": ME}
    assert 0 < item["seconds_left"] <= 5
    assert desk.decide(item["id"], approve) == outcome
    thread.join(5)
    assert out["outcome"] == outcome and desk.pending() == []


def test_no_decision_in_time_is_refused_and_a_late_decision_is_not_applied():
    desk = approvals.ApprovalDesk(timeout=0.2)
    thread, out = run_desk(desk)
    approval_id = wait_desk(desk)[0]["id"]
    thread.join(5)
    assert out["outcome"] == approvals.EXPIRED
    with pytest.raises(approvals.DecisionError) as e:
        desk.decide(approval_id, True)
    assert (e.value.kind, e.value.status) == ("closed", approvals.EXPIRED)


def test_a_decision_after_the_deadline_but_before_the_waiter_wakes_is_refused():
    now = [0.0]
    desk = approvals.ApprovalDesk(timeout=5, clock=lambda: now[0])
    thread, out = run_desk(desk)
    approval_id = wait_desk(desk)[0]["id"]
    now[0] = 5.0                                  # the deadline has passed on the desk's clock
    assert desk.pending() == []
    with pytest.raises(approvals.DecisionError) as e:
        desk.decide(approval_id, True)
    assert e.value.status == approvals.EXPIRED
    desk.close()
    thread.join(5)
    assert out["outcome"] != approvals.APPROVED


def test_a_second_decision_is_refused():
    desk = approvals.ApprovalDesk(timeout=5)
    thread, out = run_desk(desk)
    approval_id = wait_desk(desk)[0]["id"]
    assert desk.decide(approval_id, False) == approvals.REJECTED
    thread.join(5)
    for approve in (True, False):
        with pytest.raises(approvals.DecisionError) as e:
            desk.decide(approval_id, approve)
        assert (e.value.kind, e.value.status) == ("closed", approvals.REJECTED)
    assert out["outcome"] == approvals.REJECTED


def test_concurrent_decisions_exactly_one_wins():
    desk = approvals.ApprovalDesk(timeout=5)
    thread, out = run_desk(desk)
    approval_id = wait_desk(desk)[0]["id"]
    start, results = threading.Barrier(16), []

    def decide(i):
        start.wait()
        try:
            results.append(desk.decide(approval_id, i % 2 == 0))
        except approvals.DecisionError:
            results.append("refused")
    workers = [threading.Thread(target=decide, args=(i,)) for i in range(16)]
    for w in workers:
        w.start()
    for w in workers:
        w.join(5)
    thread.join(5)
    winners = [r for r in results if r != "refused"]
    assert len(winners) == 1 and results.count("refused") == 15
    assert out["outcome"] == winners[0]


def test_unknown_ids_are_reported_as_unknown():
    with pytest.raises(approvals.DecisionError) as e:
        approvals.ApprovalDesk().decide("APR-000000000000", True)
    assert e.value.kind == "unknown"


def test_a_full_desk_refuses_instead_of_waiting():
    desk = approvals.ApprovalDesk(timeout=5, max_pending=1)
    thread, out = run_desk(desk)
    wait_desk(desk)
    started = time.monotonic()
    assert desk.submit({"order_id": "BL-2", "amount": 1.0}, ME) == approvals.UNAVAILABLE
    assert time.monotonic() - started < 1
    desk.close()
    thread.join(5)


def test_closing_the_desk_refuses_everything_waiting_and_everything_new():
    desk = approvals.ApprovalDesk(timeout=30)
    first, out1 = run_desk(desk)
    second, out2 = run_desk(desk, {"order_id": "BL-2", "amount": 5.0})
    wait_desk(desk, 2)
    desk.close()
    first.join(5), second.join(5)
    assert out1["outcome"] == out2["outcome"] == approvals.UNAVAILABLE
    assert desk.submit({"order_id": "BL-3", "amount": 1.0}, ME) == approvals.UNAVAILABLE


@pytest.mark.parametrize("value, expected", [(None, 120.0), ("abc", 120.0), ("nan", 120.0), ("1", 10.0),
                                             ("60", 60.0), ("9999", 150.0)])
def test_timeout_setting_is_bounded(value, expected):
    assert approvals.timeout_from(value) == expected


# ---------- PasscodeGate ----------

def test_the_default_limits():
    assert (approvals.MAX_FAILURES, approvals.FAILURE_WINDOW, approvals.MIN_CODE_LENGTH) == (50, 600.0, 16)
    gate = approvals.PasscodeGate(CODE)
    assert (gate.max_failures, gate.window) == (50, 600.0)


def test_right_wrong_and_missing_passcodes():
    gate = approvals.PasscodeGate(CODE)
    assert gate.check(CODE) == "ok"
    assert [gate.check(g) for g in ("wrong", "", None, CODE.upper(), CODE + " ", CODE[:-1])] == ["denied"] * 6
    assert gate.check(CODE) == "ok"                     # right passcodes are never counted


def test_lockout_boundary_is_shared_by_everyone():
    """49 failures: still open. The 50th is refused as wrong (not locked); from then on every attempt is locked,
    even with the right passcode. There is no per-address count, so no one can dodge or avoid it."""
    now = [0.0]
    gate = approvals.PasscodeGate(CODE, clock=lambda: now[0])
    assert [gate.check(f"guess-{i}") for i in range(49)] == ["denied"] * 49
    assert gate.check(CODE) == "ok"                     # 49 failures: the desk still opens
    assert gate.check("guess-49") == "denied"           # the 50th failure is counted
    assert gate.check(CODE) == "locked"                 # 50 failures: locked, the code is not even checked
    assert gate.check("guess-50") == "locked"           # locked attempts are not counted again


def test_lockout_expires_as_failures_leave_the_window():
    now = [0.0]
    gate = approvals.PasscodeGate(CODE, clock=lambda: now[0])
    gate.check("early")                                 # 1 failure at t=0
    now[0] = 100.0
    for _ in range(49):                                 # 49 more at t=100: 50 in the window
        gate.check("later")
    assert gate.check(CODE) == "locked"
    now[0] = 599.9                                      # all 50 still within 600 s
    assert gate.check(CODE) == "locked"
    now[0] = 600.0                                      # the t=0 failure leaves the window: 49 left
    assert gate.check(CODE) == "ok"
    assert gate.check("again") == "denied"              # the 50th again
    assert gate.check(CODE) == "locked"
    now[0] = 700.0                                      # every failure from t=100 has left the window
    assert gate.check(CODE) == "ok"


@pytest.mark.parametrize("code", ["", "short", "x" * (approvals.MIN_CODE_LENGTH - 1)])
def test_short_passcodes_are_refused(code):
    with pytest.raises(ValueError):
        approvals.PasscodeGate(code)


def test_a_sixteen_character_passcode_is_accepted():
    assert approvals.PasscodeGate("x" * approvals.MIN_CODE_LENGTH).check("x" * 16) == "ok"


# ---------- the web app ----------

def test_web_mode_needs_a_passcode_and_never_echoes_it(monkeypatch):
    monkeypatch.setenv("BASKET_LANE_APPROVAL", "web")
    with pytest.raises(RuntimeError) as e:
        main.create_app(ORDERS, POLICY, ME)
    monkeypatch.setenv("BASKET_LANE_APPROVER_CODE", "fifteen-chars-1")         # one short of 16
    with pytest.raises(RuntimeError) as e2:
        main.create_app(ORDERS, POLICY, ME)
    assert "BASKET_LANE_APPROVER_CODE" in str(e.value) and "16 characters" in str(e.value)
    assert "fifteen-chars-1" not in str(e2.value)
    monkeypatch.setenv("BASKET_LANE_APPROVER_CODE", CODE)
    app = main.create_app(ORDERS, POLICY, ME, serve_frontend=False)
    assert app.state.approval_desk.timeout == approvals.DEFAULT_TIMEOUT


def test_web_mode_reads_the_timeout_setting(monkeypatch):
    monkeypatch.setenv("BASKET_LANE_APPROVAL", "web")
    monkeypatch.setenv("BASKET_LANE_APPROVER_CODE", CODE)
    monkeypatch.setenv("BASKET_LANE_APPROVAL_TIMEOUT", "45")
    assert main.create_app(ORDERS, POLICY, ME, serve_frontend=False).state.approval_desk.timeout == 45.0


@pytest.mark.parametrize("mode", ["reject", "console"])
def test_desk_endpoints_do_not_exist_in_other_modes(monkeypatch, mode):
    monkeypatch.setenv("BASKET_LANE_APPROVAL", mode)
    client = TestClient(main.create_app(ORDERS, POLICY, ME, serve_frontend=False))
    assert client.get("/api/approvals", headers=HEADERS).status_code == 404
    assert client.post("/api/approvals/APR-000000000000", json={"decision": "approve"},
                       headers=HEADERS).status_code == 404


def test_approved_by_a_person_the_refund_is_made():
    app, desk, client = web_app()
    thread, out = ask_for_refund(client)
    item = wait_for_pending(client)[0]
    assert (item["order_id"], item["amount"], item["customer"]) == ("BL-30002", 900.0, ME)
    response = client.post(f"/api/approvals/{item['id']}", json={"decision": "approve"}, headers=HEADERS)
    assert response.status_code == 200 and response.json() == {"id": item["id"], "status": "approved"}
    body = finish(thread, out)
    assert body["reply"].startswith("Your refund of ₹900 for order BL-30002 has been approved and processed")
    card = body["cards"][0]
    assert (card["type"], card["status"], card["amount"]) == ("refund", "processed", 900.0)
    assert app.state.ledger.reference_details(card["reference"])["amount"] == 900.0
    assert client.get("/api/approvals", headers=HEADERS).json()["pending"] == []


def test_rejected_by_a_person_the_agent_wording_is_kept():
    app, desk, client = web_app()
    thread, out = ask_for_refund(client)
    item = wait_for_pending(client)[0]
    assert client.post(f"/api/approvals/{item['id']}", json={"decision": "reject"},
                       headers=HEADERS).json()["status"] == "rejected"
    body = finish(thread, out)
    assert body["reply"] == refund_flow.NOT_APPROVED.format(amount="₹900", order_id="BL-30002")
    assert [(c["type"], c["status"]) for c in body["cards"]] == [("refund", "not_approved")]
    assert app.state.ledger.history() == []


def test_nobody_decides_in_time_the_customer_is_told_so():
    app, desk, client = web_app(timeout=0.3)
    thread, out = ask_for_refund(client)
    body = finish(thread, out)
    assert body["reply"] == main.NOT_REVIEWED_IN_TIME.format(amount="₹900", order_id="BL-30002")
    assert "it was not approved" not in body["reply"]
    assert [c["status"] for c in body["cards"]] == ["not_approved"] and app.state.ledger.history() == []


@pytest.mark.parametrize("text", ["refund BL-30009", "refund Rs 2500 for BL-30009", "I want Rs 2100 back for BL-30009"])
def test_a_refund_over_the_manager_limit_never_reaches_the_desk(monkeypatch, text):
    """Over manager_limit (Rs 2,000) the agent hands off to a person, exactly as in the default mode: the request is
    never put on the desk, so there is nothing a member of staff could approve through the web endpoint."""
    big = [*ORDERS, _order("BL-30009", 2500)]
    desk = approvals.ApprovalDesk(timeout=5)
    submitted = []
    real_submit = desk.submit
    monkeypatch.setattr(desk, "submit", lambda request, customer: submitted.append(request) or real_submit(
        request, customer))
    app = main.create_app(big, POLICY, ME, serve_frontend=False, approval_desk=desk, approver_code=CODE)
    client = TestClient(app)
    seen_on_desk = []
    stop = threading.Event()

    def watch():   # staff polling the desk the whole time the chat request runs
        while not stop.is_set():
            seen_on_desk.extend(client.get("/api/approvals", headers=HEADERS).json()["pending"])
            time.sleep(0.01)
    watcher = threading.Thread(target=watch, daemon=True)
    watcher.start()
    try:
        response = client.post("/api/chat", json={"messages": [{"role": "user", "content": text}]})
    finally:
        stop.set()
        watcher.join(5)
    assert response.status_code == 200
    body = response.json()

    monkeypatch.setenv("BASKET_LANE_APPROVAL", "reject")   # the default mode: the existing human-handoff behaviour
    default = TestClient(main.create_app(big, POLICY, ME, serve_frontend=False)).post(
        "/api/chat", json={"messages": [{"role": "user", "content": text}]}).json()
    assert body == default
    assert body["reply"].startswith("This refund requires additional approval. I've passed this to our support team")
    assert [c["type"] for c in body["cards"]] == ["handoff"]

    assert submitted == [] and seen_on_desk == []
    assert client.get("/api/approvals", headers=HEADERS).json()["pending"] == []
    for approval_id in ("APR-000000000000", "APR-FFFFFFFFFFFF"):   # nothing to approve: any id is unknown
        assert client.post(f"/api/approvals/{approval_id}", json={"decision": "approve"},
                           headers=HEADERS).status_code == 404
    assert app.state.ledger.history() == []


def test_reject_mode_does_not_claim_anyone_was_asked(monkeypatch):
    monkeypatch.setenv("BASKET_LANE_APPROVAL", "reject")
    client = TestClient(main.create_app(ORDERS, POLICY, ME, serve_frontend=False))
    body = client.post("/api/chat", json={"messages": [{"role": "user", "content": "refund BL-30002"}]}).json()
    assert body["reply"] == main.NO_REVIEWER.format(amount="₹900", order_id="BL-30002")
    assert "I asked our team" not in body["reply"]


@pytest.mark.parametrize("wording", [main.NOT_REVIEWED_IN_TIME, main.NO_REVIEWER])
def test_web_wording_in_the_history_reads_to_the_agent_as_its_own(monkeypatch, wording):
    """A follow-up after a web-only decline behaves exactly as after the agent's own NOT_APPROVED sentence."""
    monkeypatch.setenv("BASKET_LANE_APPROVAL", "reject")
    client = TestClient(main.create_app(ORDERS, POLICY, ME, serve_frontend=False))

    def follow_up(said):
        history = [{"role": "user", "content": "refund BL-30002"}, {"role": "assistant", "content": said},
                   {"role": "user", "content": "ok thanks"}]
        return client.post("/api/chat", json={"messages": history}).json()

    web = follow_up(wording.format(amount="₹900", order_id="BL-30002"))
    agent = follow_up(refund_flow.NOT_APPROVED.format(amount="₹900", order_id="BL-30002"))
    assert web == agent and web["reply"] == refund_flow.ANYTHING_ELSE


def test_the_same_order_cannot_wait_twice_and_is_refunded_once():
    app, desk, client = web_app()
    first, out1 = ask_for_refund(client)
    item = wait_for_pending(client)[0]
    second = client.post("/api/chat", json={"messages": [{"role": "user", "content": "refund BL-30002"}]}).json()
    assert second["reply"] == main.APPROVAL_PENDING.format(order_id="BL-30002")
    assert len(client.get("/api/approvals", headers=HEADERS).json()["pending"]) == 1
    client.post(f"/api/approvals/{item['id']}", json={"decision": "approve"}, headers=HEADERS)
    finish(first, out1)
    again = client.post("/api/chat", json={"messages": [{"role": "user", "content": "refund BL-30002"}]}).json()
    assert "already been refunded" in again["reply"] or "fully refunded" in again["reply"].lower()
    assert [r["order_id"] for r in app.state.ledger.history()] == ["BL-30002"]


def test_two_orders_wait_and_are_decided_independently():
    app, desk, client = web_app()
    a, out_a = ask_for_refund(client, "refund BL-30002")
    b, out_b = ask_for_refund(client, "refund BL-30006")
    pending = {p["order_id"]: p["id"] for p in wait_for_pending(client, 2)}
    client.post(f"/api/approvals/{pending['BL-30006']}", json={"decision": "approve"}, headers=HEADERS)
    client.post(f"/api/approvals/{pending['BL-30002']}", json={"decision": "reject"}, headers=HEADERS)
    assert finish(a, out_a)["cards"][0]["status"] == "not_approved"
    assert finish(b, out_b)["cards"][0]["status"] == "processed"
    assert [r["order_id"] for r in app.state.ledger.history()] == ["BL-30006"]


def test_duplicate_and_concurrent_decisions_through_the_api():
    app, desk, client = web_app()
    thread, out = ask_for_refund(client)
    approval_id = wait_for_pending(client)[0]["id"]
    start, codes = threading.Barrier(8), []

    def decide(i):
        start.wait()
        codes.append(client.post(f"/api/approvals/{approval_id}", headers=HEADERS,
                                 json={"decision": "approve" if i % 2 else "reject"}).status_code)
    workers = [threading.Thread(target=decide, args=(i,)) for i in range(8)]
    for w in workers:
        w.start()
    for w in workers:
        w.join(10)
    assert sorted(codes) == [200] + [409] * 7
    body = finish(thread, out)
    again = client.post(f"/api/approvals/{approval_id}", json={"decision": "approve"}, headers=HEADERS)
    assert again.status_code == 409
    issued = len(app.state.ledger.history())
    assert issued == (1 if body["cards"][0]["status"] == "processed" else 0) and issued <= 1


@pytest.mark.parametrize("approval_id, status", [("APR-000000000000", 404), ("not-an-id", 404),
                                                 ("APR-000000000000%20OR%201=1", 404)])
def test_unknown_or_malformed_ids(approval_id, status):
    app, desk, client = web_app()
    assert client.post(f"/api/approvals/{approval_id}", json={"decision": "approve"},
                       headers=HEADERS).status_code == status


@pytest.mark.parametrize("body", [{}, {"decision": "yes"}, {"decision": "APPROVE"}, {"decision": True},
                                  {"decision": "approve", "extra": 1}])
def test_only_an_explicit_decision_is_accepted(body):
    app, desk, client = web_app()
    thread, out = ask_for_refund(client)
    approval_id = wait_for_pending(client)[0]["id"]
    assert client.post(f"/api/approvals/{approval_id}", json=body, headers=HEADERS).status_code == 422
    assert client.get("/api/approvals", headers=HEADERS).json()["pending"][0]["id"] == approval_id
    desk.close()
    assert finish(thread, out)["cards"][0]["status"] == "not_approved"


def test_wrong_or_missing_passcode_is_refused_then_the_shared_lockout_starts(caplog):
    caplog.set_level(logging.DEBUG)
    app, desk, client = web_app()
    assert client.get("/api/approvals").status_code == 401                  # missing: counted as wrong
    for i in range(48):
        response = client.get("/api/approvals", headers={main.APPROVER_HEADER: f"wrong-passcode-{i}"})
        assert response.status_code == 401 and response.json() == {"detail": "Wrong passcode."}
    assert client.get("/api/approvals", headers=HEADERS).status_code == 200  # 49 failures: staff still get in
    assert client.get("/api/approvals", headers={main.APPROVER_HEADER: "wrong-passcode-x"}).status_code == 401
    locked = client.get("/api/approvals", headers=HEADERS)                   # 50 failures: locked for everyone
    assert locked.status_code == 429 and locked.headers["cache-control"] == "no-store"
    forged = {**HEADERS, "X-Forwarded-For": "203.0.113.9"}                   # another "address" changes nothing
    assert client.get("/api/approvals", headers=forged).status_code == 429
    assert client.post("/api/approvals/APR-000000000000", json={"decision": "approve"},
                       headers=HEADERS).status_code == 429
    assert CODE not in caplog.text and "wrong-passcode" not in caplog.text


def test_a_lockout_never_approves_a_waiting_refund():
    """While the desk is locked, a waiting refund cannot be decided and is refused when its time runs out."""
    app, desk, client = web_app(timeout=0.5)
    thread, out = ask_for_refund(client)
    wait_for_pending(client)
    for i in range(50):
        client.get("/api/approvals", headers={main.APPROVER_HEADER: f"wrong-{i}"})
    assert client.get("/api/approvals", headers=HEADERS).status_code == 429
    body = finish(thread, out)
    assert body["reply"] == main.NOT_REVIEWED_IN_TIME.format(amount="₹900", order_id="BL-30002")
    assert app.state.ledger.history() == []


def test_desk_responses_are_not_cached_and_never_contain_the_passcode(caplog):
    caplog.set_level(logging.DEBUG)
    app, desk, client = web_app()
    thread, out = ask_for_refund(client)
    listing = client.get("/api/approvals", headers=HEADERS)
    pending = wait_for_pending(client)
    decided = client.post(f"/api/approvals/{pending[0]['id']}", json={"decision": "approve"}, headers=HEADERS)
    chat = finish(thread, out)
    for response in (listing, decided):
        assert response.headers["cache-control"] == "no-store" and CODE not in response.text
    assert CODE not in str(chat) and CODE not in caplog.text


def test_server_restart_forgets_pending_approvals_and_refunds_nothing():
    """A restart is a new app: the old desk's waiting request is refused (shutdown closes it) and its id is unknown."""
    old_app, old_desk, old_client = web_app(timeout=30)
    thread, out = ask_for_refund(old_client)
    approval_id = wait_for_pending(old_client)[0]["id"]
    old_desk.close()                                   # what shutdown does
    body = finish(thread, out)
    assert body["reply"] == main.NO_REVIEWER.format(amount="₹900", order_id="BL-30002")
    assert old_app.state.ledger.history() == []
    new_app, new_desk, new_client = web_app()
    assert new_client.get("/api/approvals", headers=HEADERS).json()["pending"] == []
    assert new_client.post(f"/api/approvals/{approval_id}", json={"decision": "approve"},
                           headers=HEADERS).status_code == 404


def test_shutdown_closes_the_desk():
    app, desk, _ = web_app()
    with TestClient(app):
        pass
    assert desk.submit({"order_id": "BL-30002", "amount": 900.0}, ME) == approvals.UNAVAILABLE


def test_an_approver_error_refuses_the_refund(monkeypatch):
    app, desk, client = web_app()
    monkeypatch.setattr(desk, "submit", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("desk broke")))
    body = client.post("/api/chat", json={"messages": [{"role": "user", "content": "refund BL-30002"}]}).json()
    assert body["reply"] == main.NO_REVIEWER.format(amount="₹900", order_id="BL-30002")
    assert app.state.ledger.history() == []


@pytest.mark.parametrize("answer", [1, "yes", "APPROVED", "approve", object(), None])
def test_only_true_or_approved_counts_as_yes(answer):
    app = main.create_app(ORDERS, POLICY, ME, decide=lambda request: answer, serve_frontend=False)
    body = TestClient(app).post("/api/chat", json={"messages": [{"role": "user", "content": "refund BL-30002"}]}).json()
    assert body["cards"][0]["status"] == "not_approved" and app.state.ledger.history() == []
