/* Prodej na stránkách webu. Texty a vzhled má stránka, skript jen ukazuje, co platí, a posílá formuláře. Produkt,
 * objednávka i chyby mají názvy ze Shoptet API.
 *
 * Kus:        <div data-prodej="buy" data-code="<kód>"> a v něm prvky data-prodej-state="free|claimed|sold".
 *             Bez skriptu platí, co má stránka viditelné.
 * Objednávka: <form data-prodej="order" data-done="<stránka po platbě>">. Jméno pole je jeho cesta v objednávce: email,
 *             phone, billingAddress.fullName, .streetWithNr, .city, .zip, .company, .companyId, .vatId, totéž bez IČO a DIČ
 *             pro deliveryAddress, notes.customerRemark a termsAgreed. Dopravu vybírá přepínač shippingGuid
 *             (data-delivery="personal|address|branch", data-carrier="<kód dopravce>") v prvku data-prodej-shipping="<guid>",
 *             data-prodej="pick-branch" otevře mapu výdejních míst.
 *             Část data-prodej-when="address carrier" je vidět, jen když platí všechno, co v ní stojí: kam zboží jde,
 *             carrier nebo own (veze dopravce, nebo prodejce) a zaškrtnuté volby data-prodej-toggle="company|other".
 * Po platbě:  <main data-prodej="payment"> s prvky data-prodej-state="waiting|paid|canceled|refunded" a data-prodej-when.
 *             Zaplacenou objednávku ohlásí webu jednou událostí prodej:paid (detail.order, detail.test).
 * Měření:     cestu objednávkou hlásí události prodej:checkout, prodej:shipping, prodej:payment a prodej:error na dokumentu.
 *             detail.ecommerce počítá server, bez modulu měření chybí.
 * Odstoupení: <form data-prodej="withdrawal">, pole fullName, contract, email, a vedle něj data-prodej-state="received".
 *
 *             data-prodej="loading" je vidět, než server odpoví, data-prodej="no-script" jen bez JavaScriptu.
 *
 * Kdekoli:    data-prodej-text="name|price|shipping-price|to-pay|code|until|…" se vyplní, <img data-prodej="photo"> taky.
 * Chyby:      data-prodej-field="<cesta pole>" je hláška u pole, data-prodej-error="<errorCode>" hláška k celé objednávce.
 *             Kód bez vlastní hlášky ukáže data-prodej-error="error". Navíc proti serveru: connection, map. */
