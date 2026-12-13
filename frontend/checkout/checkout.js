// Customer-facing checkout page. Talks only to the public session API.
import { icon } from '/static/shared/icons.js';
import { loadProvider } from '/static/checkout/card/index.js';
import { countries, regionsFor } from '/static/checkout/regions.js';
import { initTracking } from '/static/checkout/tracking.js';

const app = document.querySelector('#app');
const sessionId = new URLSearchParams(location.search).get('session');
const d2kSid = new URLSearchParams(location.search).get('d2k_sid') || '';
let session = null;

// ---------------------------------------------------------------- checkout-funnel step beacons
const stepsFired = new Set();
function fireStep(name) {
  if (stepsFired.has(name)) return; // at most once per page load; the server also dedupes
  stepsFired.add(name);
  const url = `/api/public/sessions/${encodeURIComponent(sessionId)}/steps?step=${encodeURIComponent(name)}`;
  if (navigator.sendBeacon) navigator.sendBeacon(url);
  else fetch(url, { method: 'POST', keepalive: true }).catch(() => {});
}

// ---------------------------------------------------------------- Deep2K checkout-progress reporting
// The handoff token (if any) lives in the URL fragment Deep2K's beginCheckout() appended before redirecting
// here -- a fragment never reaches a server on its own, so it's read here and handed to our own backend, which
// does the actual (signed, server-to-server) call to Deep2K. Read once, then scrubbed from the visible URL.
function readDeep2kHandoffToken() {
  const hash = location.hash.startsWith('#') ? location.hash.slice(1) : location.hash;
  const token = new URLSearchParams(hash).get('d2k_handoff') || '';
  if (token) history.replaceState(null, '', location.pathname + location.search);
  return token;
}
const deep2kHandoffToken = readDeep2kHandoffToken();

function beacon(url) {
  if (navigator.sendBeacon) navigator.sendBeacon(url);
  else fetch(url, { method: 'POST', keepalive: true }).catch(() => {});
}

function reportDeep2kStarted() {
  beacon(`/api/public/sessions/${encodeURIComponent(sessionId)}/deep2k-started?handoff_token=${encodeURIComponent(deep2kHandoffToken)}`);
}

const PROGRESS_FIELDS = ['name', 'email', 'phone', 'line1', 'city', 'postal_code'];
function reportDeep2kProgress(form, field) {
  const present = (name) => Boolean((form.elements[name]?.value || '').trim());
  const params = new URLSearchParams({
    field,
    email_present: present('email'),
    phone_present: present('phone'),
    name_present: present('name'),
    address_present: present('line1'),
    city_present: present('city'),
    postal_present: present('postal_code'),
  });
  beacon(`/api/public/sessions/${encodeURIComponent(sessionId)}/deep2k-progress?${params}`);
}

