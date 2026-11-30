"""Checkout-progress reporting to Deep2K: signed server-to-server delivery through the outbox (see docs/deep2k.md)."""

import base64
import hashlib
import hmac
import json


def sign(secret: str, timestamp: str, body: bytes) -> str:
    mac = hmac.new(secret.encode(), timestamp.encode() + b"." + body, hashlib.sha256).digest()
    return base64.b64encode(mac).decode()


class TestReporting:
    def test_nothing_is_queued_without_a_secret_configured(self, h):
        session = h.create_session()
        h.client.post(f"/api/public/sessions/{session['id']}/deep2k-started", params={"handoff_token": "tok_1"})
        assert h.sql("SELECT COUNT(*) FROM deep2k_events")[0][0] == 0

    def test_checkout_started_is_signed_and_carries_the_handoff_token(self, h, deep2k_receiver):
        session = h.create_session()
        h.client.post(
            f"/api/public/sessions/{session['id']}/deep2k-started", params={"handoff_token": "tok_abc"}
        )
        assert h.run_worker() == 1
        req = deep2k_receiver.received[0]
        body = json.loads(req.body)
        assert body["event_type"] == "checkout_started"
        assert body["external_checkout_id"] == session["id"]
        assert body["handoff_token"] == "tok_abc"
        timestamp = req.headers["x-deep2k-timestamp"]
        expected = sign("deep2k-test-secret-at-least-32-characters", timestamp, req.body)
        assert req.headers["x-deep2k-signature"] == expected
        assert h.sql("SELECT state, http_status FROM deep2k_events")[0] == ("delivered", 200)

    def test_checkout_started_counts_at_most_once_per_session(self, h, deep2k_receiver):
        session = h.create_session()
        for _ in range(2):  # e.g. a page reload
            h.client.post(
                f"/api/public/sessions/{session['id']}/deep2k-started", params={"handoff_token": "tok_abc"}
            )
        assert h.sql("SELECT COUNT(*) FROM deep2k_events WHERE event_type = 'checkout_started'")[0][0] == 1

    def test_checkout_id_from_the_response_is_reused_on_later_events_instead_of_the_token(self, h, deep2k_receiver):
        deep2k_receiver.bodies = [{"checkout_id": "d2k_checkout_1"}]
        session = h.create_session()
        h.client.post(
            f"/api/public/sessions/{session['id']}/deep2k-started", params={"handoff_token": "tok_abc"}
        )
        h.run_worker()
        h.client.post(
            f"/api/public/sessions/{session['id']}/deep2k-progress",
            params={"field": "email", "email_present": True},
        )
        h.run_worker()
        bodies = [json.loads(r.body) for r in deep2k_receiver.received]
        assert bodies[1]["checkout_id"] == "d2k_checkout_1"
        assert "handoff_token" not in bodies[1]

    def test_field_progress_reports_the_booleans(self, h, deep2k_receiver):
        session = h.create_session()
        h.client.post(
            f"/api/public/sessions/{session['id']}/deep2k-progress",
            params={
                "field": "email",
                "email_present": True,
                "name_present": True,
                "phone_present": False,
                "address_present": False,
                "city_present": False,
                "postal_present": False,
            },
        )
        h.run_worker()
        body = json.loads(deep2k_receiver.received[0].body)
        assert body["event_type"] == "checkout_field_progress"
        assert body["field_progress"] == {
            "field": "email",
            "email_present": True,
            "phone_present": False,
            "name_present": True,
            "address_present": False,
            "city_present": False,
            "postal_present": False,
        }

    def test_order_submitted_is_reported_when_the_order_is_placed(self, h, deep2k_receiver):
        order = h.place_order("bank")
        h.run_worker()
        events = [json.loads(r.body) for r in deep2k_receiver.received]
        submitted = next(e for e in events if e["event_type"] == "order_submitted")
        assert submitted["external_order_id"] == f"checkout:{order['session_id']}"
        assert submitted["amount"] == order["total"]
        assert submitted["currency"] == order["currency"]
        assert submitted["payment_method"] == order["payment_method"]["id"]

    def test_a_replayed_double_click_does_not_report_order_submitted_twice(self, h, deep2k_receiver):
        session = h.create_session()
        h.complete(session["id"], "bank")
        h.complete(session["id"], "bank")  # idempotent replay: no new order, no new event
        h.run_worker()
        events = [json.loads(r.body) for r in deep2k_receiver.received]
        assert sum(1 for e in events if e["event_type"] == "order_submitted") == 1

    def test_4xx_is_not_retried(self, h, deep2k_receiver):
        deep2k_receiver.statuses = [401]
        session = h.create_session()
        h.client.post(f"/api/public/sessions/{session['id']}/deep2k-started", params={"handoff_token": "tok"})
        h.run_worker()
        state, attempts = h.sql("SELECT state, attempts FROM deep2k_events")[0]
        assert (state, attempts) == ("failed", 1)

    def test_5xx_is_retried_with_an_identical_payload_then_succeeds(self, h, deep2k_receiver):
        deep2k_receiver.statuses = [500, 200]
        session = h.create_session()
        h.client.post(f"/api/public/sessions/{session['id']}/deep2k-started", params={"handoff_token": "tok"})
        h.run_worker()
        assert h.sql("SELECT state, http_status, attempts FROM deep2k_events")[0] == ("pending", 500, 1)
        h.make_everything_due()
        h.run_worker()
        assert h.sql("SELECT state, http_status, attempts FROM deep2k_events")[0] == ("delivered", 200, 2)
        assert deep2k_receiver.received[0].body == deep2k_receiver.received[1].body

    def test_gives_up_after_four_attempts(self, h, deep2k_receiver):
        deep2k_receiver.statuses = [503] * 10
        session = h.create_session()
        h.client.post(f"/api/public/sessions/{session['id']}/deep2k-started", params={"handoff_token": "tok"})
        for _ in range(5):
            h.make_everything_due()
            h.run_worker()
        assert h.sql("SELECT state, attempts FROM deep2k_events")[0] == ("failed", 4)

    def test_an_expired_or_completed_session_is_not_reported(self, h, deep2k_receiver):
        session = h.create_session()
        h.complete(session["id"], "bank")
        h.client.post(f"/api/public/sessions/{session['id']}/deep2k-started", params={"handoff_token": "tok"})
        # only the one order_submitted event from placing the order -- no checkout_started after completion
        assert h.sql("SELECT event_type FROM deep2k_events ORDER BY created_at")[0][0] == "order_submitted"
        assert h.sql("SELECT COUNT(*) FROM deep2k_events")[0][0] == 1
