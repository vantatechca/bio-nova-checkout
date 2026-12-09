"""Payment-method discounts: a configurable percent off the subtotal for a given payment method
(e.g. steering customers towards Zelle/Cash App/crypto), plus the zelle/cashapp/crypto gateways
themselves, which previously had no GATEWAYS entry and so could never complete an order."""

from tests.helpers import CART

BANK_METHOD = {"id": "bank", "label": "Bank transfer", "type": "offline", "instructions": "", "enabled": True}
ZELLE_10_OFF = {
    "id": "zelle", "label": "Zelle", "type": "zelle", "instructions": "", "enabled": True,
    "zelleEmail": "pay@shop.test", "discountPercent": 10,
}
CASHAPP_METHOD = {
    "id": "cashapp", "label": "Cash App", "type": "cashapp", "instructions": "", "enabled": True,
    "cashappTag": "$shop",
}
CRYPTO_METHOD = {
    "id": "crypto", "label": "Crypto", "type": "crypto", "instructions": "", "enabled": True,
    "cryptoSymbol": "USDT", "cryptoNetwork": "TRON (TRC-20)", "cryptoWallet": "T123",
}


class TestGatewaysExistForAlternatePaymentMethods:
    """Regression test: zelle/cashapp/crypto types used to be missing from GATEWAYS and raised a KeyError."""

    def test_cashapp_order_completes(self, h):
        h.configure(paymentMethods=[BANK_METHOD, CASHAPP_METHOD])
        session = h.create_session()
        r = h.complete(session["id"], "cashapp")
        assert r.status_code == 200, r.text
        assert r.json()["payment_status"] == "pending"

    def test_crypto_order_completes(self, h):
        h.configure(paymentMethods=[BANK_METHOD, CRYPTO_METHOD])
        session = h.create_session()
        r = h.complete(session["id"], "crypto")
        assert r.status_code == 200, r.text
        assert r.json()["payment_status"] == "pending"


class TestPaymentMethodDiscount:
    def test_discount_is_taken_off_the_subtotal_only(self, h):
        h.configure(shippingFlat=500, taxRatePercent=10, paymentMethods=[BANK_METHOD, ZELLE_10_OFF])
        session = h.create_session()  # subtotal 5000, shipping 500, tax 500 (10% of subtotal only) -> total 6000
        assert session["total"] == 6000
        r = h.complete(session["id"], "zelle")
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["discount"] == 500  # 10% of the 5000 subtotal, not of shipping/tax
        assert body["total"] == 5500  # 6000 - 500

    def test_discount_is_persisted_on_the_order_and_shown_to_the_store(self, h):
        h.configure(paymentMethods=[BANK_METHOD, ZELLE_10_OFF])
        session = h.create_session()
        order_number = h.complete(session["id"], "zelle").json()["order_number"]
        order = h.order(order_number)
        assert order["discount"] == 500
        assert order["total"] == session["total"] - 500

    def test_no_discount_configured_means_full_price(self, h):
        h.configure(paymentMethods=[BANK_METHOD])
        session = h.create_session()
        body = h.complete(session["id"], "bank").json()
        assert body["discount"] == 0
        assert body["total"] == session["total"]

    def test_public_view_exposes_discount_percent(self, h):
        h.configure(paymentMethods=[BANK_METHOD, ZELLE_10_OFF])
        session = h.create_session()
        view = h.client.get(f"/api/public/sessions/{session['id']}").json()
        zelle = next(m for m in view["paymentMethods"] if m["id"] == "zelle")
        bank = next(m for m in view["paymentMethods"] if m["id"] == "bank")
        assert zelle["discount_percent"] == 10
        assert bank["discount_percent"] == 0

    def test_card_is_charged_the_discounted_amount(self, h, client_api):
        card_10_off = {
            "id": "card", "label": "Credit card", "type": "card", "instructions": "", "enabled": True,
            "discountPercent": 10,
        }
        h.configure(cardProvider="mock", cardPublicKey="pk_test_123", clientApiUrl=client_api.url,
                    paymentMethods=[card_10_off, BANK_METHOD])
        client_api.secret = h.client.get("/api/admin/settings", headers=h.admin).json()["clientApiSecret"]
        session = h.create_session(items=CART)  # subtotal 5000, no shipping/tax configured
        r = h.complete(session["id"], "card", card_token="tok_mock_4242")
        assert r.status_code == 200, r.text
        assert r.json()["total"] == 4500  # 5000 - 10%
        assert client_api.charge_requests[0]["body"]["amount"] == 4500
