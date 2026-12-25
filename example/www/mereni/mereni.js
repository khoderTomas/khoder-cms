/* Měření na stránkách webu: datová vrstva v názvech GA4, souhlas návštěvníka a načtení Google Tag Manageru.
 * Co stránka je a co ukazuje, ví už build a píše to do HTML. Texty má stránka, skript žádné nemá.
 *
 * Stránka:  <script type="application/json" data-mereni="page">   nastavení a datová vrstva stránky, právě jednou v hlavičce
 *           <script type="application/json" data-mereni="event">  událost, která platí hned po zobrazení (view_item), taky v hlavičce
 * Výpis:    karta nese položku v atributu data-mereni-item (JSON). Zobrazená karta = view_item_list, klik na odkaz v ní = select_item.
 *           Do rozvržení stránky měření nic nepřidává.
 * Kontakt:  odkazy tel:, mailto: a WhatsApp hlásí contact_click samy, jiný odkaz s data-mereni-contact="<způsob>".
 * Výzva:    data-mereni-cta="<název>" na odkazu nebo tlačítku = select_content.
 * Formulář: <form data-mereni-form="<název>">. Začátek vyplňování pozná skript sám. Odeslání a chybu mu ohlásí formulář:
 *           form.dispatchEvent(new CustomEvent('form:sent', {bubbles: true, detail: {id, type, item, email, phone, value, params}}))
 *           a 'form:error' s detail.error. Poptávka se tak počítá, až když ji server přijal. id je její číslo ze serveru:
 *           lead_id z odpovědi poptávek (inquiries/api.php), u vlastního formuláře lead() z measurement/lib/boot.php.
 *           item je jen název z nabídky webu, text od zákazníka do měření nepatří. V params jsou parametry, o které web
 *           událost rozšířil (extend).
 * Prodej:   události prodej:* ze skriptu prodeje (prodej.js).
 * Souhlas:  <section data-mereni="consent" hidden> s částmi data-mereni-view="ask|settings", tlačítky
 *           data-mereni-choice="all|none|settings|selected" a poli data-mereni-purpose="analytics|marketing".
 *           Kdekoli na stránce data-mereni="consent-open" volbu znovu otevře.
 *
 * Bez souhlasu se Tag Manager nenačte a nic neodejde ani se neuloží (režim basic). Události čekají v paměti stránky
 * a odejdou, až je návštěvník povolí. V režimu advanced se kontejner načte hned se zamítnutým souhlasem.
 *
 * Do datové vrstvy jde vždy dvojice: vyčištění hodnot předchozí události a {event, event_id, event_params, ecommerce}.
 * Hodnoty jedné události se tak nikdy nepřenesou do další. Skriptům webu slouží window.mereni.event(název, parametry). */
