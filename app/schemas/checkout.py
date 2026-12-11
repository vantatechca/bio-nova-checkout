"""Payloads for creating checkout sessions (store API) and completing them (customer page)."""

from __future__ import annotations

from datetime import datetime
from urllib.parse import urlparse

from pydantic import BaseModel, ConfigDict, Field, StrictInt, field_validator

from app.schemas.common import Text20, Text40, Text100, Text200, Text300, Text500, Text2000

# Ad-click id query params we recognise, mapped to the network that issued them. Checked in this order;
# the first one present in a query string wins (a URL should never carry more than one anyway).
CLICK_PROVIDERS = {
    "gclid": "google",
    "wbraid": "google",
    "gbraid": "google",
    "ttclid": "tiktok",
    "fbclid": "meta",
}


# ---------------------------------------------------------------- inputs
class LineItemIn(BaseModel):
    name: Text200 = Field(min_length=1)
    unit_amount: StrictInt = Field(ge=0, description="Price per unit in minor units (e.g. cents)")
    quantity: StrictInt = Field(default=1, ge=1, le=999)
    sku: Text100 = ""
    description: Text300 = ""
    image: str = ""
    # The item's original ("compare at" / MSRP) price in minor units, if it has one and is actually discounted.
    # 0 means "no comparison price" -- the checkout page then shows no savings for this item.
    compare_at_amount: StrictInt = Field(default=0, ge=0)

    @field_validator("image")
    @classmethod
    def _http_image_only(cls, v: str) -> str:
        return v.strip() if urlparse(v.strip()).scheme in ("http", "https") else ""


class CustomerIn(BaseModel):
    name: Text200 = ""
    email: Text200 = ""
    phone: Text40 = ""


class AddressIn(BaseModel):
    line1: Text200 = ""
    line2: Text200 = ""
    city: Text100 = ""
    state: Text100 = ""
    postal_code: Text20 = ""
    country: Text100 = ""


class AttributionIn(BaseModel):
    """Where the customer's visit came from. Empty fields are simply not known for that touchpoint."""

    utm_source: Text100 = ""
    utm_medium: Text100 = ""
    utm_campaign: Text200 = ""
    utm_content: Text200 = ""
    utm_term: Text200 = ""
    click_id: Text200 = ""
    click_provider: Text20 = ""


class CreateSessionIn(BaseModel):
    items: list[LineItemIn] = Field(min_length=1, max_length=100)
    currency: str | None = None
    shipping_amount: StrictInt | None = Field(default=None, ge=0)
    tax_amount: StrictInt | None = Field(default=None, ge=0)
    customer: CustomerIn = Field(default_factory=CustomerIn)
    success_url: Text2000
    cancel_url: Text2000 = ""
    external_ref: Text200 = ""  # your store's own cart / order id, echoed back in webhooks
    attribution: AttributionIn = Field(default_factory=AttributionIn)
    metadata: dict = Field(default_factory=dict)

    @field_validator("metadata")
    @classmethod
    def _small_metadata(cls, v: dict) -> dict:
        import json

        if len(json.dumps(v)) > 5000:
            raise ValueError("metadata is too large (max 5000 characters)")
        return v


class CompleteSessionIn(BaseModel):
    customer: CustomerIn = Field(default_factory=CustomerIn)
    shipping_address: AddressIn = Field(default_factory=AddressIn)
    payment_method: str = ""
    card_token: Text500 = ""  # single-use token from the processor's card fields (never the card number)
    deep2k_sid: Text200 = ""  # d2k_sid query param added by Deep2k.checkoutUrl(); stored for paid order postback


# ---------------------------------------------------------------- outputs
class SessionOut(BaseModel):
    """Session as returned to the store (includes the link to send the customer to)."""

    model_config = ConfigDict(from_attributes=True)

    id: str
    status: str
    currency: str
    items: list[dict]
    subtotal: int
    shipping: int
    tax: int
    total: int
    customer: dict
    success_url: str
    cancel_url: str
    external_ref: str
    utm_source: str
    utm_medium: str
    utm_campaign: str
    utm_content: str
    utm_term: str
    click_provider: str
    click_id: str
    first_touch: dict
    deep2k_anonymous_id: str
    deep2k_session_id: str
    landing_path: str
    metadata: dict = Field(validation_alias="meta")
    order_id: str | None
    viewed_at: datetime | None
    created_at: datetime
    expires_at: datetime
    checkout_url: str = ""


