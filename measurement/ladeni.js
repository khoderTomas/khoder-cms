/* Ladění měření přímo na webu: adresa s ?mereni=ladeni, konec s ?mereni=konec. Načítá ho mereni.js, běžný návštěvník ne.
 *
 * Panel ukazuje v pořadí, jak šly za sebou:
 *   událost, kterou stránka naměřila, a co na ní nesedí proti plánu měření (plan.json)
 *   požadavek, který značky opravdu odeslaly do Google Analytics nebo Google Ads
 * Nahoře stojí, jestli návštěvník měření povolil a jestli kontejner běží. V ladění nesou události debug_mode, v GA4 je
 * proto ukáže i DebugView.
 *
 * Pravidla kontroly jsou stejná jako v measurement.py (problems), shodu hlídá test. Skriptům a zkouškám slouží
 * window.mereni.check(plán, událost) a window.mereni.hits. */
(function () {
  'use strict';
  const w = window, d = document, m = w.mereni;
  if (!m || !m.log || m.check) return;

  // ── událost proti plánu ──
  const NUMERIC = /^[+-]?\d+([.,]\d+)*([eE][+-]?\d+)?$/;
  const empty = v => v === undefined || v === null || v === '' || (Array.isArray(v) && !v.length);
  const show = v => typeof v === 'string' ? "'" + v + "'" : JSON.stringify(v);
  const fits = (type, v) => type === 'number' ? typeof v === 'number'
    : type === 'currency' ? typeof v === 'string' && /^[A-Z]{3}$/.test(v)
      : type === 'items' ? Array.isArray(v) && v.every(x => x && typeof x === 'object' && !Array.isArray(x))
        : typeof v === 'string' && v.length > 0 && v.length <= 100;

  function items(plan, all) {
    const out = [];
    all.forEach((x, i) => {
      Object.keys(plan.item).forEach(k => { if (plan.item[k].required && !x[k]) out.push('položka ' + (i + 1) + ' nemá ' + k); });
      Object.keys(x).forEach(k => {
        const rule = plan.item[k];
        if (!rule) out.push('položka ' + (i + 1) + ': ' + k + ' plán nezná');
        else if (!fits(rule.type, x[k]) || (rule.values && !rule.values.includes(x[k]))) out.push('položka ' + (i + 1) + ': ' + k + ' = ' + show(x[k]) + ' nemá být');
      });
    });
    return out;
  }
  function check(plan, e) {
    const spec = plan.events[e.event], out = [];
    if (!spec) return ['událost ' + e.event + ' v plánu není'];
    [['event_params', spec.params || {}], ['ecommerce', spec.ecommerce || {}]].forEach(([part, rules]) => {
      const data = e[part] || {}, need = rules.required || [], may = rules.optional || [];
      need.forEach(k => { if (empty(data[k])) out.push('chybí ' + k); });
      Object.keys(data).forEach(k => {
        const rule = plan.params[k], v = data[k];
        if (!need.includes(k) && !may.includes(k)) out.push(k + ' v plánu u téhle události není');
        else if (!fits(rule.type, v)) out.push(k + ' = ' + show(v) + ' nemá být');
        else if (rule.dimension && rule.type === 'string' && NUMERIC.test(v)) out.push(k + ' = ' + show(v) + ' vypadá jako číslo, GA4 by ho v přehledu přepsala');
      });
    });
    const ec = e.ecommerce || {}, list = ec.items || [];
    if ([ec, e.event_params || {}].some(x => 'value' in x && !('currency' in x))) out.push('value bez currency');
    out.push(...items(plan, list));
    if ('value' in ec && list.length && e.event !== 'refund' && list.every(x => 'price' in x)) {
      const total = Math.round(list.reduce((s, x) => s + x.price * ('quantity' in x ? x.quantity : 1), 0) * 100) / 100;
      if (Math.abs(total - ec.value) > 0.01) out.push('value ' + ec.value + ' není součet položek ' + total);
    }
    return out;
  }
  m.check = check;
  m.hits = [];
  if (!d.body && !d.addEventListener) return;          // zkouška pravidel mimo prohlížeč

  // ── co značky opravdu odeslaly ──
  /* GA4 posílá víc událostí najednou, každou na řádku těla požadavku, společné parametry jsou v adrese. */
  const ADS = /(^|\.)(googleadservices\.com|doubleclick\.net)$|^(www\.)?google\.[a-z.]+$/;
  function hit(url, body, at) {
    let u;
    try { u = new URL(String(url), location.href); } catch (e) { return; }
    let found = [];
    if (/\/g\/collect$/.test(u.pathname)) {
      const lines = typeof body === 'string' && body ? body.split(/\r?\n/) : [''];
      found = lines.map(line => {
        const p = new URLSearchParams(u.search);
        new URLSearchParams(line).forEach((v, k) => p.set(k, v));
        return { to: 'ga4', id: p.get('tid'), name: p.get('en') || '?', data: Object.fromEntries(p) };
      });
    } else if (ADS.test(u.hostname) && /\/(pagead|ccm|rmkt)\//.test(u.pathname)) {
      const p = Object.fromEntries(u.searchParams);
      found = [{ to: 'ads', id: (u.pathname.match(/\/(\d{6,})\//) || [])[1] || p.tid || '', data: p,
        name: p.label ? 'konverze ' + p.label + (p.value ? ', ' + p.value + ' ' + (p.currency_code || '') : '') : 'návštěva stránky' }];
    }
    found.forEach(x => { x.time = at || Date.now(); m.hits.push(x); if (ready) row(x); });
  }
  const wrap = (o, name, read) => {
    const old = o && o[name];
    if (typeof old === 'function') o[name] = function () { try { read.apply(null, arguments); } catch (e) { /* ladění nesmí měření zastavit */ } return old.apply(this, arguments); };
  };
  wrap(w, 'fetch', (x, init) => hit(x && x.url ? x.url : x, init && init.body));
  wrap(Navigator.prototype, 'sendBeacon', (url, body) => hit(url, body));
  // obrázky a skripty (Google Ads) ohlásí prohlížeč sám, až se načtou
  try {
    new PerformanceObserver(l => l.getEntries().forEach(x => { if (x.initiatorType === 'img' || x.initiatorType === 'script') hit(x.name, '', performance.timeOrigin + x.startTime); }))
      .observe({ type: 'resource', buffered: true });
  } catch (e) { /* starší prohlížeč ukáže jen GA4 */ }

  // ── panel ──
  const el = (tag, cls, text) => { const n = d.createElement(tag); if (cls) n.className = cls; if (text !== undefined) n.textContent = text; return n; };
  const host = el('div'), root = host.attachShadow({ mode: 'open' });
  const css = el('link');
  css.rel = 'stylesheet';
  const src = d.querySelector('script[src*="/ladeni.js"]').src, fresh = new URL(src).search;    // mimo paměť prohlížeče
  css.href = new URL('ladeni.css' + fresh, src).href;
  const box = el('section', 'box'), head = el('div', 'head'), info = el('dl', 'info'), rows = el('ol', 'rows');
  box.setAttribute('aria-label', 'Ladění měření');
  const button = (text, fn) => { const b = el('button', '', text); b.type = 'button'; b.addEventListener('click', fn); return b; };
  const SMALL = 'mereni:panel';                        // zavřený panel zůstane zavřený i na další stránce
  const small = on => { box.classList.toggle('is-small', on); fold.textContent = on ? 'Ukázat' : 'Skrýt'; };
  const fold = button('Skrýt', () => {
    small(!box.classList.contains('is-small'));
    try { sessionStorage.setItem(SMALL, JSON.stringify(box.classList.contains('is-small'))); } catch (e) { /* jen se příště otevře */ }
  });
  try { if (sessionStorage.getItem(SMALL) === 'true') small(true); } catch (e) { /* totéž */ }
  const copy = button('Kopírovat', () => navigator.clipboard.writeText(JSON.stringify({ url: location.href, consent: m.consent(),
    events: m.log, hits: m.hits }, null, 2)).then(() => { copy.textContent = 'Zkopírováno'; setTimeout(() => { copy.textContent = 'Kopírovat'; }, 2000); }));
  head.append(el('strong', '', 'Ladění měření'), button('Volba souhlasu', () => m.openConsent()), copy, fold, button('Ukončit', () => {
    const u = new URL(location.href);
    u.searchParams.set('mereni', 'konec');
    location.href = u.href;
  }));
  box.append(head, info, rows);
  root.append(css, box);

  let plan = null, ready = false;
  const clock = t => new Date(t).toLocaleTimeString('cs', { hour12: false });
  let ads = {};
  /* Řádek záznamu. Nejnovější je nahoře, po rozbalení ukáže celá data. Google Ads posílají totéž na víc adres, takové
     požadavky mají jeden řádek s počtem. */
  function row(x) {
    const sent = !!x.to, name = sent ? x.name : x.data.event, twin = x.to === 'ads' && ads[name];
    if (twin && x.time - twin.time < 5000) { twin.title.textContent = name + ' (' + (++twin.count) + '×)'; return; }
    const li = el('li', sent ? 'is-hit' : ''), more = el('details'), sum = el('summary');
    const bad = sent || !plan ? [] : check(plan, x.data);
    const state = sent ? (x.to === 'ga4' ? 'odesláno do Analytics' : 'odesláno do Ads') : bad.length ? 'nesedí s plánem' : x.sent ? 'v pořádku' : 'čeká na souhlas';
    if (bad.length) li.classList.add('is-bad');
    const title = el('b', '', name);
    if (x.to === 'ads') ads[name] = { title: title, time: x.time, count: 1 };
    sum.append(el('time', '', clock(x.time)), title, el('span', 'state', state));
    more.append(sum);
    bad.forEach(t => more.append(el('p', 'bad', t)));
    more.append(el('pre', '', JSON.stringify(x.data, null, 2)));
    li.append(more);
    if (!sent) x.row = () => { const s = li.querySelector('.state'); if (s.textContent === 'čeká na souhlas' && x.sent) s.textContent = 'v pořádku'; };
    rows.prepend(li);
  }

  const SAY = { analytics: { granted: 'měření povoleno', denied: 'měření zamítnuto' }, marketing: { granted: 'reklama povolena', denied: 'reklama zamítnuta' } };
  let before = '';
  const bar = d.querySelector('[data-mereni="consent"]');
  /* Stav nahoře. Co se mění bez události (volba souhlasu, načtení kontejneru), zjišťuje panel dvakrát za sekundu. Lištu
     souhlasu dole na stránce panel nezakrývá, dokud je vidět, drží se nahoře. */
  function status() {
    box.classList.toggle('is-top', !!bar && !bar.hidden);
    const c = m.config, on = m.consent(), used = c.consent.purposes;
    const any = used.some(p => on[p] === 'granted'), chosen = /(?:^|; )mereni_souhlas=/.test(d.cookie);
    const live = !!(w.google_tag_manager && w.google_tag_manager[c.container]);
    const lines = [
      ['Souhlas', chosen ? used.map(p => SAY[p][on[p]]).join(', ')
        : navigator.globalPrivacyControl ? 'prohlížeč sledování odmítá (GPC), web se neptá' : 'návštěvník se nerozhodl'],
      ['Kontejner', c.container + (live ? ' běží' : !any && c.consent.mode === 'basic' ? ' čeká na souhlas' : ' neběží: není publikovaný, nebo ho zastavil blokátor reklam')],
      ['Cíle', Object.values(c.layer.platforms).join(', ') || 'žádné ID']];
    const now = JSON.stringify(lines);
    m.log.forEach(x => x.row && x.row());
    if (now === before) return;
    before = now;
    info.replaceChildren(...lines.map(([k, v]) => { const g = el('div'); g.append(el('dt', '', k), el('dd', '', v)); return g; }));
  }

  fetch(new URL('plan.json' + fresh, src)).then(r => r.json()).catch(() => null).then(p => {
    plan = p;
    ready = true;
    m.log.concat(m.hits).sort((a, b) => a.time - b.time).forEach(row);
    d.addEventListener('mereni:event', e => row(e.detail));
    d.body.append(host);
    status();
    setInterval(status, 500);
  });
})();