const ESCAPES = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' };
const esc = (value) => String(value ?? '').replace(/[&<>"']/g, (c) => ESCAPES[c]);

const money = (minorUnits) => {
  try {
    return new Intl.NumberFormat(undefined, { style: 'currency', currency: session.currency }).format(minorUnits / 100);
  } catch {
    return `${(minorUnits / 100).toFixed(2)} ${session.currency}`;
  }
};
const safeHttpUrl = (url) => {
  try { return /^https?:$/.test(new URL(url).protocol) ? url : null; } catch { return null; }
};
const initial = (text) => (String(text ?? '').trim()[0] || '•').toUpperCase();

// ---------------------------------------------------------------- header (matches the storefront)
function renderHeader() {
  const branding = session?.branding ?? { logo_url: '', store_url: '', nav_links: [], notice: '' };
  const name = session?.storeName ?? 'Checkout';
  const home = safeHttpUrl(branding.store_url) || safeHttpUrl(session?.cancel_url) || '#';
  const logo = safeHttpUrl(branding.logo_url)
    ? `<img src="${esc(branding.logo_url)}" alt="${esc(name)}" referrerpolicy="no-referrer">`
    : `<span class="wordmark">${esc(name)}</span>`;
  const links = branding.nav_links
    .filter((l) => safeHttpUrl(l.url))
    .map((l) => `<a href="${esc(l.url)}">${esc(l.label)}</a>`)
    .join('');

  document.querySelector('#site-header').innerHTML = `
    <div class="header-inner">
      <a class="brand" href="${esc(home)}" aria-label="${esc(name)} home">${logo}</a>
      <nav class="main-nav" aria-label="Store">${links}</nav>
      <div class="header-tools">
        <span class="secure-pill">${icon('lock')}<span class="txt">Secure checkout</span></span>
      </div>
    </div>`;
}

// ---------------------------------------------------------------- shell pieces
function setStepper(current) {
  const steps = [['Details & payment', 1], ['Confirmation', 2]];
  const stepper = document.querySelector('#stepper');
  stepper.hidden = false;
  stepper.innerHTML = steps.map(([label, n], i) => {
    const state = n < current ? 'done' : n === current ? 'current' : '';
    const dot = n < current ? icon('check') : n;
    return `${i ? `<span class="step-line ${n <= current ? 'done' : ''}"></span>` : ''}
      <div class="step ${state}" ${state === 'current' ? 'aria-current="step"' : ''}><span class="dot">${dot}</span><span class="label">${label}</span></div>`;
  }).join('');
}

function showMessage({ iconName = 'clock', title, text }) {
  renderHeader();
  document.querySelector('#stepper').hidden = true;
  app.className = 'layout single';
  app.innerHTML = `<div class="state-card"><div class="state-icon">${icon(iconName)}</div><h2>${esc(title)}</h2><p>${esc(text)}</p></div>`;
}

const noticeHtml = () => (session.branding.notice ? `<div class="notice">${esc(session.branding.notice)}</div>` : '');

// ---------------------------------------------------------------- cart-reservation countdown (cosmetic urgency cue)
let reserveInterval = null;
function startReserveTimer(minutes = 20) {
  clearInterval(reserveInterval);
  let remaining = minutes * 60;
  const tick = () => {
    const node = document.querySelector('[data-role=reserve-time]');
    if (!node) return clearInterval(reserveInterval);
    node.textContent = `${Math.floor(remaining / 60)}:${String(remaining % 60).padStart(2, '0')}`;
    if (remaining <= 0) return clearInterval(reserveInterval);
    remaining -= 1;
  };
  tick();
  reserveInterval = setInterval(tick, 1000);
}

function injectReservePill() {
  const tools = document.querySelector('.header-tools');
  if (!tools || tools.querySelector('[data-role=reserve-timer]')) return;
  const pill = document.createElement('span');
  pill.className = 'reserve-pill';
  pill.dataset.role = 'reserve-timer';
  pill.innerHTML = `${icon('clock')}<span class="txt">Cart reserved for <b data-role="reserve-time">20:00</b></span>`;
  tools.appendChild(pill);
  startReserveTimer();
}

// ---------------------------------------------------------------- boot
async function init() {
  if (!sessionId) {
    return showMessage({ iconName: 'link', title: 'No checkout session', text: 'This link is missing its session. Please return to the store and try again.' });
  }
  const params = new URLSearchParams(location.search);
  params.delete('session');
  params.set('ref', document.referrer || '');
  const response = await fetch(`/api/public/sessions/${encodeURIComponent(sessionId)}?${params}`);
  if (!response.ok) {
    return showMessage({ iconName: 'x-circle', title: 'Checkout not found', text: 'This checkout link is invalid. Please return to the store.' });
  }
  session = await response.json();
  document.title = `Checkout · ${session.storeName}`;
  renderHeader();
  initTracking(session);

  if (session.status === 'expired') {
    return showMessage({ title: 'This checkout has expired', text: 'Please return to the store and start again.' });
  }
  if (session.status === 'complete') {
    showConfirmation(session.order_number, session.success_url, session.payment_instructions, session.payment_status, session.payment_url);
    if (session.payment_status === 'pending' && session.card?.provider === 'redirect') pollUntilPaid();
    return;
  }
  reportDeep2kStarted();
  renderForm();
}

/** After coming back from the client's payment page the order may take a moment to be marked paid: check for ~2 minutes. */
function pollUntilPaid(attempts = 30) {
  if (attempts <= 0) return;
  setTimeout(async () => {
    try {
      const response = await fetch(`/api/public/sessions/${encodeURIComponent(sessionId)}`);
      const latest = response.ok ? await response.json() : null;
      if (latest?.payment_status === 'paid') {
        session = latest;
        return showConfirmation(latest.order_number, latest.success_url, '', 'paid');
      }
    } catch { /* try again */ }
    pollUntilPaid(attempts - 1);
  }, 4000);
}

// ---------------------------------------------------------------- order summary
const isBlackFridayOn = () => Boolean(session.branding.promo_banner);

function itemPriceHtml(item) {
  const compareAt = item.compare_at_amount || 0;
  const msrp = compareAt > item.unit_amount
    ? `<span class="item-msrp num">${money(compareAt * item.quantity)}</span>`
    : '';
  const price = item.unit_amount === 0
    ? '<span class="free">Free</span>'
    : `<span class="item-price num">${money(item.unit_amount * item.quantity)}</span>`;
  return `<div class="item-price-col">${msrp}${price}</div>`;
}

/** Compact banner shown above the Contact section when a promo is on. */
function promoTopHtml() {
  const badge = session.branding.promo_badge;
  const text = session.branding.promo_banner;
  if (!text) return '';
  return `
    <div class="promo-top" role="note" aria-label="Promotion applied">
      ${badge ? `<span class="promo-top-tag">${icon('tag')}${esc(badge)}</span>` : ''}
      <span class="promo-top-text"><strong>${esc(text)}</strong><span class="txt"> already applied</span></span>
      <span class="promo-top-chip">${icon('check')}<span class="txt">No code needed</span></span>
    </div>`;
}

/** Fuller card shown in the summary column, above the trust lines, with the perk list spelled out. */
function promoCardHtml() {
  const badge = session.branding.promo_badge;
  const text = session.branding.promo_banner;
  const perks = session.branding.promo_perks || [];
  if (!text) return '';
  return `
    <div class="promo-card" role="note" aria-label="Promotion applied to this order">
      <div class="promo-card-head">
        ${badge ? `<span class="promo-card-tag">${esc(badge)}</span>` : ''}
        <span class="promo-card-ok">${icon('check')}Applied to this order</span>
      </div>
      <p class="promo-card-title">${esc(text)}</p>
      ${perks.length ? `<ul class="promo-card-list">${perks.map((p) => `
        <li>${icon('check')}<span>${p.label ? `<strong>${esc(p.label)}</strong> ` : ''}${esc(p.description)}</span></li>`).join('')}</ul>` : ''}
    </div>`;
}

/** Percentage-off-subtotal discount for paying with ``method`` (0 for none / no method chosen yet). Matches
 * the server's own calculation in app.services.checkout.complete_session, so the figure shown here is never
 * more than a preview of what placing the order will actually charge. */
const discountFor = (method) => method ? Math.round(session.subtotal * (method.discount_percent || 0) / 100) : 0;

function summaryHtml() {
  const method = selectedMethod();
  const discount = discountFor(method);
  const count = session.items.reduce((n, i) => n + i.quantity, 0);
  const savings = session.items.reduce((sum, i) => sum + Math.max(0, (i.compare_at_amount || 0) - i.unit_amount) * i.quantity, 0);
  const items = session.items.map((item) => {
    const isBfFree = item.unit_amount === 0 && isBlackFridayOn();
    return `
    <div class="item${isBfFree ? ' bf-item' : ''}">
      <div class="thumb">${item.image ? `<img src="${esc(item.image)}" alt="" referrerpolicy="no-referrer">` : esc(initial(item.name))}<span class="qty">${item.quantity}</span></div>
      <div class="item-name">${esc(item.name)}${isBfFree ? '<span class="bf-badge">Black Friday bonus</span>' : ''}${item.description ? `<small>${esc(item.description)}</small>` : ''}</div>
      ${itemPriceHtml(item)}
    </div>`;
  }).join('');
  return `
    <aside class="summary" id="summary">
      <div class="summary-head"><h2>Order summary</h2><span>${count} ${count === 1 ? 'item' : 'items'}</span></div>
      <div class="items">${items}</div>
      <div class="totals">
        <div class="line"><span>Subtotal</span><span class="num">${money(session.subtotal)}</span></div>
        <div class="line"><span>Shipping</span><span class="num">${session.shipping ? money(session.shipping) : '<span class="free">Free</span>'}</span></div>
        ${session.tax ? `<div class="line"><span>Tax</span><span class="num">${money(session.tax)}</span></div>` : ''}
        ${savings > 0 ? `<div class="line savings"><span>You saved off MSRP</span><span class="num">−${money(savings)}</span></div>` : ''}
        ${discount > 0 ? `<div class="line savings"><span>${esc(method.label)} discount</span><span class="num">−${money(discount)}</span></div>` : ''}
        <div class="line total"><span>Total</span><span class="num"><small>${esc(session.currency)}</small>${money(session.total - discount)}</span></div>
      </div>
      ${promoHtml()}
    </aside>`;
}

// ---------------------------------------------------------------- Zelle / Cash App "how to pay" steps
// Shown right under the method as soon as it's selected (the destination is public data, known before any
// order exists) so paying doesn't wait on a round trip; step 2 only becomes usable once the order exists.
function zelleCashappStepsInner(type, destination, orderNumber) {
  const isZelle = type === 'zelle';
  const label = isZelle ? 'Zelle' : 'Cash App';
  const copyId = `${type}-steps-copy-btn`;
  const fileId = `${type}-steps-file`;
  const refId = `${type}-steps-ref`;
  const submitId = `${type}-steps-submit-btn`;
  const errId = `${type}-steps-err`;
  const formId = `${type}-steps-form`;
  return `
    <div class="zelle-step">
      <span class="zelle-badge">1</span>
      <div class="zelle-step-body">
        <h4>Send your ${label} payment</h4>
        <p>Send the exact order total ${isZelle ? 'through your banking app' : 'in Cash App'} to <b>${esc(destination)}</b> using ${label}.</p>
        <p>In the ${isZelle ? 'Zelle memo' : 'payment note'}, enter ONLY the first and last name used on your order. Do not include an order number, company name or any other text.</p>
        <button type="button" class="zelle-copy" id="${copyId}">Copy ${isZelle ? 'payment email' : 'Cash App tag'}</button>
      </div>
    </div>
    <div class="zelle-step">
      <span class="zelle-badge">2</span>
      <div class="zelle-step-body">
        <h4>Tell us when you've paid</h4>
        ${orderNumber ? `
        <p>Order <b>#${esc(orderNumber)}</b> is placed. Upload your receipt or enter the ${isZelle ? 'transaction ID or confirmation number from your bank' : 'Cash App transaction ID'}. This does not make another charge.</p>
        <div id="${formId}">
          <div class="zelle-field">
            <label>Payment receipt</label>
            <input type="file" id="${fileId}" accept=".jpg,.jpeg,.png,.pdf,image/jpeg,image/png,application/pdf">
            <span class="hint">JPG, PNG or PDF · Maximum 3 MB. Only the store team can open your receipt.</span>
          </div>
          <div class="zelle-field">
            <label>${isZelle ? 'Bank confirmation number' : 'Cash App transaction ID'} <span style="font-weight:400;color:var(--text-3)">(optional with a receipt)</span></label>
            <input type="text" id="${refId}" placeholder="${isZelle ? 'Bank confirmation number' : 'Cash App transaction ID'}">
            <span class="hint">${isZelle ? "This is from your bank's payment confirmation. It is separate from the note you entered in Zelle." : 'Find this in the payment details in Cash App. It is separate from your payment note.'}</span>
          </div>
          <button type="button" class="zelle-submit-btn" id="${submitId}">Submit payment for review</button>
          <p class="zelle-err" id="${errId}" hidden></p>
        </div>
        <p class="zelle-fine">We prepare your order after confirming the money arrived. A receipt alone does not confirm payment.</p>` : `
        <p>Press "Place order" below, then come back here to upload your receipt or enter your transaction ID.</p>`}
      </div>
    </div>`;
}

function wireZelleCashappSteps(type, destination) {
  const isZelle = type === 'zelle';
  document.getElementById(`${type}-steps-copy-btn`)?.addEventListener('click', async function () {
    try { await navigator.clipboard.writeText(destination); } catch { /* clipboard unavailable */ }
    this.textContent = '✓ Copied';
    this.classList.add('copied');
    setTimeout(() => { this.textContent = `Copy ${isZelle ? 'payment email' : 'Cash App tag'}`; this.classList.remove('copied'); }, 1800);
  });
  document.getElementById(`${type}-steps-submit-btn`)?.addEventListener('click', async () => {
    const fileInput = document.getElementById(`${type}-steps-file`);
    const refInput = document.getElementById(`${type}-steps-ref`);
    const submitBtn = document.getElementById(`${type}-steps-submit-btn`);
    const errEl = document.getElementById(`${type}-steps-err`);
    const form = document.getElementById(`${type}-steps-form`);
    const file = fileInput?.files?.[0];
    const bankRef = refInput?.value?.trim() || '';
    if (!file && !bankRef) {
      errEl.textContent = `Please upload a receipt or enter ${isZelle ? 'a bank confirmation number' : 'a Cash App transaction ID'}.`;
      errEl.hidden = false;
      return;
    }
    errEl.hidden = true;
    submitBtn.disabled = true;
    submitBtn.innerHTML = '<span class="spinner"></span> Submitting…';
    try {
      const fd = new FormData();
      if (file) fd.append('file', file);
      if (bankRef) fd.append('bank_ref', bankRef);
      const r = await fetch(`/api/public/sessions/${encodeURIComponent(sessionId)}/payment-receipt`, { method: 'POST', body: fd });
      if (!r.ok) {
        const body = await r.json().catch(() => ({}));
        throw new Error(body.detail || body.error || 'Could not submit. Please try again.');
      }
      form.innerHTML = '<div class="zelle-ok">✓ Payment evidence received — our team will verify and confirm your order.</div>';
    } catch (err) {
      errEl.textContent = err.message;
      errEl.hidden = false;
      submitBtn.disabled = false;
      submitBtn.textContent = 'Submit payment for review';
    }
  });
}

/** Shows whichever method's steps box (if any) matches the currently-selected payment method. */
function syncPaymentSteps() {
  const type = selectedMethod()?.type;
  document.querySelectorAll('[data-role$="-steps"]').forEach((box) => {
    box.hidden = box.dataset.role !== `${type}-steps`;
  });
}

// ---------------------------------------------------------------- payment options
const PAYMENT_ICONS = { bank: 'bank', test: 'flask', card: 'card' };
const TYPE_ICONS = { card: 'card', zelle: 'bank', cashapp: 'phone', crypto: 'transfer' };
function paymentMethodsHtml() {
  if (!session.paymentMethods.length) return '<p class="error">No payment methods are available right now.</p>';
  const cryptos = session.paymentMethods.filter((m) => m.type === 'crypto');
  const others = session.paymentMethods.filter((m) => m.type !== 'crypto');

  const [only] = session.paymentMethods;
  if (session.paymentMethods.length === 1 && only.type === 'card') {
    return `
      <div class="pay-single"><span class="pay-icon">${icon('card')}</span>
        <div><span class="pay-title">${esc(only.label)}</span>${only.instructions ? `<small>${esc(only.instructions)}</small>` : ''}</div></div>
      <input type="radio" name="payment" value="${esc(only.id)}" checked hidden>
      <div class="card-fields" data-card-fields></div>`;
  }

  const discountBadge = (method) => method.discount_percent ? `<span class="bf-badge">${method.discount_percent}% off</span>` : '';

  const otherItems = others.map((method, i) => {
    const label = `
      <label class="pay-card">
        <input type="radio" name="payment" value="${esc(method.id)}" ${i === 0 ? 'checked' : ''}>
        <span class="pay-icon">${icon(PAYMENT_ICONS[method.id] ?? TYPE_ICONS[method.type] ?? 'transfer')}</span>
        <span class="pay-body"><span class="pay-title">${esc(method.label)}${discountBadge(method)}</span>${method.instructions ? `<span class="pay-sub"><small>${esc(method.instructions)}</small></span>` : ''}</span>
        <span class="pay-check">${icon('check')}</span>
      </label>`;
    if (method.type === 'card') return `${label}<div class="card-fields" data-card-fields hidden></div>`;
    if (method.type === 'zelle' || method.type === 'cashapp') {
      // Wrapped together so the tile and its steps are one grid item: the grid's own gap then only ever
      // appears *between* method tiles, never between a tile and its own steps, with no margin arithmetic.
      const destination = method.type === 'zelle' ? method.zelle_email : method.cashapp_tag;
      return `<div class="pay-slot">${label}<div class="pay-box zelle-pay pay-steps-inline" data-role="${method.type}-steps" hidden>${zelleCashappStepsInner(method.type, destination, '')}</div></div>`;
    }
    return label;
  }).join('');

  let cryptoItem = '';
  if (cryptos.length === 1) {
    const m = cryptos[0];
    cryptoItem = `
      <label class="pay-card">
        <input type="radio" name="payment" value="${esc(m.id)}" ${others.length === 0 ? 'checked' : ''}>
        <span class="pay-icon">${icon('transfer')}</span>
        <span class="pay-body"><span class="pay-title">${esc(m.label)}${discountBadge(m)}</span>${m.instructions ? `<span class="pay-sub"><small>${esc(m.instructions)}</small></span>` : ''}</span>
        <span class="pay-check">${icon('check')}</span>
      </label>`;
  } else if (cryptos.length > 1) {
    const startChecked = others.length === 0;
    const networkNames = cryptos.map((m) => esc(m.crypto_network || m.label)).join(' or ');
    cryptoItem = `
      <label class="pay-card">
        <input type="radio" name="payment" value="__crypto__" ${startChecked ? 'checked' : ''}>
        <span class="pay-icon">${icon('transfer')}</span>
        <span class="pay-body"><span class="pay-title">Crypto (USDT)</span><span class="pay-sub"><small>${networkNames}</small></span></span>
        <span class="pay-check">${icon('check')}</span>
      </label>
      <div class="crypto-net-picker" ${startChecked ? '' : 'hidden'}>
        <p class="crypto-net-label">Select network</p>
        <div class="crypto-net-opts">
          ${cryptos.map((m, i) => `
            <label class="crypto-net-opt">
              <input type="radio" name="crypto_network" value="${esc(m.id)}" ${i === 0 ? 'checked' : ''}>
              <span>${esc(m.crypto_network || m.label)}${discountBadge(m)}</span>
            </label>`).join('')}
        </div>
      </div>`;
  }

  return `<div class="pay-list" role="radiogroup" aria-label="Payment method">${otherItems}${cryptoItem}</div>`;
}

// ---------------------------------------------------------------- card fields (the processor's, never ours)
let cardHandle = null; // { tokenize(), destroy() } from the card provider once its fields are mounted

const selectedMethod = () => {
  const id = document.querySelector('input[name=payment]:checked')?.value;
  if (id === '__crypto__') {
    const networkId = document.querySelector('input[name=crypto_network]:checked')?.value;
    return session.paymentMethods.find((m) => m.id === networkId);
  }
  return session.paymentMethods.find((m) => m.id === id);
};

/** Shows the card fields when "card" is the selected method, loading the provider the first time. */
async function syncCardFields() {
  const box = document.querySelector('[data-card-fields]');
  if (!box) return;
  const isCard = selectedMethod()?.type === 'card';
  box.hidden = !isCard;
  if (!isCard || cardHandle) return;
  if (session.card.provider === 'redirect') { // no card fields here: the customer pays on the client's payment page
    box.innerHTML = '<p class="redirect-note">After you press Pay, you\'ll be taken to our secure payment partner to enter your card details.</p>';
    cardHandle = { tokenize: async () => '', destroy() {} };
    return;
  }
  box.innerHTML = '<div class="spinner" aria-label="Loading card form"></div>';
  try {
    const provider = await loadProvider(session.card.provider);
    if (!provider) throw new Error(`No card provider "${session.card.provider}"`);
    box.innerHTML = '';
    cardHandle = await provider.mount(box, { publicKey: session.card.public_key, formUrl: session.card.form_url });
  } catch {
    const another = session.paymentMethods.length > 1 ? ' Please choose another payment method.' : ' Please try again in a moment.';
    box.innerHTML = `<p class="error">Card payments are unavailable right now.${another}</p>`;
  }
}

/** "Pay · $55.00" for cards, "Place order · $55.00" for methods that are paid afterwards -- reduced by that
 * method's discount, if any. */
const ctaLabel = (method = selectedMethod()) => `${method?.type === 'card' ? 'Pay' : 'Place order'} · ${money(session.total - discountFor(method))}`;

/** Re-renders the order summary so its discount line and total track whichever payment method is now selected. */
function refreshSummary() {
  const el = document.querySelector('#summary');
  if (el) el.outerHTML = summaryHtml();
}

function wirePaymentMethods() {
  cardHandle = null;
  document.querySelectorAll('input[name=payment]').forEach((radio) =>
    radio.addEventListener('change', () => {
      fireStep('method_chosen');
      syncCardFields();
      syncPaymentSteps();
      const picker = document.querySelector('.crypto-net-picker');
      if (picker) picker.hidden = radio.value !== '__crypto__';
      const button = document.querySelector('#submit');
      if (button && !button.disabled) button.textContent = ctaLabel();
      refreshSummary();
    }));
  document.querySelectorAll('input[name=crypto_network]').forEach((radio) =>
    radio.addEventListener('change', () => {
      const button = document.querySelector('#submit');
      if (button && !button.disabled) button.textContent = ctaLabel();
      refreshSummary();
    }));
  syncCardFields();
  syncPaymentSteps();
  session.paymentMethods.filter((m) => m.type === 'zelle').forEach((m) => wireZelleCashappSteps('zelle', m.zelle_email));
  session.paymentMethods.filter((m) => m.type === 'cashapp').forEach((m) => wireZelleCashappSteps('cashapp', m.cashapp_tag));
  refreshSummary(); // the default-checked method may itself carry a discount, before any change event fires
  const cardFields = document.querySelector('[data-card-fields]');
  // The provider's own fields may live in a cross-origin iframe, so this is a best-effort proxy for "first keystroke".
  if (cardFields) cardFields.addEventListener('focusin', () => fireStep('card_entered'), { once: true });
}

// ---------------------------------------------------------------- trust
const trustHtml = (cls = 'trust-side') => `
  <ul class="trust ${cls}" aria-label="Checkout security">
    <li>${icon('lock')}<div><b>Safe &amp; secure payment</b><span>Your personal and payment details are kept private and protected.</span></div></li>
    <li>${icon('shield')}<div><b>Your card details stay private</b><span>Card numbers go straight to our payment partner and are never stored here.</span></div></li>
    <li>${icon('package')}<div><b>Your order number right away</b><span>You'll see your order number as soon as you place your order. Questions? Use the chat on our store.</span></div></li>
  </ul>`;

// ---------------------------------------------------------------- form
function renderForm() {
  const customer = session.customer || {};
  const cancelUrl = session.cancel_url && safeHttpUrl(session.cancel_url);
  setStepper(1);
  app.className = 'layout';
  app.innerHTML = `
    ${promoTopHtml()}
    <form class="flow" id="checkout-form" novalidate>
      ${noticeHtml()}
      <div data-ryi3l="checkout-top"></div>
      <section class="panel">
        <div class="panel-head"><h2><span class="num-badge">1</span>Contact</h2><p>We'll send your receipt and updates here.</p></div>
        <fieldset>
          <label><span class="req">Full name</span><input name="name" autocomplete="name" autocapitalize="words" enterkeyhint="next" placeholder="Ada Lovelace" required value="${esc(customer.name)}" data-clarity-mask="true"></label>
          <div class="row">
            <label><span class="req">Email</span><input name="email" type="email" inputmode="email" autocomplete="email" placeholder="you@example.com" required value="${esc(customer.email)}" data-clarity-mask="true"></label>
            <label>Phone <span class="hint">(optional)</span><input name="phone" type="tel" autocomplete="tel" placeholder="+1 555 123 4567" value="${esc(customer.phone)}" data-clarity-mask="true"></label>
          </div>
        </fieldset>
      </section>

      <section class="panel">
        <div class="panel-head"><h2><span class="num-badge">2</span>Shipping address</h2><p>Where should we send your order?</p></div>
        <fieldset>
          <label><span class="req">Address</span><input name="line1" autocomplete="address-line1" autocapitalize="words" enterkeyhint="next" placeholder="123 Main Street" required data-clarity-mask="true"></label>
          <label>Apartment, suite, etc. <span class="hint">(optional)</span><input name="line2" autocomplete="address-line2" data-clarity-mask="true"></label>
          <div class="row">
            <label><span class="req">City</span><input name="city" autocomplete="address-level2" autocapitalize="words" enterkeyhint="next" required data-clarity-mask="true"></label>
            <label><span class="req">Country</span><select name="country" autocomplete="country-name" required data-clarity-mask="true">
              ${countries().length > 1 ? '<option value="">Select a country</option>' : ''}${countries().map((c) => `<option>${esc(c)}</option>`).join('')}
            </select></label>
          </div>
          <div class="row">
            <label data-role="state-field">State / Province<input name="state" autocomplete="address-level1" data-clarity-mask="true"></label>
            <label><span class="req">Postal code</span><input name="postal_code" autocomplete="postal-code" inputmode="numeric" enterkeyhint="done" required data-clarity-mask="true"></label>
          </div>
        </fieldset>
      </section>

      <section class="panel">
        <div class="panel-head"><h2><span class="num-badge">3</span>Payment</h2><p>${session.paymentMethods.length === 1 ? 'Enter your card details to pay.' : "Choose how you'd like to pay."}</p></div>
        <fieldset>${paymentMethodsHtml()}</fieldset>
        <div style="margin-top:22px">
          <p class="error" id="error" role="alert"></p>
          <button class="primary cta" id="submit" ${session.paymentMethods.length ? '' : 'disabled'}>${ctaLabel(session.paymentMethods[0])}</button>
          <p class="fine">${icon('shield')} Your details are used only to fulfil this order.</p>
          ${cancelUrl ? `<a class="back" href="${esc(cancelUrl)}">← Return to store</a>` : ''}
        </div>
      </section>
      <div data-ryi3l="checkout-summary"></div>${trustHtml('trust-below')}
    </form>
    <div class="summary-col">${summaryHtml()}${promoCardHtml()}<div data-ryi3l="checkout-summary"></div>${trustHtml()}</div>`;
  const form = document.querySelector('#checkout-form');
  const ADDRESS_FIELDS = ['line1', 'city', 'postal_code', 'country', 'state'];
  form.addEventListener('submit', submitOrder);
  form.addEventListener('focusin', () => fireStep('form_started'), { once: true });
  // Delegated on the form (not the fields themselves): wireRegionPicker() replaces the state field's node
  // whenever the country changes, which would silently drop a listener attached directly to it.
  form.addEventListener('focusout', (e) => {
    const name = e.target.name;
    if (name === 'email') {
      if (form.elements.email.checkValidity() && form.elements.email.value.trim()) fireStep('contact_done');
    } else if (ADDRESS_FIELDS.includes(name)) {
      const required = form.elements.state.tagName === 'SELECT' ? ADDRESS_FIELDS : ADDRESS_FIELDS.filter((f) => f !== 'state');
      if (required.every((field) => form.elements[field].value.trim())) fireStep('address_done');
    }
    if (PROGRESS_FIELDS.includes(name)) reportDeep2kProgress(form, name);
  });
  wirePaymentMethods();
  wireRegionPicker();
  injectReservePill();
}

/** State/province is a list for countries that have one (US, Canada, Australia), a free text box otherwise. */
/** Free-shipping milestone under the total: a progress bar towards the threshold, with a flag at the end. */
function promoHtml() {
  const threshold = session.free_shipping_min;
  if (!threshold) return '';
  const left = threshold - session.subtotal;
  const done = left <= 0;
  const pct = Math.max(0, Math.min(100, Math.round((session.subtotal / threshold) * 100)));
  const text = done
    ? '<b>You unlocked free shipping!</b>'
    : `You're <b>${money(left)}</b> away from <b>free shipping</b>`;
  return `
    <div class="promo ${done ? 'unlocked' : ''}">
      <div class="promo-text">${text}</div>
      <div class="promo-track" role="progressbar" aria-valuemin="0" aria-valuemax="100" aria-valuenow="${pct}" aria-label="Progress to free shipping">
        <div class="promo-fill" style="width:${pct}%"></div>
        <span class="promo-flag">${icon(done ? 'check' : 'truck')}</span>
      </div>
      <div class="promo-scale"><span>${money(0)}</span><span>${money(threshold)} · Free shipping</span></div>
    </div>`;
}

function wireRegionPicker() {
  const form = document.querySelector('#checkout-form');
  const field = form.querySelector('[data-role="state-field"]');
  const render = () => {
    const regions = regionsFor(form.elements.country.value);
    const previous = form.elements.state?.value ?? '';
    field.innerHTML = regions
      ? `<span class="req">State / Province</span><select name="state" autocomplete="address-level1" required>
           <option value="">Select</option>${regions.map((r) => `<option ${r === previous ? 'selected' : ''}>${esc(r)}</option>`).join('')}</select>`
      : 'State / Province <span class="hint">(optional)</span><input name="state" autocomplete="address-level1">';
  };
  form.elements.country.addEventListener('change', render);
  render(); // a single-country list is preselected, so its state list is needed straight away
}

/** Fills in the order number and swaps in the working receipt-upload form on the steps box that's already
 * visible under the selected method (see zelleCashappStepsInner), now that the order actually exists. */
function fillZelleCashappOrderNumber(type, destination, orderNumber) {
  const box = document.querySelector(`[data-role="${type}-steps"]`);
  if (!box) return;
  box.innerHTML = zelleCashappStepsInner(type, destination, orderNumber);
  box.hidden = false;
  wireZelleCashappSteps(type, destination);
  box.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
}

async function submitOrder(event) {
  event.preventDefault();
  fireStep('pay_clicked');
  const form = event.target;
  const value = (name) => form.elements[name].value.trim();
  const button = document.querySelector('#submit');
  const error = document.querySelector('#error');
  error.textContent = '';
  if (!value('country')) { error.textContent = 'Please select your country.'; form.elements.country.focus(); return; }
  if (form.elements.state.tagName === 'SELECT' && !value('state')) { error.textContent = 'Please select your state or province.'; form.elements.state.focus(); return; }
  const method = selectedMethod();
  const paying = method?.type === 'card';
  button.disabled = true;
  button.innerHTML = `<span class="spinner"></span> ${paying ? 'Processing payment…' : 'Placing your order…'}`;
  try {
    let cardToken = '';
    if (paying) {
      if (!cardHandle) throw new Error('Card payments are unavailable right now. Please choose another payment method.');
      cardToken = await cardHandle.tokenize(); // throws a friendly message if the card details are incomplete
    }
    const response = await fetch(`/api/public/sessions/${encodeURIComponent(sessionId)}/complete`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        customer: { name: value('name'), email: value('email'), phone: value('phone') },
        shipping_address: {
          line1: value('line1'), line2: value('line2'), city: value('city'),
          state: value('state'), postal_code: value('postal_code'), country: value('country'),
        },
        payment_method: method?.id,
        card_token: cardToken,
        deep2k_sid: d2kSid,
      }),
    });
    const result = await response.json();
    if (!response.ok) throw new Error(result.error || 'Something went wrong');
    const payUrl = result.redirect_url && safeHttpUrl(result.redirect_url);
    if (payUrl) { // redirect card flow: finish paying on the client's page
      button.innerHTML = '<span class="spinner"></span> Redirecting to secure payment…';
      location.assign(payUrl);
      return;
    }
    if (result.total) session.total = result.total; // a payment-method discount may have changed this since the session was loaded
    const methodType = result.payment_method_type || '';
    if (result.payment_status !== 'paid' && (methodType === 'zelle' || methodType === 'cashapp')) {
      const destination = methodType === 'zelle' ? (result.zelle_email || '') : (result.cashapp_tag || '');
      fillZelleCashappOrderNumber(methodType, destination, result.order_number);
      button.hidden = true;
      document.querySelectorAll('input[name=payment], input[name=crypto_network]').forEach((el) => { el.disabled = true; });
      return;
    }
    showConfirmation(result.order_number, result.success_url, result.payment_instructions, result.payment_status, '', methodType, result.zelle_email || '', result.cashapp_tag || '', result.crypto_wallet || '', result.crypto_symbol || '', result.crypto_network || '');
  } catch (err) {
    error.textContent = err.message;
    error.scrollIntoView({ block: 'center', behavior: 'smooth' });
    button.disabled = false;
    button.textContent = ctaLabel();
  }
}

