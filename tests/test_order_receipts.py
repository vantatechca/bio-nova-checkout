"""Customer-submitted payment receipts (Zelle/Cash App/crypto evidence) and the admin's ability to see them."""

BANK_METHOD = {"id": "bank", "label": "Bank transfer", "type": "offline", "instructions": "", "enabled": True}
ZELLE_METHOD = {
    "id": "zelle", "label": "Zelle", "type": "zelle", "instructions": "", "enabled": True,
    "zelleEmail": "pay@shop.test",
}


def submit_receipt(h, session_id, **overrides):
    files = overrides.pop("files", {"file": ("receipt.png", b"fake-png-bytes", "image/png")})
    data = {"bank_ref": overrides.pop("bank_ref", "")}
    return h.client.post(f"/api/public/sessions/{session_id}/payment-receipt", data=data, files=files)


class TestSubmittingAReceipt:
    def test_a_receipt_with_no_order_yet_is_rejected(self, h):
        session = h.create_session()
        r = submit_receipt(h, session["id"])
        assert r.status_code == 400

    def test_file_or_bank_ref_is_required(self, h):
        h.configure(paymentMethods=[ZELLE_METHOD])
        session = h.create_session()
        h.complete(session["id"], "zelle")
        r = h.client.post(f"/api/public/sessions/{session['id']}/payment-receipt", data={"bank_ref": ""}, files={})
        assert r.status_code == 400

    def test_bank_ref_alone_is_accepted(self, h):
        h.configure(paymentMethods=[ZELLE_METHOD])
        session = h.create_session()
        order_number = h.complete(session["id"], "zelle").json()["order_number"]
        r = submit_receipt(h, session["id"], files={}, bank_ref="CONF123")
        assert r.status_code == 204
        order = h.order(order_number)
        assert len(order["receipts"]) == 1
        assert order["receipts"][0]["bank_ref"] == "CONF123"
        assert order["receipts"][0]["file_name"] == ""

    def test_rejects_disallowed_file_types(self, h):
        h.configure(paymentMethods=[ZELLE_METHOD])
        session = h.create_session()
        h.complete(session["id"], "zelle")
        r = submit_receipt(h, session["id"], files={"file": ("virus.exe", b"x", "application/octet-stream")})
        assert r.status_code == 400


class TestAdminReceiptViewer:
    def test_order_detail_lists_submitted_receipts(self, h):
        h.configure(paymentMethods=[ZELLE_METHOD])
        session = h.create_session()
        order_number = h.complete(session["id"], "zelle").json()["order_number"]
        submit_receipt(h, session["id"], bank_ref="REF1")
        order = h.order(order_number)
        assert len(order["receipts"]) == 1
        receipt = order["receipts"][0]
        assert receipt["file_name"] == "receipt.png" and receipt["file_type"] == "image/png"
        assert receipt["file_size"] > 0 and receipt["bank_ref"] == "REF1"

    def test_a_fresh_order_has_no_receipts(self, h):
        order = h.place_order("bank")
        assert order["receipts"] == []

    def test_admin_can_download_the_uploaded_file(self, h):
        h.configure(paymentMethods=[ZELLE_METHOD])
        session = h.create_session()
        order_number = h.complete(session["id"], "zelle").json()["order_number"]
        submit_receipt(h, session["id"], files={"file": ("proof.jpg", b"jpeg-bytes-here", "image/jpeg")})
        order = h.order(order_number)
        receipt_id = order["receipts"][0]["id"]
        r = h.client.get(f"/api/admin/orders/{order_number}/receipt/{receipt_id}", headers=h.admin)
        assert r.status_code == 200
        assert r.content == b"jpeg-bytes-here"
        assert r.headers["content-type"] == "image/jpeg"

    def test_downloading_a_receipt_for_a_different_order_is_404(self, h):
        h.configure(paymentMethods=[ZELLE_METHOD, BANK_METHOD])
        session = h.create_session()
        order_number = h.complete(session["id"], "zelle").json()["order_number"]
        submit_receipt(h, session["id"])
        receipt_id = h.order(order_number)["receipts"][0]["id"]
        other_order = h.place_order("bank")["number"]
        r = h.client.get(f"/api/admin/orders/{other_order}/receipt/{receipt_id}", headers=h.admin)
        assert r.status_code == 404
