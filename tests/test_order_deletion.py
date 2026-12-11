"""Permanently deleting an order (and everything tied to it) from the admin -- for clearing out test orders."""

import pytest
from sqlalchemy import text

from app.config import get_settings
from app.database import get_engine

PASSWORD = "test-order-delete-confirmation"


@pytest.fixture(autouse=True)
def _configured(monkeypatch):
    """The real deploy sets this via an env var; tests set it directly so the endpoint isn't disabled."""
    monkeypatch.setattr(get_settings(), "order_delete_password", PASSWORD)


def delete(h, number, password=PASSWORD):
    return h.client.request("DELETE", f"/api/admin/orders/{number}", headers=h.admin, json={"password": password})


class TestDeletingAnOrder:
    def test_delete_is_disabled_when_no_password_is_configured(self, h, monkeypatch):
        monkeypatch.setattr(get_settings(), "order_delete_password", "")
        order = h.place_order("bank")
        assert delete(h, order["number"]).status_code == 400
        assert h.order(order["number"])["number"] == order["number"]

    def test_wrong_password_is_rejected_and_nothing_is_deleted(self, h):
        order = h.place_order("bank")
        r = delete(h, order["number"], password="nope")
        assert r.status_code == 400
        assert h.order(order["number"])["number"] == order["number"]

    def test_missing_password_is_rejected(self, h):
        order = h.place_order("bank")
        r = h.client.request("DELETE", f"/api/admin/orders/{order['number']}", headers=h.admin, json={})
        assert r.status_code == 400
        assert h.order(order["number"])["number"] == order["number"]

    def test_correct_password_deletes_the_order(self, h):
        order = h.place_order("bank")
        r = delete(h, order["number"])
        assert r.status_code == 204
        assert h.client.get(f"/api/admin/orders/{order['number']}", headers=h.admin).status_code == 404

    def test_items_and_history_go_with_it(self, h):
        order = h.place_order("bank")
        assert h.sql("SELECT COUNT(*) FROM order_items WHERE order_number = :n", n=order["number"])[0][0] > 0
        assert h.sql("SELECT COUNT(*) FROM order_events WHERE order_number = :n", n=order["number"])[0][0] > 0
        delete(h, order["number"])
        assert h.sql("SELECT COUNT(*) FROM order_items WHERE order_number = :n", n=order["number"])[0][0] == 0
        assert h.sql("SELECT COUNT(*) FROM order_events WHERE order_number = :n", n=order["number"])[0][0] == 0

    def test_outbox_analytics_and_session_rows_are_cleaned_up_too(self, h):
        order = h.place_order("bank")
        number, session_id = order["number"], order["session_id"]
        store_id = h.client.get("/api/admin/settings", headers=h.admin).json()["storeId"]

        with get_engine().begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO email_log (id, created_at, type, order_number, to_addr, subject, body, status, attempts) "
                    "VALUES (:id, NOW(), 'order', :n, 'a@test.com', 's', 'b', 'queued', 0)"
                ),
                {"id": "em_del_test", "n": number},
            )
            conn.execute(
                text(
                    "INSERT INTO webhook_deliveries "
                    "(id, created_at, event, order_number, url, payload, signature, state, attempts) "
                    "VALUES (:id, NOW(), 'order.created', :n, 'https://x.test', '{}', 'sig', 'pending', 0)"
                ),
                {"id": "wh_del_test", "n": number},
            )
            conn.execute(
                text(
                    "INSERT INTO deep2k_events (id, created_at, session_id, event_type, payload, state) "
                    "VALUES (:id, NOW(), :sid, 'order_submitted', '{}', 'pending')"
                ),
                {"id": "d2k_del_test", "sid": session_id},
            )
            conn.execute(
                text(
                    "INSERT INTO payment_attempts (store_id, session_id, at, outcome) "
                    "VALUES (:store_id, :sid, NOW(), 'succeeded')"
                ),
                {"store_id": store_id, "sid": session_id},
            )
            conn.execute(
                text(
                    "INSERT INTO checkout_events (store_id, session_id, at, step) "
                    "VALUES (:store_id, :sid, NOW(), 'pay_clicked')"
                ),
                {"store_id": store_id, "sid": session_id},
            )
            conn.execute(
                text(
                    "INSERT INTO visits (store_id, at, session_id, visitor, device, referrer) "
                    "VALUES (:store_id, NOW(), :sid, 'v1', 'desktop', '')"
                ),
                {"store_id": store_id, "sid": session_id},
            )

        assert delete(h, number).status_code == 204

        assert h.sql("SELECT COUNT(*) FROM email_log WHERE order_number = :n", n=number)[0][0] == 0
        assert h.sql("SELECT COUNT(*) FROM webhook_deliveries WHERE order_number = :n", n=number)[0][0] == 0
        assert h.sql("SELECT COUNT(*) FROM deep2k_events WHERE session_id = :sid", sid=session_id)[0][0] == 0
        assert h.sql("SELECT COUNT(*) FROM payment_attempts WHERE session_id = :sid", sid=session_id)[0][0] == 0
        assert h.sql("SELECT COUNT(*) FROM checkout_events WHERE session_id = :sid", sid=session_id)[0][0] == 0
        assert h.sql("SELECT COUNT(*) FROM visits WHERE session_id = :sid", sid=session_id)[0][0] == 0
        assert h.sql("SELECT COUNT(*) FROM checkout_sessions WHERE id = :sid", sid=session_id)[0][0] == 0

    def test_unknown_order_is_404(self, h):
        assert delete(h, 999999999).status_code == 404
