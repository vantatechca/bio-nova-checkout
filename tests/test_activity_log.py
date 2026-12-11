"""The admin activity log: a permanent record of destructive/sensitive admin actions."""

from app.config import get_settings

PASSWORD = "test-activity-log-delete-password"


def latest(h):
    return h.client.get("/api/admin/activity", headers=h.admin).json()["data"]


class TestOrderActions:
    def test_deleting_an_order_is_logged_even_though_the_order_itself_is_gone(self, h, monkeypatch):
        monkeypatch.setattr(get_settings(), "order_delete_password", PASSWORD)
        order = h.place_order("bank")
        h.client.request(
            "DELETE", f"/api/admin/orders/{order['number']}", headers=h.admin, json={"password": PASSWORD}
        )
        entries = latest(h)
        assert any(e["action"] == "order.deleted" and e["target"] == f"#{order['number']}" for e in entries)

    def test_marking_an_order_paid_is_logged_with_what_changed(self, h):
        order = h.place_order("bank")
        r = h.client.patch(
            f"/api/admin/orders/{order['number']}", headers=h.admin, json={"payment_status": "paid"}
        )
        assert r.status_code == 200
        entries = latest(h)
        entry = next(e for e in entries if e["action"] == "order.updated")
        assert entry["target"] == f"#{order['number']}"
        assert "Payment" in entry["detail"]

    def test_an_update_with_no_actual_change_logs_nothing(self, h):
        order = h.place_order("bank")
        h.client.patch(f"/api/admin/orders/{order['number']}", headers=h.admin, json={})
        assert latest(h) == []


class TestSettingsActions:
    def test_saving_settings_is_logged(self, h):
        current = h.client.get("/api/admin/settings", headers=h.admin).json()
        body = {"storeName": current["storeName"], "currency": current["currency"]}
        r = h.client.put("/api/admin/settings", headers=h.admin, json=body)
        assert r.status_code == 200
        assert any(e["action"] == "settings.updated" for e in latest(h))

    def test_rotating_the_webhook_secret_is_logged(self, h):
        r = h.client.post("/api/admin/settings/rotate-webhook-secret", headers=h.admin)
        assert r.status_code == 200
        entry = next(e for e in latest(h) if e["action"] == "secret.rotated")
        assert entry["target"] == "webhook_secret"

    def test_rotating_the_api_key_is_logged(self, h):
        h.client.post("/api/admin/settings/rotate-key", headers=h.admin)
        entry = next(e for e in latest(h) if e["action"] == "secret.rotated")
        assert entry["target"] == "api_key"


class TestActivityFeed:
    def test_newest_entries_come_first(self, h):
        h.client.post("/api/admin/settings/rotate-key", headers=h.admin)
        h.client.post("/api/admin/settings/rotate-webhook-secret", headers=h.admin)
        entries = latest(h)
        assert len(entries) >= 2
        assert entries[0]["created_at"] >= entries[1]["created_at"]

    def test_every_entry_carries_the_caller_s_ip(self, h):
        h.client.post("/api/admin/settings/rotate-key", headers=h.admin)
        entry = latest(h)[0]
        assert entry["ip"]