// ---------------------------------------------------------------- confirmation
function chip(label, value) {
  return `<span class="chip">${label} <b>${esc(value)}</b><button type="button" data-copy="${esc(value)}">${icon('copy')} Copy</button></span>`;
}

function showConfirmation(orderNumber, successUrl, paymentInstructions, paymentStatus, paymentUrl = '', paymentMethodType = '', zelleEmail = '', cashappTag = '', cryptoWallet = '', cryptoSymbol = '', cryptoNetwork = '') {
  const url = safeHttpUrl(successUrl);
  const payAgain = safeHttpUrl(paymentUrl);
  // Driven by the order's actual payment status, not by whether the method's free-text "Instructions" happens to
  // be non-empty: zelle/cashapp/crypto methods are often left with blank instructions since their wallet/QR box
  // already explains what to do, and that must not make a genuinely pending order look fully paid.
  const owing = paymentStatus !== 'paid';
  const isZelle = paymentMethodType === 'zelle' && owing && !payAgain;
  const isCashApp = paymentMethodType === 'cashapp' && owing && !payAgain;
  const isCrypto = paymentMethodType === 'crypto' && owing && !payAgain;
  setStepper(3); // all steps complete
  app.className = 'layout single';

  const zelleHtml = isZelle ? `
    <div class="pay-box zelle-pay">
      <p class="zelle-pay-title">Pay with Zelle</p>
      <div class="zelle-num-box">
        <span class="znl">Order number</span>
        <span class="znv">#${esc(orderNumber)}</span>
      </div>
      <div class="zelle-step">
        <span class="zelle-badge">1</span>
        <div class="zelle-step-body">
          <h4>Send your Zelle payment</h4>
          <p>Send the exact order total through your banking app to <b>${esc(zelleEmail)}</b> using Zelle.</p>
          <p>In the Zelle memo, enter ONLY the first and last name used on your order. Do not include an order number, company name or any other text.</p>
          <p>Keep your bank confirmation. Your order will be prepared after our team confirms that the full payment has arrived.</p>
          <button type="button" class="zelle-copy" id="zelle-copy-btn">Copy payment email</button>
        </div>
      </div>
      <div class="zelle-step">
        <span class="zelle-badge">2</span>
        <div class="zelle-step-body">
          <h4>Tell us when you've paid</h4>
          <p>Upload your receipt or enter the transaction ID or confirmation number from your bank. This does not make another charge.</p>
          <div id="zelle-form">
            <div class="zelle-field">
              <label>Payment receipt</label>
              <input type="file" id="zelle-file" accept=".jpg,.jpeg,.png,.pdf,image/jpeg,image/png,application/pdf">
              <span class="hint">JPG, PNG or PDF · Maximum 3 MB. Only the store team can open your receipt.</span>
            </div>
            <div class="zelle-field">
              <label>Bank confirmation number <span style="font-weight:400;color:var(--text-3)">(optional with a receipt)</span></label>
              <input type="text" id="zelle-bank" placeholder="Bank confirmation number">
              <span class="hint">This is from your bank's payment confirmation. It is separate from the note you entered in Zelle.</span>
            </div>
            <button type="button" class="zelle-submit-btn" id="zelle-submit-btn">Submit payment for review</button>
            <p class="zelle-err" id="zelle-err" hidden></p>
          </div>
          <p class="zelle-fine">We prepare your order after confirming the money arrived. A receipt alone does not confirm payment.</p>
          <p class="zelle-fine">Follow the payment instructions exactly, including what to put in the payment note. We'll prepare your order after payment is confirmed.</p>
        </div>
      </div>
    </div>` : isCashApp ? `
    <div class="pay-box zelle-pay">
      <p class="zelle-pay-title">Pay with Cash App</p>
      <div class="zelle-num-box">
        <span class="znl">Order number</span>
        <span class="znv">#${esc(orderNumber)}</span>
      </div>
      <div class="zelle-step">
        <span class="zelle-badge">1</span>
        <div class="zelle-step-body">
          <h4>Send your Cash App payment</h4>
          <p>Send the exact order total to <b>${esc(cashappTag)}</b> in Cash App. Check the recipient name before sending.</p>
          <p>In the payment note, enter the first and last name used on your order so our team can match your payment.</p>
          <p>Keep your Cash App receipt. Upload it or enter the transaction ID on this page after paying. Your order will be prepared after our team confirms that the full payment has arrived.</p>
          <button type="button" class="zelle-copy" id="cashapp-copy-btn">Copy Cash App tag</button>
        </div>
      </div>
      <div class="zelle-step">
        <span class="zelle-badge">2</span>
        <div class="zelle-step-body">
          <h4>Tell us when you've paid</h4>
          <p>Upload your receipt or enter the transaction ID or confirmation number from Cash App. This does not make another charge.</p>
          <div id="cashapp-form">
            <div class="zelle-field">
              <label>Payment receipt</label>
              <input type="file" id="cashapp-file" accept=".jpg,.jpeg,.png,.pdf,image/jpeg,image/png,application/pdf">
              <span class="hint">JPG, PNG or PDF · Maximum 3 MB. Only the store team can open your receipt.</span>
            </div>
            <div class="zelle-field">
              <label>Cash App transaction ID <span style="font-weight:400;color:var(--text-3)">(optional with a receipt)</span></label>
              <input type="text" id="cashapp-txid" placeholder="Cash App transaction ID">
              <span class="hint">Find this in the payment details in Cash App. It is separate from your payment note.</span>
            </div>
            <button type="button" class="zelle-submit-btn" id="cashapp-submit-btn">Submit payment for review</button>
            <p class="zelle-err" id="cashapp-err" hidden></p>
          </div>
          <p class="zelle-fine">We prepare your order after confirming the money arrived. A receipt alone does not confirm payment.</p>
          <p class="zelle-fine">Follow the payment instructions exactly, including what to put in the payment note. We'll prepare your order after payment is confirmed.</p>
        </div>
      </div>
    </div>` : isCrypto ? `
    <div class="pay-box zelle-pay">
      <p class="zelle-pay-title">Pay with ${esc(cryptoSymbol)} · ${esc(cryptoNetwork)}</p>
      <div class="zelle-num-box">
        <span class="znl">Order number</span>
        <span class="znv">#${esc(orderNumber)}</span>
      </div>
      <div class="zelle-step">
        <span class="zelle-badge">1</span>
        <div class="zelle-step-body">
          <h4>Send ${esc(cryptoSymbol)} on ${esc(cryptoNetwork)}</h4>
          <p class="crypto-amount-label">Amount to send</p>
          <p class="crypto-amount">${esc((session.total / 100).toFixed(2))} ${esc(cryptoSymbol)}</p>
          <p class="crypto-network-row">Network: <strong>${esc(cryptoNetwork)}</strong></p>
          <div class="crypto-warning">Send only ${esc(cryptoSymbol)} on ${esc(cryptoNetwork)}. Another token or network can result in lost funds. Pay network or withdrawal fees separately so the full amount arrives.</div>
          <div class="crypto-qr-wrap">
            <img class="crypto-qr" src="https://api.qrserver.com/v1/create-qr-code/?size=200x200&data=${encodeURIComponent(cryptoWallet)}&bgcolor=f0f4ff&color=0a47d6" alt="Wallet address QR code" width="200" height="200">
            <p class="crypto-qr-caption">Scan the receiving address. Select ${esc(cryptoSymbol)} and ${esc(cryptoNetwork)} in your wallet.</p>
          </div>
          <div class="crypto-addr-box">
            <span class="crypto-addr-label">Receiving wallet address</span>
            <span class="crypto-addr">${esc(cryptoWallet)}</span>
          </div>
          <p class="crypto-rate">Order conversion: 1 ${esc(cryptoSymbol)} per US$1. This rate and amount were fixed when you placed the order.</p>
          <button type="button" class="zelle-copy" id="crypto-copy-btn">Copy wallet address</button>
        </div>
      </div>
      <div class="zelle-step">
        <span class="zelle-badge">2</span>
        <div class="zelle-step-body">
          <h4>Tell us when you've paid</h4>
          <p>Upload your receipt or enter the transaction ID or confirmation number from your wallet or withdrawal history. This does not make another charge.</p>
          <div id="crypto-form">
            <div class="zelle-field">
              <label>Payment receipt</label>
              <input type="file" id="crypto-file" accept=".jpg,.jpeg,.png,.pdf,image/jpeg,image/png,application/pdf">
              <span class="hint">JPG, PNG or PDF · Maximum 3 MB. Only the store team can open your receipt.</span>
            </div>
            <div class="zelle-field">
              <label>Transaction hash (TXID) <span style="font-weight:400;color:var(--text-3)">(optional with a receipt)</span></label>
              <input type="text" id="crypto-txid" placeholder="Transaction hash (TXID)">
              <span class="hint">Copy the transaction hash from your wallet or withdrawal history after sending ${esc(cryptoSymbol)}. A receipt can be uploaded instead.</span>
            </div>
            <button type="button" class="zelle-submit-btn" id="crypto-submit-btn">Submit payment for review</button>
            <p class="zelle-err" id="crypto-err" hidden></p>
          </div>
          <p class="zelle-fine">We prepare your order after confirming the money arrived. A receipt alone does not confirm payment.</p>
          <p class="zelle-fine">Follow the payment instructions exactly. We'll prepare your order after payment is confirmed.</p>
        </div>
      </div>
    </div>` : (owing && !payAgain ? `<div class="pay-box"><h3>${icon('transfer')} Complete your payment</h3><p>${esc(paymentInstructions)}</p></div>` : '');

  app.innerHTML = `
    <section class="confirmation">
      <div class="burst"><svg viewBox="0 0 92 92" aria-hidden="true"><circle class="ring" cx="46" cy="46" r="46" transform="rotate(-90 46 46)"/><path class="tick" d="M28 47.5 41 60.5 65 34"/></svg></div>
      <h2>${payAgain ? `Order #${esc(orderNumber)} is waiting for payment.` : `Thank you! Order #${esc(orderNumber)} is placed.`}</h2>
      <p class="lead">${payAgain ? "Your payment hasn't been confirmed yet. Continue to the secure payment page to finish." : owing ? "Just one more step: send your payment and we'll take it from there." : "We've emailed your receipt and will keep you posted."}</p>
      <div class="chips">${chip('Order', `#${orderNumber}`)}${owing ? chip('Amount', money(session.total)) : ''}</div>
      ${zelleHtml}
      ${payAgain ? `<a class="cta-link" href="${esc(payAgain)}">Continue to payment</a>` : ''}
      ${noticeHtml()}
      <ol class="timeline">
        <li class="ok"><span class="n">${icon('check')}</span><div><b>Order placed</b>Your order is saved${owing ? '' : ' and paid'}.</div></li>
        <li><span class="n">2</span><div><b>${owing ? 'Send your payment' : 'We prepare your order'}</b>${owing ? 'Use your order number so we can match it.' : 'You will get a shipping update by email.'}</div></li>
        <li><span class="n">3</span><div><b>${owing ? 'We confirm and ship' : 'On its way'}</b>${owing ? "We'll email you as soon as your payment arrives." : 'Tracking details follow once shipped.'}</div></li>
      </ol>
      ${url ? `<a class="cta-link" href="${esc(url)}">Continue</a>` : ''}
    </section>`;

  app.querySelectorAll('[data-copy]').forEach((button) =>
    button.addEventListener('click', async () => {
      try { await navigator.clipboard.writeText(button.dataset.copy); } catch { /* clipboard unavailable */ }
      button.classList.add('copied');
      button.innerHTML = `${icon('check')} Copied`;
      setTimeout(() => { button.classList.remove('copied'); button.innerHTML = `${icon('copy')} Copy`; }, 1800);
    }));

  if (isZelle) {
    // Copy email button
    document.getElementById('zelle-copy-btn')?.addEventListener('click', async function () {
      try { await navigator.clipboard.writeText(zelleEmail); } catch { /* unavailable */ }
      this.textContent = '✓ Copied';
      this.classList.add('copied');
      setTimeout(() => { this.textContent = 'Copy payment email'; this.classList.remove('copied'); }, 1800);
    });

    // Receipt submission
    document.getElementById('zelle-submit-btn')?.addEventListener('click', async () => {
      const fileInput = document.getElementById('zelle-file');
      const bankInput = document.getElementById('zelle-bank');
      const submitBtn = document.getElementById('zelle-submit-btn');
      const errEl = document.getElementById('zelle-err');
      const form = document.getElementById('zelle-form');
      const file = fileInput?.files?.[0];
      const bankRef = bankInput?.value?.trim() || '';

      if (!file && !bankRef) {
        errEl.textContent = 'Please upload a receipt or enter a bank confirmation number.';
        errEl.hidden = false;
        return;
      }
      errEl.hidden = true;
      submitBtn.disabled = true;
      submitBtn.innerHTML = '<span class="spinner"></span> Submitting…';

      try {
        const fd = new FormData();
        if (file) fd.append('file', file);
        if (bankRef) fd.append('bank_ref', bankRef);
        const r = await fetch(`/api/public/sessions/${encodeURIComponent(sessionId)}/payment-receipt`, {
          method: 'POST',
          body: fd,
        });
        if (!r.ok) {
          const body = await r.json().catch(() => ({}));
          throw new Error(body.detail || body.error || 'Could not submit. Please try again.');
        }
        form.innerHTML = '<div class="zelle-ok">✓ Payment evidence received — our team will verify and confirm your order.</div>';
      } catch (err) {
        errEl.textContent = err.message;
        errEl.hidden = false;
        submitBtn.disabled = false;
        submitBtn.textContent = 'Submit payment for review';
      }
    });
  }

  if (isCrypto) {
    document.getElementById('crypto-copy-btn')?.addEventListener('click', async function () {
      try { await navigator.clipboard.writeText(cryptoWallet); } catch { /* unavailable */ }
      this.textContent = '✓ Copied';
      this.classList.add('copied');
      setTimeout(() => { this.textContent = 'Copy wallet address'; this.classList.remove('copied'); }, 1800);
    });

    document.getElementById('crypto-submit-btn')?.addEventListener('click', async () => {
      const fileInput = document.getElementById('crypto-file');
      const txidInput = document.getElementById('crypto-txid');
      const submitBtn = document.getElementById('crypto-submit-btn');
      const errEl = document.getElementById('crypto-err');
      const form = document.getElementById('crypto-form');
      const file = fileInput?.files?.[0];
      const bankRef = txidInput?.value?.trim() || '';

      if (!file && !bankRef) {
        errEl.textContent = 'Please upload a receipt or enter a transaction hash (TXID).';
        errEl.hidden = false;
        return;
      }
      errEl.hidden = true;
      submitBtn.disabled = true;
      submitBtn.innerHTML = '<span class="spinner"></span> Submitting…';

      try {
        const fd = new FormData();
        if (file) fd.append('file', file);
        if (bankRef) fd.append('bank_ref', bankRef);
        const r = await fetch(`/api/public/sessions/${encodeURIComponent(sessionId)}/payment-receipt`, {
          method: 'POST',
          body: fd,
        });
        if (!r.ok) {
          const body = await r.json().catch(() => ({}));
          throw new Error(body.detail || body.error || 'Could not submit. Please try again.');
        }
        form.innerHTML = '<div class="zelle-ok">✓ Payment evidence received — our team will verify and confirm your order.</div>';
      } catch (err) {
        errEl.textContent = err.message;
        errEl.hidden = false;
        submitBtn.disabled = false;
        submitBtn.textContent = 'Submit payment for review';
      }
    });
  }

  if (isCashApp) {
    document.getElementById('cashapp-copy-btn')?.addEventListener('click', async function () {
      try { await navigator.clipboard.writeText(cashappTag); } catch { /* unavailable */ }
      this.textContent = '✓ Copied';
      this.classList.add('copied');
      setTimeout(() => { this.textContent = 'Copy Cash App tag'; this.classList.remove('copied'); }, 1800);
    });

    document.getElementById('cashapp-submit-btn')?.addEventListener('click', async () => {
      const fileInput = document.getElementById('cashapp-file');
      const txidInput = document.getElementById('cashapp-txid');
      const submitBtn = document.getElementById('cashapp-submit-btn');
      const errEl = document.getElementById('cashapp-err');
      const form = document.getElementById('cashapp-form');
      const file = fileInput?.files?.[0];
      const bankRef = txidInput?.value?.trim() || '';

      if (!file && !bankRef) {
        errEl.textContent = 'Please upload a receipt or enter a Cash App transaction ID.';
        errEl.hidden = false;
        return;
      }
      errEl.hidden = true;
      submitBtn.disabled = true;
      submitBtn.innerHTML = '<span class="spinner"></span> Submitting…';

      try {
        const fd = new FormData();
        if (file) fd.append('file', file);
        if (bankRef) fd.append('bank_ref', bankRef);
        const r = await fetch(`/api/public/sessions/${encodeURIComponent(sessionId)}/payment-receipt`, {
          method: 'POST',
          body: fd,
        });
        if (!r.ok) {
          const body = await r.json().catch(() => ({}));
          throw new Error(body.detail || body.error || 'Could not submit. Please try again.');
        }
        form.innerHTML = '<div class="zelle-ok">✓ Payment evidence received — our team will verify and confirm your order.</div>';
      } catch (err) {
        errEl.textContent = err.message;
        errEl.hidden = false;
        submitBtn.disabled = false;
        submitBtn.textContent = 'Submit payment for review';
      }
    });
  }
}

// Coming back with the browser's Back button can restore the page frozen on "Redirecting…": start over from the saved state.
window.addEventListener('pageshow', (event) => { if (event.persisted) location.reload(); });

init().catch(() => showMessage({ iconName: 'x-circle', title: 'Something went wrong', text: 'Please refresh and try again.' }));