(function () {
  'use strict';
  const d = document, w = window;
  const $ = (s, el) => (el || d).querySelector(s);
  const $$ = (s, el) => Array.from((el || d).querySelectorAll(s));
  const blocks = name => $$('script[type="application/json"][data-mereni="' + name + '"]').map(el => {
    try { return JSON.parse(el.textContent); } catch (e) { return null; }
  }).filter(Boolean);
  const cfg = blocks('page')[0];
  if (!cfg || (w.mereni && w.mereni.log)) return;      // prvek s id="mereni" je na window taky, za druhý běh se nepočítá

  const script = d.currentScript;
  const API = new URL('api.php', script ? script.src : location.origin + '/mereni/').href;
  const query = new URLSearchParams(location.search);
  const HOUR = 3600, DAY = 24 * HOUR;
  const now = () => Math.floor(Date.now() / 1000);
  const uid = () => {
    const a = new Uint8Array(12);
    crypto.getRandomValues(a);
    return Array.from(a, x => (x % 36).toString(36)).join('');
  };
  const cookie = {
    get(name) {
      try {
        const m = d.cookie.match('(?:^|; )' + name + '=([^;]*)');
        return m ? decodeURIComponent(m[1]) : '';
      } catch (e) { return ''; }                       // náhled v editoru (sandbox) cookies nemá
    },
    set(name, value, days) {
      try {
        d.cookie = name + '=' + encodeURIComponent(value) + '; path=/; max-age=' + Math.round(days * DAY) +
          '; samesite=lax' + (location.protocol === 'https:' ? '; secure' : '');
      } catch (e) { /* totéž */ }
    },
    /* Cookies značek sedí na nejvyšší doméně, kterou prohlížeč dovolí, maže se proto od hostitele nahoru. */
    drop(name) {
      const parts = location.hostname.split('.');
      [''].concat(parts.map((_, i) => '; domain=' + parts.slice(i).join('.'))).forEach(domain => {
        try { d.cookie = name + '=; path=/; max-age=0' + domain; } catch (e) { /* totéž */ }
      });
    },
    names() { try { return d.cookie.split('; ').map(x => x.split('=')[0]).filter(Boolean); } catch (e) { return []; } },
  };
  /* Paměť karty: ze kterého výpisu položka přišla. Jen se souhlasem. */
  const memory = {
    get(k) { try { return JSON.parse(sessionStorage.getItem('mereni:' + k)); } catch (e) { return null; } },
    set(k, v) { try { sessionStorage.setItem('mereni:' + k, JSON.stringify(v)); } catch (e) { /* bez paměti jen bez výpisu */ } },
    drop(k) { try { Object.keys(sessionStorage).filter(x => k ? x === 'mereni:' + k : x.startsWith('mereni:')).forEach(x => sessionStorage.removeItem(x)); } catch (e) { /* totéž */ } },
  };

  /* Odvolání, které server ještě nepřevzal (vypadlé spojení). Pošle se znovu na další stránce, jinak by server
     o konverzích návštěvníka dál psal do GA4. */
  const unsaid = {
    get() { try { return JSON.parse(localStorage.getItem('mereni:odvolani')); } catch (e) { return null; } },
    set(v) { try { if (v) localStorage.setItem('mereni:odvolani', JSON.stringify(v)); else localStorage.removeItem('mereni:odvolani'); } catch (e) { /* totéž */ } },
  };

  // ── souhlas ──
  const COOKIE = 'mereni_souhlas', SOURCE = 'mereni_zdroj', INTERNAL = 'mereni_interni';
  const SIGNALS = { analytics: ['analytics_storage'], marketing: ['ad_storage', 'ad_user_data', 'ad_personalization'] };
  /* Cookies značek podle účelu, kterému slouží. Čísla prokliků má Google pod stejnými jmény i v localStorage. */
  const TAGS = { analytics: /^(_ga$|_ga_|_gid$|_gat)/, marketing: /^(_gcl_|_gac_|_fbp$|_fbc$|_uet|_ttp$|_tt_)/ };
  const consent = cfg.consent;
  let choice = stored();

  /* Poslední volba z cookie 1.<revize>.<kdy>.<účely spojené pomlčkou>.<id>, ať ji návštěvník dal na jakékoli znění. */
  function last() {
    const p = cookie.get(COOKIE).split('.');
    return p[0] !== '1' || p.length < 4 ? null
      : { revision: Number(p[1]), time: Number(p[2]), purposes: p[3].split('-').filter(x => TAGS[x]), id: p[4] || '' };
  }
  /* Volba, která platí, nebo null. Souhlas platí jen pro znění, na které ho návštěvník dal, po změně revize se web zeptá
     znovu. Kdo odmítl, toho se nové znění netýká a neptáme se ho. */
  function stored() {
    const x = last();
    return !x || (x.purposes.length && x.revision !== consent.revision) ? null
      : { time: x.time, purposes: x.purposes.filter(p => consent.purposes.includes(p)), id: x.id };
  }
  const allowed = purpose => !!choice && choice.purposes.includes(purpose);
  function signals() {
    const out = {};
    Object.keys(SIGNALS).forEach(p => SIGNALS[p].forEach(s => { out[s] = allowed(p) ? 'granted' : 'denied'; }));
    return out;
  }

  // ── datová vrstva ──
  const layer = w.dataLayer = w.dataLayer || [];
  function gtag() { layer.push(arguments); }
  const log = [];                                      // co stránka naměřila, i když to neodešlo (ladění, zkoušky)
  let queue = [], open = false, loaded = false;

  const cut = (v, max) => typeof v === 'string' && v.length > max ? v.slice(0, max) : v;
  /* Bez prázdných hodnot a v délkách, které GA4 přijme. */
  function clean(o) {
    const out = {};
    Object.keys(o || {}).forEach(k => {
      const v = o[k];
      if (v === undefined || v === null || v === '' || (typeof v === 'number' && !isFinite(v))) return;
      out[k] = Array.isArray(v) ? v.map(x => x && typeof x === 'object' ? clean(x) : cut(x, 100)) : cut(v, 100);
    });
    return out;
  }
  /* ecommerce čistí null, jak to chce Google. U ostatních čte kontejner vnořené hodnoty a z null by Tag Manager místo
     prázdna vrátil false, parametr by pak odešel s hodnotou „false“. */
  const RESET = { ecommerce: null, event_params: undefined, user_data: undefined, server_side: undefined };
  function send(e) {
    layer.push(Object.assign({}, RESET));
    layer.push(e);
  }
  function event(name, params, ecommerce, extra) {
    const e = Object.assign({ event: name, event_id: uid() }, extra);
    if (params && Object.keys(clean(params)).length) e.event_params = clean(params);
    if (ecommerce) e.ecommerce = clean(ecommerce);
    log.push({ time: Date.now(), sent: open, data: e });
    d.dispatchEvent(new CustomEvent('mereni:event', { detail: log[log.length - 1] }));
    if (open) send(e); else queue.push(log[log.length - 1]);
    return e;
  }
  /* Konverze se stejným číslem se hlásí jednou, i když formulář odejde dvakrát nebo se stránka po platbě načte znovu. */
  const told = {};
  function first(key) {
    if (told[key] || memory.get(key)) return false;
    told[key] = true;
    if (allowed('analytics')) memory.set(key, true);
    return true;
  }
  function flush() {
    open = true;
    queue.splice(0).forEach(x => { x.sent = true; send(x.data); });
  }

  /* Adresa stránky i té předchozí pro měření: jen parametry, které k návštěvě patří. Číslo objednávky ani e-mail v ní
     neodejde. Čísla prokliků jdou ven jen se souhlasem s reklamou. Bez něj z nich zbude zdroj a druh návštěvy, jinak by ji
     GA4 podle odkazující stránky připsala neplacenému vyhledávání. */
  const KEEP = /^(utm_|q$)/, CLICK = /^(gclid|gbraid|wbraid|gad_.*|gclsrc|dclid|srsltid|fbclid|msclkid|ttclid|sznclid|sznaiid)$/;
  const PAID = { gclid: 'google', gbraid: 'google', wbraid: 'google', msclkid: 'bing', ttclid: 'tiktok', sznclid: 'seznam', sznaiid: 'seznam' };
  const click = (params, names) => names.filter(k => params.get(k))[0];
  function address(url) {
    const u = new URL(url || location.href), p = new URLSearchParams(), ads = allowed('marketing');
    const add = (v, k) => { if ((KEEP.test(k) || (ads && CLICK.test(k))) && !v.includes('@')) p.append(k, v); };
    u.searchParams.forEach(add);
    if (!url) {
      const came = allowed('analytics') ? entry : query, paid = click(came, Object.keys(PAID));
      if (came !== query) came.forEach(add);
      if (paid && !ads && !p.has('utm_source')) { p.append('utm_source', PAID[paid]); p.append('utm_medium', 'cpc'); }
    }
    return u.protocol + '//' + u.host + u.pathname + (String(p) ? '?' + p : '');
  }
  const host = url => { try { return new URL(url).hostname.replace(/^www\./, ''); } catch (e) { return ''; } };
  const own = host(location.href);
  const sameSite = h => h === own || h.endsWith('.' + own);
  const from = host(d.referrer);
  /* Parametry kampaně, se kterými návštěvník na web přišel. Kdo měření povolí až na druhé stránce, má je v adrese té
     předchozí a bez nich by z kampaně byla přímá návštěva. */
  const entry = (() => {
    if (!from || !sameSite(from) || cookie.get(SOURCE)) return query;
    const p = new URLSearchParams();
    new URL(d.referrer).searchParams.forEach((v, k) => { if (/^utm_/.test(k) || CLICK.test(k)) p.append(k, v); });
    return String(p) ? p : query;
  })();
  const gateway = (cfg.gateways || []).some(g => from === g || from.endsWith('.' + g));

  function context() {
    const page = Object.assign({}, cfg.layer.page, { page_location: address() });
    if (from) page.page_referrer = address(d.referrer);
    // návrat z platební brány není nový zdroj návštěvy: vlastní adresu GA4 za zdroj nebere
    if (gateway) page.page_referrer = location.origin + '/';
    const out = Object.assign({ datalayer_version: 1 }, cfg.layer, { page: page });
    if (cookie.get(INTERNAL)) out.traffic_type = 'internal';
    if (debug) out.debug_mode = true;
    return out;
  }

  /* Google Tag Manager. Mimo ostrou adresu webu (zkušební kopie, počítač vývojáře) se nenačte, jen v ladění. Ladicí
     panel musí běžet dřív než značky, jinak by jejich první požadavky neviděl. */
  let panel = null;
  function load() {
    if (loaded || !cfg.container || !(own === cfg.host || debug)) return;
    if (panel) { panel.then(() => { panel = null; load(); }); return; }
    loaded = true;
    layer.push({ 'gtm.start': Date.now(), event: 'gtm.js' });
    const s = d.createElement('script');
    s.async = true;
    s.src = (cfg.origin || 'https://www.googletagmanager.com') + '/gtm.js?id=' + cfg.container + (cfg.environment || '');
    d.head.appendChild(s);
  }

  // ── zdroj návštěvy ──
  /* První a poslední dotek pro poptávku a objednávku: odkud návštěvník přišel. Server ho k nim připíše, i když
     se platba nebo e-mail v GA4 neukáže. */
  const AI = { 'chatgpt.com': 'chatgpt', 'chat.openai.com': 'chatgpt', 'perplexity.ai': 'perplexity', 'gemini.google.com': 'gemini',
    'copilot.microsoft.com': 'copilot', 'claude.ai': 'claude' };
  const SEARCH = /^(google|bing|seznam|search\.seznam|duckduckgo|ecosia|yahoo|search\.yahoo|yandex)\./;
  const SOCIAL = /(^|\.)(facebook|instagram|threads|tiktok|pinterest|linkedin|youtube|x|twitter|t)\.(com|net|co|cz)$/;
  const CLICKS = Object.keys(PAID).concat('fbclid');
  function touch() {
    const t = {}, put = (k, v) => { if (v) t[k] = cut(v, 80); };
    const any = click(entry, CLICKS), paid = click(entry, Object.keys(PAID));
    if (entry.get('utm_source')) {
      put('s', entry.get('utm_source'));
      put('m', entry.get('utm_medium'));
    } else if (paid) {                                 // fbclid mají i neplacené odkazy
      put('s', PAID[paid]);
      put('m', 'cpc');
    } else if (from && !sameSite(from) && !gateway) {
      put('s', AI[from] || from.replace(/^(m|l|lm|out|search)\./, ''));
      put('m', AI[from] ? 'ai' : SEARCH.test(from) ? 'organic' : SOCIAL.test(from) ? 'social' : 'referral');
    } else return null;                                // přímá návštěva poslední známý zdroj nepřepíše
    put('c', entry.get('utm_campaign'));
    put('n', entry.get('utm_content'));
    if (any) t[any] = cut(entry.get(any), 200);
    t.p = cut(entry === query ? location.pathname : new URL(d.referrer).pathname, 80);
    t.t = now();
    return t;
  }
  function remember() {
    if (!allowed('analytics')) return;
    const text = cookie.get(SOURCE);
    let saved = {};
    try { saved = JSON.parse(text) || {}; } catch (e) { /* prázdnou nebo poškozenou nahradí nová */ }
    const fresh = t => t && now() - t.t < 90 * DAY ? t : null;
    // kdo měření povolil až uprostřed návštěvy, o tom odkazující stránka neřekne nic a zdroj zůstane neznámý
    const l = touch() || fresh(saved.l) || (from ? null : { s: 'direct', p: cut(location.pathname, 80), t: now() });
    if (!l) return;
    // čísla prokliků patří k souhlasu s reklamou, bez něj v cookie nezůstanou
    const next = JSON.stringify({ f: fresh(saved.f) || l, l: l }, (k, v) => CLICKS.includes(k) && !allowed('marketing') ? undefined : v);
    if (next !== text) cookie.set(SOURCE, next, 90);   // stejnou nepřepisovat, zkrátil by se jí život ze serveru
  }

  /* Serverová část webu. Bez ní platí, co uložil prohlížeč. */
  function tell(action, data) {
    return fetch(API + '?a=' + action, { method: 'POST', keepalive: true, headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ data: data || {} }) }).catch(() => null);
  }
  /* Udělá práci jednou: hned, když už jde, jinak za ms, nejpozději při odchodu ze stránky. */
  function soon(ready, ms, work) {
    let done = false;
    const run = () => { if (!done) { done = true; work(); } };
    if (ready()) { run(); return; }
    setTimeout(run, ms);
    w.addEventListener('pagehide', run, { once: true });
  }
  /* Ohlásí serveru, že konverzi prohlížeč naměřil, a jestli ji měl kdo odeslat: blokátor reklam Tag Manager nepustí. */
  function seen(kind, code) {
    if (!code || !(choice && choice.purposes.length)) return;
    const running = () => open && !!(w.google_tag_manager && w.google_tag_manager[cfg.container]);
    soon(running, 4000, () => tell('seen', { kind: kind, code: code, tags: running() }));
  }
  /* Prodlouží cookies měření ze serveru. Safari maže za sedm dní všechno, co uložil skript, a návštěvník by se po týdnu
     počítal jako nový. Stačí to jednou za návštěvu, jen cookie relace přepisuje značka GA4 s každou událostí, v Safari
     proto i při odchodu ze stránky. */
  const SAFARI = /^(?!.*(Chrome|Android)).*Safari/.test(navigator.userAgent);
  let kept = false;
  function keep() {
    if (kept) return;
    kept = true;
    if (!memory.get('kept')) soon(() => !!cookie.get('_ga'), 5000, () => { if (choice && choice.purposes.length) { memory.set('kept', true); tell('keep'); } });
    if (SAFARI) w.addEventListener('pagehide', () => { if (allowed('analytics')) tell('keep', { leaving: true }); });
  }

  // ── lišta souhlasu ──
  const box = $('[data-mereni="consent"]');
  let opener = null;
  const views = name => $$('[data-mereni-view]', box).forEach(n => { n.hidden = n.dataset.mereniView !== name; });
  function ask(name, by) {
    if (!box) return;
    opener = by || null;
    $$('[data-mereni-purpose]', box).forEach(n => { n.checked = allowed(n.dataset.mereniPurpose); });
    views(name);
    box.hidden = false;
    if (by) box.focus();
  }
  function hide() {
    if (!box) return;
    box.hidden = true;
    if (opener) opener.focus();
    opener = null;
  }
  /* Odvolání se pamatuje, dokud ho server nepřevezme. Nahradí ho jen další rozhodnutí pod stejným číslem souhlasu. */
  function announce(message, revokes) {
    const waiting = unsaid.get();
    if (revokes) unsaid.set(message); else if (waiting && waiting.id === message.id) unsaid.set(null);
    return tell('consent', message).then(r => { if (revokes && r && r.status !== 429 && r.status < 500) unsaid.set(null); });
  }
  /* Uklidí všechno, co v prohlížeči patří k nepovolenému účelu, i z doby před lištou nebo před změnou jejího znění. */
  function wipe(purpose) {
    cookie.names().filter(n => TAGS[purpose].test(n)).forEach(cookie.drop);
    try { Object.keys(localStorage).filter(k => TAGS[purpose].test(k)).forEach(k => localStorage.removeItem(k)); } catch (e) { /* bez úložiště není co mazat */ }
    if (purpose === 'marketing') { memory.drop('person'); return; }
    cookie.drop(SOURCE);
    memory.drop();
    if (debug) memory.set('debug', true);
  }
  function decide(purposes, how) {
    // co platilo předtím, říká cookie: na starší znění měl návštěvník povoleno taky a odmítnutím to odvolává
    const before = last() || { purposes: [], id: '' }, running = choice ? choice.purposes : [];
    const gone = p => !purposes.includes(p), revoked = before.purposes.filter(gone), stop = running.some(gone);
    const id = before.id || uid(), client = cookie.get('_ga').split('.').slice(-2).join('.');
    choice = { time: now(), purposes: purposes, id: purposes.length ? id : '' };
    cookie.set(COOKIE, ['1', consent.revision, choice.time, purposes.join('-') || '0', choice.id].join('.'),
      (purposes.length ? consent.months : consent.remind) * 30.4);
    if (stop) halt();
    Object.keys(TAGS).filter(gone).forEach(wipe);
    if (stop) remember(); else if (purposes.length) apply(purposes.filter(p => !running.includes(p)));
    hide();
    // odmítnutí se nijak neoznačí; odvolání nese číslo souhlasu, ke kterému patří, a číslo, na které má GA4 zapomenout.
    // automated: prohlížeč řídí program (zkouška webu, robot), jeho volba do přehledu souhlasů nepatří
    const message = { how: how, purposes: purposes, before: before.purposes, revision: consent.revision, time: choice.time,
      id: purposes.length || revoked.length ? id : '', client: revoked.includes('analytics') ? client : '',
      automated: navigator.webdriver === true };
    const sent = announce(message, revoked.length > 0);
    // server smaže i cookies, na které skript nevidí; stránka se pak načte znovu bez značek
    if (stop) Promise.race([sent, new Promise(ok => setTimeout(ok, 1500))]).then(() => location.reload());
  }
  /* Povolená volba na stránce, která už běží. Kontejner, který už běží, pustí značky nově povoleného účelu na událost
     consent_<účel>. Čerstvě načtený je pustí sám. */
  function apply(added) {
    gtag('consent', 'update', signals());
    remember();
    layer.push({ consent: state(), page: { page_location: address() } });
    if (loaded) added.forEach(p => layer.push({ event: 'consent_' + p }));
    load();
    if (!open) flush();
    keep();
  }
  /* Zastaví značky, které na stránce už běží. Vypnutí musí předejít změně souhlasu, jinak po ní GA4 ještě pošle ping.
     Události, které má GA4 připravené k odeslání, by odešly při opuštění stránky, i když je GA4 vypnutá, proto se
     požadavky na Google od té chvíle zahodí. */
  const GOOGLE = /(^|\.)(google-analytics\.com|doubleclick\.net|googleadservices\.com|googlesyndication\.com|google\.[a-z.]+)$/;
  function halt() {
    open = false;
    Object.keys(cfg.layer.platforms).forEach(k => { w['ga-disable-' + cfg.layer.platforms[k]] = true; });
    const google = url => { try { return GOOGLE.test(new URL(url.url || url, location.href).hostname); } catch (e) { return false; } };
    const fetch = w.fetch, beacon = navigator.sendBeacon;
    w.fetch = function (url) { return google(url) ? Promise.resolve(new Response(null, { status: 204 })) : fetch.apply(w, arguments); };
    if (beacon) navigator.sendBeacon = function (url) { return google(url) || beacon.apply(navigator, arguments); };
    gtag('consent', 'update', signals());
  }
  /* Volba z jiné karty platí i tady, stejně tak na stránce, kterou prohlížeč vrátil tlačítkem Zpět z paměti. */
  function recheck() {
    const before = choice, had = before ? before.purposes : [];
    choice = stored();
    if (!before === !choice && String(had) === String(choice ? choice.purposes : [])) return;
    if (choice) hide();
    if (had.some(p => !allowed(p))) { halt(); Object.keys(TAGS).filter(p => !allowed(p)).forEach(wipe); }
    else if (choice && choice.purposes.length) apply(choice.purposes.filter(p => !had.includes(p)));
  }
  d.addEventListener('visibilitychange', () => { if (!d.hidden) recheck(); });
  w.addEventListener('pageshow', e => { if (e.persisted) recheck(); });
  const state = () => {
    const out = {};
    Object.keys(SIGNALS).forEach(p => { out[p] = allowed(p) ? 'granted' : 'denied'; });
    return out;
  };
  d.addEventListener('click', e => {
    const button = e.target.closest('[data-mereni-choice], [data-mereni="consent-open"]');
    if (!button) return;
    e.preventDefault();
    const what = button.dataset.mereniChoice;
    if (!what) ask(consent.purposes.length > 1 ? 'settings' : 'ask', button);
    else if (what === 'settings') { views('settings'); const f = $('[data-mereni-view="settings"] input', box); if (f) f.focus(); }
    else if (what === 'all') decide(consent.purposes.slice(), 'all');
    else if (what === 'none') decide([], 'none');
    else decide($$('[data-mereni-purpose]:checked', box).map(n => n.dataset.mereniPurpose), 'selected');
  });
  d.addEventListener('keydown', e => { if (e.key === 'Escape' && box && !box.hidden && choice) hide(); });

  // ── položky a výpisy ──
  /* Výpis, ze kterého položka přišla, se drží u ní až do nákupu. */
  const list = id => memory.get('list:' + id);
  const listed = item => Object.assign({}, item, list(item.item_id) || {});
  const withLists = ecommerce => ecommerce && Object.assign({}, ecommerce, { items: (ecommerce.items || []).map(listed) });
  const read = card => { try { return JSON.parse(card.dataset.mereniItem); } catch (e) { return null; } };
  /* {item_list_id, item_list_name, items}: jméno výpisu patří k události, v položce by se jen opakovalo. */
  const inList = items => ({ item_list_id: items[0].item_list_id, item_list_name: items[0].item_list_name,
    items: items.map(x => { const y = Object.assign({}, x); delete y.item_list_id; delete y.item_list_name; return y; }) });

  /* Karta se počítá, až je z ní vidět aspoň polovina. Karty zobrazené krátce po sobě odejdou jednou událostí za výpis. */
  function lists() {
    const cards = $$('[data-mereni-item]');
    if (!cards.length || !('IntersectionObserver' in w)) return;
    let seen = [], timer = 0;
    const report = () => {
      clearTimeout(timer);
      const by = {};
      seen.splice(0).forEach(x => { (by[x.item_list_id] = by[x.item_list_id] || []).push(x); });
      Object.keys(by).forEach(k => event('view_item_list', null, inList(by[k])));
    };
    const io = new IntersectionObserver(found => {
      found.filter(x => x.isIntersecting).forEach(x => {
        io.unobserve(x.target);
        const item = read(x.target);
        if (item) seen.push(item);
      });
      clearTimeout(timer);
      if (seen.length) timer = setTimeout(report, 700);
    }, { threshold: .5 });
    cards.forEach(card => io.observe(card));
    d.addEventListener('visibilitychange', () => { if (d.hidden) report(); });
    d.addEventListener('click', e => {
      const card = e.target.closest('a') && e.target.closest('[data-mereni-item]'), item = card && read(card);
      if (!item) return;
      report();
      if (allowed('analytics')) memory.set('list:' + item.item_id,
        { item_list_id: item.item_list_id, item_list_name: item.item_list_name, index: item.index });
      event('select_item', null, inList([item]));
    });
  }

  // ── kontakty a výzvy ──
  const place = el => {
    const p = el.closest('[data-mereni-place], header, footer, main');
    return p ? p.dataset.mereniPlace || p.localName : '';
  };
  function contact(a) {
    if (a.dataset.mereniContact) return a.dataset.mereniContact;
    const url = a.getAttribute('href') || '';
    if (/^tel:/i.test(url)) return 'phone';
    if (/^mailto:/i.test(url)) return 'email';
    if (/^sms:/i.test(url)) return 'sms';
    return { 'wa.me': 'whatsapp', 'api.whatsapp.com': 'whatsapp', 'm.me': 'messenger', 'ig.me': 'instagram' }[host(a.href || '')] || '';
  }
  d.addEventListener('click', e => {
    const cta = e.target.closest('[data-mereni-cta]'), a = e.target.closest('a[href]');
    if (cta) event('select_content', { content_type: 'cta', content_id: cta.dataset.mereniCta, placement: place(cta) });
    const method = a && contact(a);
    if (method) event('contact_click', { contact_method: method, placement: place(a) });
  });

  // ── formuláře ──
  const formName = el => { const f = el && el.closest && el.closest('[data-mereni-form]'); return f ? f.dataset.mereniForm : ''; };
  const begun = {};
  d.addEventListener('input', e => {
    const name = formName(e.target);
    if (!name || begun[name]) return;
    begun[name] = true;
    event('form_start', { form_name: name });
  });
  d.addEventListener('form:error', e => event('form_error', Object.assign({}, (e.detail || {}).params, { form_name: formName(e.target), error: (e.detail || {}).error })));
  d.addEventListener('form:sent', async e => {
    const x = e.detail || {}, name = formName(e.target);
    if (x.id && !first('lead:' + x.id)) return;
    // bez hodnoty ani nula, v GA4 by snížila průměr. Google Ads místo prázdné hodnoty nulu dostane, řeší to nastavení akce
    const value = x.value || cfg.lead_value;
    event('generate_lead', Object.assign({}, x.params, { form_name: name, lead_type: x.type, lead_item: x.item, value: value,
      currency: value ? x.currency || cfg.currency : undefined }), null, Object.assign(x.id ? { event_id: 'lead.' + x.id } : {}, await person(x)));
    seen('lead', x.id);
  });

  /* Údaje pro rozšířené konverze: jen se souhlasem s reklamou a jen jako otisk, čitelný e-mail do datové vrstvy nejde.
     Tvar před otiskem určuje Google: malá písmena, u Gmailu bez teček a části za plusem, telefon s předvolbou. Telefon
     sám Google nespáruje, bez e-mailu proto nejde ven nic. */
  async function person(x) {
    if (!allowed('marketing') || !w.crypto || !crypto.subtle) return {};
    const hash = async v => Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256', new TextEncoder().encode(v))),
      b => b.toString(16).padStart(2, '0')).join('');
    let email = String(x.email || '').trim().toLowerCase();
    if (!/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(email)) return {};
    const gmail = email.match(/^([^+@]+)[^@]*@(gmail|googlemail)\.com$/);
    if (gmail) email = gmail[1].replace(/\./g, '') + '@' + gmail[2] + '.com';
    let phone = String(x.phone || '').replace(/[^\d+]/g, '').replace(/^00/, '+');
    if (/^\d{9}$/.test(phone)) phone = '+420' + phone;
    const out = { sha256_email_address: await hash(email) };
    if (/^\+\d{8,15}$/.test(phone)) out.sha256_phone_number = await hash(phone);
    return { user_data: out };
  }

  // ── prodej ──
  /* Objednávka nese v measurement hotové ecommerce ze serveru: prohlížeč i server tak hlásí stejná čísla. */
  const shop = (name, fn) => d.addEventListener('prodej:' + name, e => fn(e.detail || {}));
  shop('checkout', x => x.ecommerce && event('begin_checkout', null, withLists(x.ecommerce)));
  shop('shipping', x => x.ecommerce && event('add_shipping_info', null, withLists(x.ecommerce)));
  shop('payment', async x => {
    if (x.ecommerce) event('add_payment_info', null, x.ecommerce);
    const p = await person(x);
    if (p.user_data) memory.set('person', p.user_data);
  });
  shop('error', x => event('checkout_error', { error: x.error }));
  shop('paid', x => {
    const m = x.measurement, code = m && m.ecommerce.transaction_id;
    if (!m || x.test || !first('paid:' + code)) return;
    const data = memory.get('person');
    event('purchase', null, withLists(m.ecommerce), Object.assign({ event_id: m.event_id, server_side: m.server_side },
      data && allowed('marketing') ? { user_data: data } : {}));
    seen('order', code);
  });

  // ── začátek ──
  let debug = query.get('mereni') === 'ladeni' || !!memory.get('debug');
  if (query.get('mereni') === 'interni') { cookie.set(INTERNAL, '1', 365); tell('internal', { on: true }); }
  if (query.get('mereni') === 'verejne') { cookie.drop(INTERNAL); tell('internal', { on: false }); }
  if (query.get('mereni') === 'konec') { debug = false; memory.drop(); }
  if (debug) {
    memory.set('debug', true);
    const s = d.createElement('script');
    s.src = new URL('ladeni.js?' + now(), API).href;   // zkouší se poslední verze, ne ta z paměti prohlížeče
    panel = new Promise(ok => { s.onload = s.onerror = ok; });
    d.head.appendChild(s);
  }
  w.mereni = { event: event, log: log, config: cfg, consent: state, signals: signals, list: list, openConsent: () => ask('settings') };

  function start() {
    gtag('set', 'ads_data_redaction', true);           // zprávy bez souhlasu s reklamou nenesou číslo prokliku (režim advanced)
    gtag('consent', 'default', { ad_storage: 'denied', ad_user_data: 'denied', ad_personalization: 'denied', analytics_storage: 'denied' });
    if (choice) gtag('consent', 'update', signals());
    layer.push(Object.assign(context(), { consent: state() }));
    if (unsaid.get()) announce(unsaid.get(), true);
    const go = choice ? choice.purposes.length > 0 : false;
    if (go) { remember(); keep(); }
    if (go || consent.mode === 'advanced') { load(); flush(); }
    blocks('event').forEach(x => event(x.event, x.event_params, x.ecommerce && withLists(x.ecommerce)));
    lists();
    // volba platí i pro odmítnutí; prohlížeč se signálem GPC se bere jako odmítnutí a neptáme se
    if (!choice && consent.purposes.length && !navigator.globalPrivacyControl) ask('ask');
  }
  // stránku, kterou si prohlížeč připravil dopředu, měřit až ve chvíli, kdy ji návštěvník opravdu vidí
  if (d.prerendering) d.addEventListener('prerenderingchange', start, { once: true }); else start();
})();