class PaymentMethodPublic(BaseModel):
    id: str
    label: str
    type: str  # "offline" | "test" | "card"
    instructions: str
    crypto_network: str = ""  # e.g. "TRON (TRC-20)"; only set for type=="crypto"
    discount_percent: int = 0  # % off the subtotal when paying with this method; 0 = no discount
    # Where to actually send the money -- shown as soon as the method is selected, before the order exists, so
    # the "how to pay" step doesn't have to wait on a round trip. Not secrets: the customer needs them to pay.
    zelle_email: str = ""  # populated when type=="zelle"
    cashapp_tag: str = ""  # populated when type=="cashapp"
    crypto_wallet: str = ""  # populated when type=="crypto"
    crypto_symbol: str = ""  # populated when type=="crypto"


class CardPublic(BaseModel):
    """What the checkout page needs to show the processor's card fields (the key is the *publishable* one)."""

    provider: str
    public_key: str
    form_url: str = ""  # provider "embed": the client-hosted card form to show in an iframe


class NavLinkPublic(BaseModel):
    label: str
    url: str


class PromoPerkPublic(BaseModel):
    label: str
    description: str


class Branding(BaseModel):
    """Storefront look-and-feel details for the checkout page header."""

    logo_url: str
    store_url: str
    nav_links: list[NavLinkPublic]
    notice: str
    promo_badge: str
    promo_banner: str
    promo_perks: list[PromoPerkPublic]
    # Session-replay tagging (see app.services.tracking): blank id/key = that tool is not loaded at all. Neither
    # of these is a secret -- a Clarity project id and a PostHog *project* key are both meant to ship in client JS.
    clarity_project_id: str = ""
    posthog_project_key: str = ""
    posthog_host: str = ""


class PublicSessionOut(BaseModel):
    """What the customer-facing checkout page may see (no secrets)."""

    id: str
    status: str
    store_name: str = Field(serialization_alias="storeName")
    currency: str
    items: list[dict]
    subtotal: int
    shipping: int
    free_shipping_min: int = 0  # subtotal that unlocks free shipping (0 = no promotion)
    tax: int
    total: int
    customer: dict
    cancel_url: str
    success_url: str | None
    order_number: int | None
    payment_instructions: str | None
    payment_status: str | None
    payment_url: str = ""  # redirect card flow, not yet paid: where the customer can go on paying
    payment_methods: list[PaymentMethodPublic] = Field(serialization_alias="paymentMethods")
    card: CardPublic | None = None
    branding: Branding
    # Session-replay custom tags (see app.services.tracking): which store, which campaign, whether an ad click
    # id was present -- the same shape X2's arrivals report uses, so the two can be cross-referenced.
    store_id: int
    utm_campaign: str
    has_click_id: bool
    deep2k_anonymous_id: str


class CompleteSessionOut(BaseModel):
    order_number: int
    payment_status: str
    payment_instructions: str
    success_url: str
    total: int = 0  # the actual amount due, after any payment-method discount
    discount: int = 0  # how much of the subtotal that discount took off; 0 = none applied
    redirect_url: str = ""  # redirect card flow: send the customer to the client's payment page
    payment_method_type: str = ""  # "zelle"/"cashapp" triggers the payment steps UI on the confirmation page
    zelle_email: str = ""  # Zelle payment destination; populated when payment_method_type == "zelle"
    cashapp_tag: str = ""  # Cash App $tag; populated when payment_method_type == "cashapp"
    crypto_wallet: str = ""  # wallet address; populated when payment_method_type == "crypto"
    crypto_symbol: str = ""  # e.g. "USDT"; populated when payment_method_type == "crypto"
    crypto_network: str = ""  # e.g. "TRON (TRC-20)"; populated when payment_method_type == "crypto"