(function () {
  'use strict';
  const script = document.currentScript;
  const API = new URL('api.php', script ? script.src : location.origin + '/prodej/').href;
  const FINAL = ['product-not-for-sale', 'product-sold', 'shop-not-configured'];     // formulář už nemá smysl
  const PACKETA = 'https://widget.packeta.com/v6/www/js/library.js';
  const $ = (s, el) => (el || document).querySelector(s);
  const $$ = (s, el) => Array.from((el || document).querySelectorAll(s));
  const show = (el, on) => { if (el) el.hidden = !on; };
  const query = new URLSearchParams(location.search);
  const tell = (name, detail) => document.dispatchEvent(new CustomEvent('prodej:' + name, { detail: detail }));

  /* Volání PHP části: {data, error: errorCode nebo '', fields: cesty polí, která nesedí}. */
  async function call(action, params, data) {
    const url = API + '?' + new URLSearchParams(Object.assign({ a: action }, params));
    let r = null;
    try {
      r = await fetch(url, data === undefined ? { cache: 'no-store' }
        : { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ data: data }) });
      const body = await r.json(), errors = body.errors || [];
      return { data: body.data || {}, error: errors.length ? errors[0].errorCode : '',
        fields: errors.map(e => e.instance.replace(/^data\./, '')).filter(Boolean) };
    } catch (e) {
      return { data: {}, error: r ? 'internal-error' : 'connection', fields: [] };
    }
  }
  const cents = price => Math.round(Number(price) * 100);
  function money(amount, currency) {
    const czk = currency === 'CZK', digits = czk && amount % 100 === 0 ? 0 : 2;
    return (amount / 100).toLocaleString('cs-CZ', { minimumFractionDigits: digits, maximumFractionDigits: digits }) +
      '\u00a0' + (czk ? 'Kč' : currency === 'EUR' ? '€' : currency);
  }
  function time(iso, full) {
    if (!iso) return '';
    const d = new Date(iso.replace(/([+-]\d\d)(\d\d)$/, '$1:$2'));             // Safari chce posun s dvojtečkou
    const clock = d.toLocaleTimeString('cs-CZ', { hour: 'numeric', minute: '2-digit' });
    return !full && d.toDateString() === new Date().toDateString() ? clock : d.toLocaleDateString('cs-CZ') + ' ' + clock;
  }
  function fill(values, el) {
    $$('[data-prodej-text]', el).forEach(n => {
      const v = values[n.dataset.prodejText];
      if (v !== undefined) n.textContent = v === null ? '' : v;
    });
  }
  function photo(src, el) {
    $$('img[data-prodej="photo"]', el).forEach(n => { show(n, src); if (src) n.src = src; });
  }
  /* Ukáže prvky s daným stavem a ostatní schová. */
  function state(el, name) {
    $$('[data-prodej-state]', el).forEach(n => show(n, n.dataset.prodejState.split(' ').includes(name)));
  }
  /* Ukáže části, pro které platí všechno v data-prodej-when. Pole ve schovaných částech vypne, neodešlou se. */
  function when(el, facts) {
    const parts = $$('[data-prodej-when]', el);
    parts.forEach(n => show(n, n.dataset.prodejWhen.split(' ').every(x => facts.includes(x))));
    parts.forEach(n => $$('input, select, textarea', n).forEach(i => { i.disabled = !!i.closest('[data-prodej-when][hidden]'); }));
  }
  const route = (delivery, carrier) => [delivery, carrier ? 'carrier' : 'own'];
  /* Obchod s výdejním místem má svoje jméno zvlášť (place), box ho má v názvu. Z-BOX se nezlomí za pomlčkou. */
  const branchName = b => b ? (b.place && !b.name.includes(b.place) ? b.place + ', ' : '') + b.name.replace(/^Z-BOX/, 'Z-\u2060BOX') : '';
  /* Uložené v kartě prohlížeče: vyplněný formulář a vlastní rezervace pro návrat z platby. Smaže se po zaplacení. */
  const memory = {
    get(k) { try { return JSON.parse(sessionStorage.getItem('prodej:' + k)); } catch (e) { return null; } },
    set(k, v) { try { sessionStorage.setItem('prodej:' + k, JSON.stringify(v)); } catch (e) { /* bez paměti jen bez předvyplnění */ } },
    clear() { try { Object.keys(sessionStorage).filter(k => k.startsWith('prodej:')).forEach(k => sessionStorage.removeItem(k)); } catch (e) { /* totéž */ } },
  };

  $$('[data-prodej="no-script"]').forEach(n => show(n, false));

  // ── stránka kusu ──
  $$('[data-prodej="buy"]').forEach(async box => {
    const code = box.dataset.code, r = await call('product', { code: code });
    if (r.error || !['claimed', 'sold'].includes(r.data.state)) return;
    if (r.data.state === 'claimed' && memory.get('claim:' + code)) return;          // drží ho tenhle zákazník
    fill({ until: time(r.data.claimedUntil) }, box);
    state(box, r.data.state);
  });

  // ── formuláře ──
  /* Ukáže nebo schová hlášku u pole a spojí ji s polem i pro čtečky. Vrací, kam má přejít kurzor. */
  function mark(form, name, on) {
    const note = $('[data-prodej-field="' + name + '"]', form);
    const input = $('[name="' + name + '"]', form) || (name === 'shippingDetails' ? $('[data-prodej="pick-branch"]', form) : null);
    show(note, on);
    if (input && note) {
      const ids = (input.getAttribute('aria-describedby') || '').split(' ').filter(x => x && x !== note.id);
      if (on) { input.setAttribute('aria-invalid', 'true'); ids.push(note.id); } else input.removeAttribute('aria-invalid');
      if (ids.length) input.setAttribute('aria-describedby', ids.join(' ')); else input.removeAttribute('aria-describedby');
    }
    return input || note;
  }
  function clearErrors(form, scope) {
    $$('[data-prodej-field]', form).forEach(n => mark(form, n.dataset.prodejField, false));
    $$('[data-prodej-error]', scope).forEach(n => show(n, false));
  }
  /* Hlášky u polí. Vrátí true, když nějaké jsou, a přejde na první na stránce. */
  function fieldErrors(form, names) {
    const first = names.map(name => mark(form, name, true)).filter(Boolean)
      .sort((a, b) => a.compareDocumentPosition(b) & Node.DOCUMENT_POSITION_FOLLOWING ? -1 : 1)[0];
    if (first) { first.focus({ preventScroll: true }); first.scrollIntoView({ block: 'center', behavior: 'smooth' }); }
    return names.length > 0;
  }
  const invalid = form => Array.from(form.elements)
    .filter(n => n.name && !n.disabled && n.willValidate && !n.checkValidity())
    .map(n => n.name).filter((n, i, all) => all.indexOf(n) === i);
  function formError(scope, code, values) {
    const note = $('[data-prodej-error="' + code + '"]', scope) || $('[data-prodej-error="error"]', scope);
    if (!note) return;
    fill(values || {}, note);
    show(note, true);
    note.scrollIntoView({ block: 'center', behavior: 'smooth' });
  }
  function busy(form, on) {
    $$('button[type="submit"]', form).forEach(b => { b.disabled = on; b.setAttribute('aria-busy', String(on)); });
  }
  /* Opravené pole ztratí hlášku hned, ne až po odeslání. */
  function watch(form) {
    form.addEventListener('input', e => {
      const n = e.target;
      if (n.name && n.getAttribute('aria-invalid') && n.checkValidity()) mark(form, n.name, false);
    });
  }
  /* Vyplněná pole: {jméno: hodnota}. */
  function values(form) {
    const v = {};
    Array.from(form.elements).forEach(n => {
      if (!n.name || n.disabled || (n.type === 'radio' && !n.checked)) return;
      v[n.name] = n.type === 'checkbox' ? n.checked : n.value;
    });
    return v;
  }
  /* {'billingAddress.city': x} na {billingAddress: {city: x}} */
  function nested(flat) {
    const out = {};
    Object.keys(flat).forEach(name => {
      const path = name.split('.'), last = path.pop();
      path.reduce((o, k) => (o[k] = o[k] || {}), out)[last] = flat[name];
    });
    return out;
  }

  // ── objednávka ──
  const order = $('form[data-prodej="order"]');
  if (order) startOrder(order);

  async function startOrder(form) {
    const scope = form.closest('main') || document;
    const eshop = JSON.parse($('script[data-prodej="eshop"]', scope).textContent);
    const back = query.get('order'), prices = {};
    let code = query.get('code') || '', product = null, variant = null, pickers = {}, branch = null, told = '';
    const loading = $('[data-prodej="loading"]', scope);
    show(loading, true);
    if (back) {
      const r = await call('order', { guid: back });
      if (!r.error) {
        code = r.data.order.items[0].code;
        if (r.data.state === 'waiting') {
          // vrátil se z platby: kus drží jeho objednávka, může zaplatit nebo ji změnit
          memory.set('claim:' + code, back);
          const box = $('[data-prodej="unpaid"]', scope), link = r.data.order.onlinePaymentLink;
          fill({ until: time(r.data.claimedUntil), code: r.data.order.code }, box);
          $$('a[data-prodej="pay"]', box).forEach(a => { show(a, link); if (link) a.href = link; });
          show(box, true);
        } else if (r.data.state !== 'canceled') {
          location.replace(done(back));
          return;
        }
      }
    }
    const r = await call('product', { code: code });
    show(loading, false);
    product = r.data.product;
    if (r.error || !product || r.data.state === 'sold' || (r.data.state === 'claimed' && !memory.get('claim:' + code))) {
      show(form, false);
      const why = r.error || { sold: 'product-sold', claimed: 'product-claimed' }[r.data.state] || 'product-not-for-sale';
      formError(scope, why, { until: time(r.data.claimedUntil) });
      tell('error', { error: why });
      return;
    }
    variant = product.variants[0];
    const goods = r.data.measurement;
    pickers = r.data.pickers || {};
    r.data.shippingMethods.forEach(m => { prices[m.guid] = cents(m.price); });
    const currency = variant.currencyCode;
    fill({ name: product.name, price: money(cents(variant.price), currency) }, scope);
    photo(product.images.length ? product.images[0].name : '', scope);
    $$('a[data-prodej="product-link"]', scope).forEach(a => { a.href = product.url; });
    $$('[data-prodej-shipping]', form).forEach(n => {
      const on = n.dataset.prodejShipping in prices;
      show(n, on);
      $$('input', n).forEach(i => { i.disabled = !on; });
    });
    restore();
    const radios = $$('input[name="shippingGuid"]:not(:disabled)', form);
    if (radios.length && !radios.some(n => n.checked)) radios[0].checked = true;
    update();
    show(form, true);
    watch(form);
    tell('checkout', { ecommerce: goods });
    form.addEventListener('change', e => {
      if (e.target.matches('[name="shippingGuid"], [data-prodej-toggle]')) update();
      if (e.target.name === 'shippingGuid') shipped();
    });
    form.addEventListener('submit', send);
    $$('[data-prodej="pick-branch"]', form).forEach(b => b.addEventListener('click', pick));
    // návrat tlačítkem Zpět ukáže stránku tak, jak zůstala při odchodu
    addEventListener('pageshow', e => { if (e.persisted) busy(form, false); });

    function chosen() { return $('input[name="shippingGuid"]:checked:not(:disabled)', form); }
    /* Předvybraná doprava není zákazníkova volba, ohlásí se až s odeslanou objednávkou. */
    function shipped() {
      const c = chosen(), name = c && (eshop.shippingMethods.filter(m => m.guid === c.value)[0] || {}).name;
      if (!c || told === c.value) return;
      told = c.value;
      tell('shipping', { ecommerce: goods && Object.assign({}, goods, { shipping_tier: name }) });
    }
    function toPay() { const c = chosen(); return cents(variant.price) + (c ? prices[c.value] : 0); }
    function label(c) { return c && $('[data-prodej-price]', c.closest('[data-prodej-shipping]')); }
    function update() {
      const c = chosen();
      when(form, (c ? route(c.dataset.delivery, c.dataset.carrier) : []).concat($$('[data-prodej-toggle]:checked', form).map(n => n.dataset.prodejToggle)));
      if (c) mark(form, 'shippingGuid', false);
      if (branch) mark(form, 'shippingDetails', false);
      fill({ 'shipping-price': label(c) ? label(c).textContent : '', 'to-pay': money(toPay(), currency),
        'branch-name': branchName(branch), 'branch-address': branch ? [branch.street, [zip(branch.zipCode), branch.city]
          .filter(Boolean).join(' ')].filter(x => x && !branch.name.includes(x)).join(', ') : '' }, scope);
      $$('[data-prodej="branch"]', form).forEach(n => show(n, branch));
      $$('[data-prodej="no-branch"]', form).forEach(n => show(n, !branch));
      if (c && c.dataset.delivery === 'branch') library(c.dataset.carrier).catch(() => {});     // ať se mapa otevře hned
    }

    function library(carrier) {
      if (carrier !== 'zasilkovna') return Promise.reject(new Error('Neznámá mapa výdejních míst.'));
      if (window.Packeta) return Promise.resolve();
      library.loading = library.loading || new Promise((ok, fail) => {
        const s = document.createElement('script');
        s.src = PACKETA;
        s.onload = ok;
        s.onerror = () => { library.loading = null; s.remove(); fail(new Error('Mapa výdejních míst se nenačetla.')); };
        document.head.appendChild(s);
      });
      return library.loading;
    }
    async function pick() {
      const carrier = chosen().dataset.carrier;
      show($('[data-prodej-error="map"]', scope), false);
      try { await library(carrier); } catch (e) { formError(scope, 'map'); return; }
      const zone = eshop.billingInformation.country.countryCode.toLowerCase();
      const options = { language: 'cs', vendors: [{ country: zone }, { country: zone, group: 'zbox' }], webUrl: location.origin };
      // mapa ukáže jen místa, kam se balík vejde; rozměry bere v celých centimetrech
      if (variant.weight) options.weight = Number(variant.weight);
      if (variant.width && variant.height && variant.depth) {
        Object.assign(options, { length: Math.ceil(variant.depth), width: Math.ceil(variant.width), depth: Math.ceil(variant.height) });
      }
      window.Packeta.Widget.pick(pickers[carrier], p => {
        if (!p || p.error) return;                       // zavřel mapu bez výběru
        // místo cizího dopravce má číslo dopravce a jeho vlastní kód místa
        branch = { branchId: String(p.carrierId ? p.carrierPickupPointId : p.id), carrierId: p.carrierId ? Number(p.carrierId) : null,
          name: p.name || p.place, place: p.place, street: p.street, city: p.city, zipCode: p.zip, countryCode: (p.country || zone).toUpperCase() };
        update();
      }, options);
    }

    function zip(v) {
      const x = (v || '').replace(/\s/g, '');
      return /^\d{5}$/.test(x) ? x.slice(0, 3) + '\u00a0' + x.slice(3) : v;
    }
    function remember() {
      memory.set('form', { values: values(form), toggles: $$('[data-prodej-toggle]:checked', form).map(n => n.dataset.prodejToggle), branch: branch });
    }
    function restore() {
      const m = memory.get('form');
      if (!m) return;
      Object.keys(m.values).forEach(k => $$('[name="' + k + '"]', form).forEach(n => {
        if (n.type === 'radio') n.checked = n.value === m.values[k] && !n.disabled;
        else if (n.type !== 'checkbox') n.value = m.values[k];                // souhlas se dává ke každé objednávce znovu
      }));
      $$('[data-prodej-toggle]', form).forEach(n => { n.checked = m.toggles.includes(n.dataset.prodejToggle); });
      branch = m.branch;
    }
    async function send(e) {
      e.preventDefault();
      clearErrors(form, scope);
      const c = chosen(), needs = c && c.dataset.delivery === 'branch', wrong = invalid(form);
      if (needs && !branch) wrong.push('shippingDetails');
      if (fieldErrors(form, wrong)) return;
      busy(form, true);
      remember();
      const r = await call('orders', {}, Object.assign(nested(values(form)), {
        items: [{ itemType: 'product', code: variant.code, amount: '1.000' }],
        addressesEqual: !$('[data-prodej-toggle="other"]:checked:not(:disabled)', form),
        shippingDetails: needs ? branch : null,
        price: { toPay: (toPay() / 100).toFixed(2) },
        replaces: memory.get('claim:' + code) || '',
        measurement: window.mereni && window.mereni.list ? window.mereni.list(code) : null,
      }));
      if (!r.error) {
        memory.set('claim:' + code, r.data.order.guid);
        shipped();
        tell('payment', { ecommerce: r.data.measurement, email: form.elements.email.value, phone: form.elements.phone.value });
        location.assign(r.data.order.onlinePaymentLink);
        return;
      }
      busy(form, false);
      tell('error', { error: r.error });
      if (r.fields.length) { fieldErrors(form, r.fields); return; }
      if (r.error === 'order-already-paid') { location.assign(done(r.data.guid)); return; }
      if (r.error === 'price-changed') {
        variant.price = r.data.price;
        prices[c.value] = cents(r.data.shippingPrice);
        if (label(c)) label(c).textContent = money(prices[c.value], currency);
        fill({ price: money(cents(variant.price), currency) }, scope);
        update();
      }
      if (r.error === 'pickup-point-not-available') { branch = null; update(); }
      if (FINAL.includes(r.error)) show(form, false);
      formError(scope, r.error, { until: time(r.data.claimedUntil) });
    }
    function done(guid) { return form.dataset.done + '?order=' + encodeURIComponent(guid); }
  }

  // ── po platbě ──
  const paid = $('[data-prodej="payment"]');
  if (paid) (async function poll(n) {
    const loading = $('[data-prodej="loading"]', paid);
    if (n === 0) show(loading, true);
    const r = await call('order', { guid: query.get('order') || '' });
    show(loading, false);
    if (r.error) {
      if (r.error === 'connection' && n < 5) { setTimeout(poll, 3000, n + 1); return; }
      formError(paid, r.error);
      return;
    }
    const o = r.data.order, currency = o.price.currencyCode;
    const item = type => o.items.filter(i => i.itemType === type)[0];
    const price = type => money(cents(item(type).itemPrice.withVat), currency);
    fill({ code: o.code, name: item('product').name, price: price('product'), 'shipping-name': o.shipping.name,
      'shipping-price': price('shipping'), 'to-pay': money(cents(o.price.toPay), currency),
      'branch-name': branchName(o.shippingDetails) }, paid);
    photo(item('product').mainImage ? item('product').mainImage.name : '', paid);
    state(paid, r.data.state);
    when(paid, route(r.data.delivery, r.data.carrier));
    $$('a[data-prodej="again"]', paid).forEach(a => { a.href = a.dataset.href + '?code=' + encodeURIComponent(item('product').code); });
    if (r.data.state === 'paid' && !memory.get('paid:' + o.guid)) {
      memory.clear();
      memory.set('paid:' + o.guid, true);
      tell('paid', { order: o, test: r.data.test, measurement: r.data.measurement });
    }
    // oznámení brány chodí do pár sekund; potom stačí e-mail
    if (r.data.state === 'waiting' && n < 30) setTimeout(poll, n < 10 ? 2000 : 5000, n + 1);
  })(0);

  // ── odstoupení od smlouvy ──
  const withdrawal = $('form[data-prodej="withdrawal"]');
  if (withdrawal) {
    const scope = withdrawal.closest('main') || document;
    withdrawal.noValidate = true;
    if (query.get('contract')) withdrawal.elements.contract.value = query.get('contract');
    watch(withdrawal);
    withdrawal.addEventListener('submit', async e => {
      e.preventDefault();
      clearErrors(withdrawal, scope);
      if (fieldErrors(withdrawal, invalid(withdrawal))) return;
      busy(withdrawal, true);
      const r = await call('withdrawals', {}, values(withdrawal));
      busy(withdrawal, false);
      if (r.fields.length) { fieldErrors(withdrawal, r.fields); return; }
      if (r.error) { formError(scope, r.error); return; }
      const w = r.data.withdrawal;
      fill({ 'creation-time': time(w.creationTime, true), 'full-name': w.fullName, contract: w.contract, email: w.email }, scope);
      show(withdrawal, false);
      state(scope, 'received');
      const note = $('[data-prodej-state="received"]', scope);
      if (note) { note.tabIndex = -1; note.focus(); }
    });
  }
})();
