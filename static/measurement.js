/* Panel Měření (Khoder CMS, kostra stránky cms/app.py measurement_page). Data jdou ze tří míst a každé může chybět:
     data   /api/measurement             nastavení, plán a kontrola stránek z repa webu
     srv    /api/measurement/server      konverze, souhlasy a klíč z PHP části na webu, null = editor k ní nemá token
     box    /api/measurement/container   co je publikované u Googlu: kontejner a hotové kroky nastavení v GA4 a Google Ads
   srv a box čekají na síť, proto se berou zvlášť a do stránky se dokreslí (slot, paint). Pole nastavení se přitom
   nepřekreslují. Zásuvku, dialogy, hlášky a ikony sdílí s editor.js (window.KE), který se spouští až po tomhle
   souboru, proto čekání na DOMContentLoaded. */
document.addEventListener('DOMContentLoaded', function () {
  'use strict';

  var KE = window.KE, esc = KE.esc, ic = KE.ic, BASE = KE.meta('ke-base'), NB = String.fromCharCode(160);
  var ADMIN = KE.meta('ke-role') === 'admin', PUBLISH = KE.meta('ke-publish') === '1';
  var $ = function (s, r) { return (r || document).querySelector(s); };
  var $$ = function (s, r) { return Array.prototype.slice.call((r || document).querySelectorAll(s)); };
  var root = $('#mBody'), TABS = ['prehled', 'udalosti', 'nastaveni'];
  if (!root) return;
  var data = null, srv, box;                           // undefined = ještě se načítá
  var tab = TABS.indexOf(location.hash.slice(1)) < 0 ? TABS[0] : location.hash.slice(1), only = '', all = false;
  var draft = null, wrong = {};                        // rozepsané nastavení a chyby jeho polí

  var PLATFORM = {ga4: 'Google Analytics 4', google_ads: 'Google Ads'};
  // konverze, které jde hlásit reklamám
  var LABELS = [['purchase', 'Nákup'], ['generate_lead', 'Poptávka'], ['contact_click', 'Klik na kontakt']];
  // skupiny plánu v pořadí, jak návštěvník webem prochází
  var GROUPS = [
    ['Prohlížení nabídky', ['view_item_list', 'select_item', 'view_item']],
    ['Objednávka', ['begin_checkout', 'add_shipping_info', 'add_payment_info', 'purchase', 'refund', 'checkout_error']],
    ['Poptávka a kontakt', ['generate_lead', 'form_start', 'form_error', 'contact_click']],
    ['Výzvy', ['select_content']]];
  // kde konverze skončila: jméno, barva a stavy ze serveru
  var PARTS = [
    ['V Google Analytics', 'var(--slate)', ['sent']],
    ['Čeká na odeslání', 'var(--tone-warn-icon)', ['waiting']],
    ['Neodeslalo se', 'var(--err)', ['error']],
    ['Prohlížeč neodeslal', 'var(--chart-series-2)', ['blocked', 'lost']],
    ['Měření nepovolili', 'var(--line-3)', ['consent']]];
  var BOX = {
    ok: ['ok', 'Publikovaná verze# sedí s webem'],
    old: ['warn', 'Publikovaná verze# je starší než nastavení webu'],
    foreign: ['warn', 'Kontejner nemá značky z tohoto webu'],
    missing: ['err', 'Kontejner s tímto ID není publikovaný'],
    unreachable: ['off', 'Google teď neodpověděl']};
  var UNKNOWN = 'Google tohle ID nezná, zkontrolujte ho';
  // proč u konverze nevíme, odkud návštěvník přišel
  var WHY = {denied: 'nevíme, měření nepovolil', revoked: 'nevíme, souhlas odvolal', late: 'nevíme, měření povolil až během návštěvy'};

  /* ── čas, peníze a text ── */
  function time(iso) { return new Date(String(iso).replace(/([+-]\d\d)(\d\d)$/, '$1:$2')); }
  function when(iso) {
    var d = time(iso), n = data.now ? time(data.now) : new Date(), day = 864e5;
    var a = new Date(d.getFullYear(), d.getMonth(), d.getDate()), b = new Date(n.getFullYear(), n.getMonth(), n.getDate());
    var clock = d.getHours() + ':' + (d.getMinutes() < 10 ? '0' : '') + d.getMinutes(), ago = Math.round((b - a) / day);
    return (ago === 0 ? 'dnes' : ago === 1 ? 'včera' : d.getDate() + '.' + NB + (d.getMonth() + 1) + '.') + NB + clock;
  }
  function money(v, currency, exact) {
    var s = v.toLocaleString('cs-CZ', exact && v % 1 ? {minimumFractionDigits: 2, maximumFractionDigits: 2} : {maximumFractionDigits: 0});
    return s + NB + (currency === 'CZK' || !currency ? 'Kč' : currency);
  }
  function many(n, one, few, more) { return n.toLocaleString('cs-CZ') + NB + (n === 1 ? one : n > 1 && n < 5 ? few : more); }
  function pct(a, b) { return b ? Math.round(100 * a / b) : 0; }
  function sum(o) { return Object.keys(o).reduce(function (n, k) { return n + o[k]; }, 0); }
  function part(n, p) { return p[2].reduce(function (s, k) { return s + (n[k] || 0); }, 0); }
  function mark(kind, text) {
    var icon = {ok: 'circle-check', warn: 'triangle-alert', err: 'circle-alert', off: 'circle-dashed'}[kind];
    return '<span class="m-st m-st--' + kind + '">' + ic(icon) + '<span>' + text + '</span></span>';
  }
  function published(full) {
    var c = box === undefined ? null : BOX[box.state] || BOX.unreachable;
    return c ? mark(c[0], c[1].replace('#', full && box.version ? NB + esc(box.version) : '')) : mark('off', 'Ověřuje se');
  }
  function busy(b, on) { if (b && b.isConnected) { b.disabled = on; b.setAttribute('aria-busy', String(on)); } }
  function button(text, attrs, icon, cls) {
    return '<button class="k-btn k-btn--' + (cls || 'secondary') + ' k-btn--sm" type="button" ' + attrs + '>' + (icon ? ic(icon) : '') + text + '</button>';
  }

  /* ── karta a její prázdné stavy ── */
  function card(id, title, meta, body) {
    return '<section class="k-card" aria-labelledby="h-' + id + '"><div class="k-card__head k-card__head--bd"><h2 class="k-card__title" id="h-' + id + '">' + title + '</h2>'
      + (meta ? '<span class="k-card__meta">' + meta + '</span>' : '') + '</div>' + body + '</section>';
  }
  function state(icon, title, desc, action, err) {
    return '<div class="k-state' + (err ? ' k-state--err' : '') + '"><span class="k-state__icon">' + ic(icon) + '</span><h2 class="k-state__title">' + title + '</h2>'
      + '<p class="k-state__desc">' + desc + '</p>' + (action ? '<div class="k-state__actions">' + action + '</div>' : '') + '</div>';
  }
  function loading() { return '<section class="k-card"><div class="m-load"><span class="k-skel k-skel--block"></span></div></section>'; }

  /* ── cesta dat ── */
  function has(name) { return !data.on || !!data.pages.events[name]; }
  function path() {
    var p = data.pages, bad = p.problems.length, con = srv && srv.consent, asked = con ? con.granted + con.denied : 0;
    var step = function (icon, title, big, sub, st) {
      var kind = /m-st--(warn|err)/.exec(st);
      return '<li class="m-step' + (kind ? ' m-step--' + kind[1] : '') + '"><h3>' + ic(icon) + title + '</h3><b>' + big + '</b>'
        + (sub ? '<span class="m-sub">' + sub + '</span>' : '') + st + '</li>';
    };
    var out = step('globe', 'Web', many(p.total, 'stránka', 'stránky', 'stránek') + ' s datovou vrstvou', many(p.used, 'událost', 'události', 'událostí') + ' podle plánu',
      bad ? mark('err', many(bad, 'chyba', 'chyby', 'chyb') + ' proti plánu') : mark('ok', 'Všechno sedí s plánem'));
    out += step('shield-check', 'Souhlas', asked ? pct(con.granted, asked) + NB + '% měření povolilo' : con ? 'Zatím bez rozhodnutí' : 'Lišta se ptá na měření' + (data.purposes.length > 1 ? ' a reklamu' : ''),
      asked ? many(asked, 'rozhodnutí', 'rozhodnutí', 'rozhodnutí') + ' za ' + srv.days + ' dní' : '',
      mark(asked ? 'ok' : 'off', data.settings.consent.mode === 'basic' ? 'Bez povolení se nic neodesílá' : 'Bez povolení odejde zpráva bez cookies'));
    out += step('layers', 'Google Tag Manager', '<span class="k-mono">' + esc(data.settings.container) + '</span>',
      box && box.version ? 'verze ' + esc(box.version) : 'Consent Mode v2', published());
    var ends = Object.keys(data.platforms).map(function (k) {
      return '<div class="m-end"><h3>' + ic(k === 'ga4' ? 'chart-column' : 'mouse-pointer-click') + PLATFORM[k] + '</h3><b class="k-mono">' + esc(data.platforms[k]) + '</b>'
        + (box && (box.unknown || []).indexOf(k) > -1 ? mark('err', UNKNOWN) : k === 'ga4' ? analytics() + remains(data.ga4) : ads() + remains(data.ads)) + '</div>';
    });
    if (ends.length) out += '<li class="m-ends' + (ends.length === 1 ? ' m-ends--1' : '') + '">' + ends.join('') + '</li>';
    return card('path', 'Kudy data jdou', box && box.checked ? 'ověřeno ' + when(box.checked) : '', '<ul class="m-path">' + out + '</ul>');
  }
  function analytics() {
    if (srv === undefined) return mark('off', 'Ověřuje se');
    if (!srv || srv.error) return mark('off', 'Konverze ze serveru teď nevidíme');
    if (srv.totals.error) return mark('err', many(srv.totals.error, 'konverze se neodeslala', 'konverze se neodeslaly', 'konverzí se neodeslalo'));
    if (data.selling && !srv.key) return mark('warn', 'Chybí klíč pro nákupy ze serveru');
    return mark('ok', srv.last ? 'Poslední konverze ' + when(srv.last) : 'Čeká na první konverzi');
  }
  function ads() {
    var on = LABELS.filter(function (x) { return (data.settings.google_ads.labels || {})[x[0]]; }).map(function (x) { return x[1].toLowerCase(); });
    return on.length ? mark('ok', 'Hlásí se ' + on.join(', ').replace(/, ([^,]*)$/, ' a $1')) : mark('warn', 'Chybí štítky konverzí');
  }

  /* Třetí hodnota kroku je klíč do box.checks: co o nastavení účtu prozradí veřejná knihovna Googlu. Bez ní nevíme. */
  function done(step) { return step[2] && box && box.checks ? box.checks[step[2]] : undefined; }
  function remains(list) {
    var n = list.reduce(function (n, s) { return n + s.items.filter(function (x) { return done(x) === false; }).length; }, 0);
    return n ? '<button class="k-link" type="button" data-go="nastaveni">V účtu zbývá nastavit ' + many(n, 'věc', 'věci', 'věcí') + '</button>' : '';
  }

  /* ── konverze ── */
  function source(s, why) {
    if (!s) return '<span class="m-sub">' + (WHY[why] || WHY.denied) + '</span>';
    var name = s.s === 'direct' ? 'přímá návštěva' : esc(s.s) + (s.m ? ' / ' + esc(s.m) : '');
    return name + (s.c ? '<span class="m-sub">' + esc(s.c) + '</span>' : '');
  }
  function sent(x, denied) {
    if (x.state === 'sent') return mark('ok', x.via === 'server' ? 'Odeslal server' : 'Odeslal prohlížeč');
    if (x.state === 'waiting') return mark('warn', x.at ? 'Čeká, další pokus ' + when(x.at) : esc(x.note));
    if (x.state === 'error') return mark('err', esc(x.note || 'Neodeslalo se'));
    if (x.state === 'blocked') return mark('off', 'Značky zastavil blokátor');
    if (x.state === 'lost') return mark('off', 'Prohlížeč se neohlásil');
    return mark('off', esc(x.note || denied));
  }
  /* Den po dni: sloupec na den, díly podle toho, kde konverze skončila. Prázdné místo ukáže den, kdy měření vypadlo. */
  function days(list) {
    var max = Math.max.apply(null, list.map(function (x) { return sum(x.n); }).concat(1));
    var label = function (iso) { var p = iso.split('-'); return +p[2] + '.' + NB + +p[1] + '.'; };
    return '<div class="m-days" style="--max:' + max + '">' + list.map(function (x, i) {
      var on = PARTS.filter(function (p) { return part(x.n, p); });
      var tip = label(x.day) + ': ' + (on.map(function (p) { return p[0].charAt(0).toLowerCase() + p[0].slice(1) + ' ' + part(x.n, p); }).join(', ') || 'bez konverzí');
      return '<span class="m-day" tabindex="0" aria-label="' + esc(tip) + '" data-tip="' + esc(tip) + '">' + on.map(function (p) {
        return '<i style="--n:' + part(x.n, p) + ';--c:' + p[1] + '"></i>';
      }).join('') + ((list.length - 1 - i) % 7 === 0 ? '<small>' + label(x.day) + '</small>' : '') + '</span>';
    }).join('') + '</div>';
  }
  function trial(x) {
    return x.trial ? '<span class="m-sub">' + (x.trial === 'test' ? 'zkušební' : 'z interního provozu') + ', do součtů nejde</span>' : '';
  }
  function conversions() {
    var t = srv.totals, n = sum(t);
    var rows = srv.conversions.filter(function (x) { return !only || x.kind === only; }), shown = all ? rows : rows.slice(0, 8);
    var key = PARTS.filter(function (p) { return part(t, p); }).map(function (p) { return '<li><i style="--c:' + p[1] + '"></i>' + p[0] + ' <b>' + part(t, p) + '</b></li>'; }).join('');
    var seg = [['', 'Vše'], ['order', 'Objednávky'], ['lead', 'Poptávky']].map(function (x) {
      var c = srv.conversions.filter(function (y) { return !x[0] || y.kind === x[0]; }).length;
      return '<button class="k-seg__opt" type="button" role="radio" aria-checked="' + (only === x[0]) + '" data-only="' + x[0] + '">' + x[1] + ' <span class="k-seg__count">' + c + '</span></button>';
    }).join('');
    return card('conv', 'Konverze', 'posledních ' + srv.days + ' dní',
      (n ? '<div class="m-cover"><p>Google Analytics zná ' + pct(t.sent || 0, n) + NB + '% konverzí</p><ul class="m-key">' + key + '</ul>' + days(srv.by_day) + '</div>' : '')
      + '<div class="k-fbar k-fbar--card"><div class="k-seg" role="radiogroup" aria-label="Které konverze">' + seg + '</div></div>'
      + '<div class="k-card__table"><table class="k-table m-list"><thead><tr><th>Kdy</th><th>Co</th><th class="is-num">Hodnota</th><th class="m-opt">Odkud přišel</th><th>Google Analytics</th></tr></thead><tbody>'
      + shown.map(function (x) {
        return '<tr data-id="' + esc(x.id) + '"' + (x.trial ? ' class="is-trial"' : '') + '><td class="m-when">' + when(x.at) + '</td><td class="is-wrap m-what"><button class="m-open" type="button">' + esc(x.title) + '</button>'
          + '<span class="m-sub">' + (x.kind === 'order' ? 'Objednávka ' : 'Poptávka ') + esc(x.id) + '</span></td><td class="is-num">' + (x.value === null ? '–' : money(x.value, x.currency))
          + (x.refund ? '<span class="m-sub">vráceno ' + money(x.refund, x.currency) + '</span>' : '') + '</td>'
          + '<td class="m-opt is-wrap">' + source(x.source, x.unknown) + '</td><td class="m-ga is-wrap">' + sent(x.ga4, 'Měření nepovolil') + trial(x) + '</td></tr>';
      }).join('') + '</tbody></table></div>'
      + (rows.length > shown.length ? '<div class="m-foot">' + button('Zobrazit všech ' + rows.length, 'data-all', '', 'ghost') + '</div>' : ''));
  }
  function sources() {
    if (!srv.sources.length) return '';
    var max = Math.max.apply(null, srv.sources.map(function (x) { return x.count; }));
    return card('src', 'Odkud konverze přišly', '', '<ul class="m-src">' + srv.sources.map(function (x) {
      var name = x.s === null ? 'neznámý zdroj' : x.s === 'direct' ? 'přímá návštěva' : esc(x.s) + (x.m ? ' / ' + esc(x.m) : '');
      return '<li><b>' + name + '</b><span>' + x.count + '</span><em><i style="--w:' + pct(x.count, max) + '%' + (x.s === null ? ';--c:var(--line-3)' : '') + '"></i></em></li>';
    }).join('') + '</ul>');
  }
  function choices() {
    var c = srv.consent, n = c.granted + c.denied;
    if (!n) return '';
    var row = function (name, v, color) {
      return '<li><b>' + name + '</b><span>' + pct(v, n) + NB + '%</span><em><i style="--w:' + pct(v, n) + '%;--c:' + color + '"></i></em></li>';
    };
    return card('con', 'Rozhodnutí v liště', c.revoked ? many(c.revoked, 'odvolání', 'odvolání', 'odvolání') : '', '<ul class="m-src">'
      + (data.purposes.length > 1 ? row('Měření i reklama', c.both, 'var(--slate)') + row('Jen jedno z toho', c.granted - c.both, 'var(--slate)') : row('Povolili', c.granted, 'var(--slate)'))
      + row('Odmítli', c.denied, 'var(--line-3)') + '</ul>');
  }
  /* Kdo souhlas odvolal, toho zná web i GA4. Web ho zapomněl sám, v GA4 maže člověk a tady to potvrdí. */
  function withdrawn() {
    var ids = srv.consent.forget;
    if (!ids.length) return '';
    return card('gone', 'Smazat v Google Analytics', '', '<div class="m-gone"><p>'
      + (ids.length === 1 ? 'Návštěvník souhlas odvolal. Najděte ho' : many(ids.length, '', 'návštěvníci souhlas odvolali', 'návštěvníků souhlas odvolalo') + '. Najděte je')
      + ' v Průzkumech podle čísla a smažte.</p><ul>' + ids.map(function (x) { return '<li class="k-mono">' + esc(x) + '</li>'; }).join('') + '</ul>'
      + (ADMIN ? button('Už je to smazané', 'data-forgotten') : '') + '</div>');
  }
  function conv() {
    if (srv === undefined) return loading();
    if (!srv) return '<section class="k-card">' + state('plug', 'Konverze se ukážou, až editor uvidí na server webu',
      'Pro správce: proměnná CMS_MEASUREMENT_TOKEN má nést stejný token jako nastavení měření na serveru.') + '</section>';
    if (srv.error) return '<section class="k-card">' + state('circle-alert', 'Konverze se nepodařilo načíst', esc(srv.error), button('Zkusit znovu', 'data-again', 'refresh-cw'), true) + '</section>';
    var aside = withdrawn() + sources() + choices();
    var main = srv.conversions.length ? conversions() : '<section class="k-card">' + state('chart-line', 'Zatím žádná konverze',
      (data.selling ? 'Až někdo zaplatí objednávku nebo odešle poptávku' : 'Až někdo odešle poptávku') + ', uvidíte tu, odkud přišel a jestli o tom Google Analytics ví.') + '</section>';
    return aside ? '<div class="k-cols k-cols--aside">' + main + '<div class="k-stack">' + aside + '</div></div>' : main;
  }
  function overview() {
    if (data.on) return slot('path', 'srv box') + slot('conv', 'srv');
    return '<section class="k-card">' + state('chart-line', 'Web zatím nic neměří',
      'Vyplňte ID kontejneru Google Tag Manageru a Google Analytics. Měřit začne s další publikací, lištu souhlasu ukáže web sám.',
      '<button class="k-btn k-btn--primary" type="button" data-go="nastaveni">Otevřít nastavení</button>') + '</section>' + slot('left', 'srv');
  }
  /* Kdo souhlas odvolal, má právo na výmaz i na webu, který už neměří. */
  function left() { return srv && srv.consent ? withdrawn() : ''; }

  /* ── události ── */
  function where(name) {
    var p = data.pages.events[name];
    if (!p) return '<span class="is-off">web ji nemá</span>';
    if (p.server) return 'server webu';
    if (p.script) return 'skripty webu';
    return p.all ? 'celý web' : many(p.pages.length, 'stránka', 'stránky', 'stránek');
  }
  function targets(name) {
    var out = [];
    if (data.platforms.ga4) out.push('GA4');
    if (data.platforms.google_ads && (data.settings.google_ads.labels || {})[name]) out.push('Google Ads');
    return out.join(', ');
  }
  function events() {
    var known = [].concat.apply([], GROUPS.map(function (g) { return g[1]; }));
    var own = Object.keys(data.plan.events).filter(function (k) { return known.indexOf(k) < 0; });
    var groups = GROUPS.concat(own.length ? [['Vlastní události webu', own]] : []);
    return card('ev', 'Co web měří', 'jména a parametry podle Google Analytics 4',
      '<div class="k-card__table"><table class="k-table m-ev"><thead><tr><th>Událost</th><th>Kdy odejde</th><th class="m-opt">Kde na webu</th><th class="m-opt">Kam</th></tr></thead><tbody>'
      + groups.map(function (g) {
        return '<tr class="m-group"><th colspan="4" scope="colgroup">' + g[0] + '</th></tr>' + g[1].filter(function (k) { return data.plan.events[k]; }).map(function (k) {
          var e = data.plan.events[k];
          return '<tr data-ev="' + k + '"><td><button class="m-open k-mono" type="button">' + k + '</button>' + (e.key_event ? '<span class="m-sub">klíčová událost</span>' : '') + '</td><td class="is-wrap">' + esc(e.when)
            + '</td><td class="m-opt">' + where(k) + '</td><td class="m-opt">' + targets(k) + '</td></tr>';
        }).join('');
      }).join('') + '</tbody></table></div>');
  }
  function code(o) {
    return esc(JSON.stringify(o, null, 2)).replace(/&quot;([^&]*?)&quot;(:)/g, '<span class="k">$1</span>$2').replace(/&quot;(.*?)&quot;/g, '<span class="s">"$1"</span>');
  }
  function eventSheet(name) {
    var e = data.plan.events[name], p = data.plan.params, item = data.plan.item, b = KE.sheet(name, {cls: 'm-sheet k-drawer--lg'});
    var rows = [], sample = data.samples && data.samples[name];
    [e.params, e.ecommerce].forEach(function (r) {
      ['required', 'optional'].forEach(function (k) { ((r || {})[k] || []).forEach(function (x) { rows.push([x, p[x].label, k === 'optional']); }); });
    });
    var table = function (list) {
      return '<table class="m-params">' + list.map(function (r) { return '<tr><td class="k-mono">' + r[0] + '</td><td>' + esc(r[1]) + (r[2] ? ', nepovinné' : '') + '</td></tr>'; }).join('') + '</table>';
    };
    b.innerHTML = '<div class="k-block"><p class="m-text"><b>' + esc(e.when) + '</b></p><p class="m-text m-text--why">' + esc(e.why) + '</p></div>'
      + (sample ? '<div class="k-block"><h3 class="m-sec">V datové vrstvě</h3><pre class="m-code">dataLayer.push(' + code(sample) + ')</pre></div>' : '')
      + (rows.length ? '<div class="k-block"><h3 class="m-sec">Parametry</h3>' + table(rows) + '</div>' : '')
      + (rows.some(function (r) { return r[0] === 'items'; }) ? '<div class="k-block"><h3 class="m-sec">Položka</h3>'
        + table(Object.keys(item).map(function (k) { return [k, item[k].label, !item[k].required]; })) + '</div>' : '');
  }
  function conversionSheet(id) {
    var x = srv.conversions.filter(function (y) { return y.id === id; })[0], b = KE.sheet((x.kind === 'order' ? 'Objednávka ' : 'Poptávka ') + x.id, {cls: 'm-sheet k-drawer--lg'});
    var dl = function (rows) { return '<dl class="k-dl">' + rows.filter(Boolean).map(function (r) { return '<dt>' + r[0] + '</dt><dd>' + r[1] + '</dd>'; }).join('') + '</dl>'; };
    var touch = function (t) { return t ? source(t) + '<span class="m-sub">' + when(t.t) + (t.p ? ', ' + esc(t.p) : '') + '</span>' : WHY[x.unknown] || WHY.denied; };
    var page = KE.meta(x.kind === 'order' ? 'ke-orders' : 'ke-inquiries');       // přehled, který tenhle člověk v editoru vidí
    b.innerHTML = '<div class="k-block">' + dl([['Co', esc(x.title) + trial(x)], x.value === null ? null : ['Hodnota', money(x.value, x.currency, true) + (x.kind === 'order' ? ' bez DPH' : '')],
      x.refund ? ['Vráceno', money(x.refund, x.currency, true)] : null, ['Kdy', when(x.at)]])
      + (page && x.record ? '<a class="k-btn k-btn--secondary k-btn--sm" href="' + esc(page + '?' + (x.kind === 'order' ? 'code' : 'id') + '=' + encodeURIComponent(x.record)) + '">'
        + ic('external-link') + (x.kind === 'order' ? 'Otevřít objednávku' : 'Otevřít poptávku') + '</a>' : '') + '</div>'
      + '<div class="k-block"><h3 class="m-sec">Odkud přišel</h3>' + dl([['První návštěva', touch(x.first)], ['Poslední zdroj', touch(x.source)]]) + '</div>'
      + '<div class="k-block"><h3 class="m-sec">Kam to odešlo</h3>' + dl([['Google Analytics 4', sent(x.ga4, 'Měření nepovolil')],
        data.platforms.google_ads ? ['Google Ads', sent(x.ads, x.source || x.unknown === 'late' ? 'Reklamu nepovolil' : 'Měření nepovolil')] : null]) + '</div>'
      + (x.payload ? '<div class="k-block"><h3 class="m-sec">Co odeslal server</h3><pre class="m-code">' + code(x.payload) + '</pre></div>' : '');
  }

  /* ── nastavení ──
     Pole žijí v draft jako ploché hodnoty. form() je z nastavení webu vyrobí, values() je zase složí pro server. */
  var RULES = {
    container: [/^GTM-[A-Z0-9]{4,10}$/, 'ID kontejneru začíná GTM-. V Tag Manageru je nahoře vedle jména účtu.'],
    ga4: [/^G-[A-Z0-9]{6,14}$/, 'Měřicí ID začíná G-. V Google Analytics je u datového streamu webu.'],
    ads: [/^AW-\d{6,14}$/, 'ID účtu začíná AW-. Google Ads ho ukáže u konverzní akce, když si necháte vypsat značku.']};
  var LABEL = /^[A-Za-z0-9_-]{6,40}$/;
  function form(s) {
    var a = s.google_ads || {}, l = a.labels || {};
    var f = {container: s.container || '', ga4: s.ga4 || '', ads: a.id || '', lead_value: s.lead_value ? String(s.lead_value).replace('.', ',') : '', mode: s.consent.mode};
    LABELS.forEach(function (x) { f[x[0]] = l[x[0]] || ''; });
    return f;
  }
  function amount(v) { return v === '' ? null : Number(v.replace(/\s/g, '').replace(',', '.')); }
  function values(f) {
    var labels = {};
    LABELS.forEach(function (x) { if (f[x[0]]) labels[x[0]] = f[x[0]]; });
    return {container: f.container, ga4: f.ga4, google_ads: f.ads ? {id: f.ads, labels: labels} : null, lead_value: amount(f.lead_value), mode: f.mode};
  }
  function check(f) {
    var out = {};
    Object.keys(RULES).forEach(function (k) { if (f[k] && !RULES[k][0].test(f[k])) out[k] = RULES[k][1]; });
    if (!f.container && (f.ga4 || f.ads)) out.container = 'Bez kontejneru se nic neměří. Doplňte ho, nebo vymažte i ostatní ID.';
    else if (f.container && !f.ga4) out.ga4 = 'Bez Google Analytics web nemá co měřit. Doplňte měřicí ID, nebo vymažte i ostatní ID.';
    LABELS.forEach(function (x) {
      if (f[x[0]] && !LABEL.test(f[x[0]])) out[x[0]] = 'Štítek je část značky za lomítkem, třeba AW-123456789/štítek.';
      else if (f[x[0]] && !f.ads) out.ads = 'Ke štítkům patří i ID účtu.';
    });
    if (f.lead_value !== '' && !(amount(f.lead_value) > 0)) out.lead_value = 'Napište částku v korunách, třeba 1500.';
    return out;
  }
  function dirty() {
    var saved = data && form(data.settings);
    return !!saved && !!draft && Object.keys(saved).some(function (k) { return saved[k] !== draft[k]; });
  }
  function row(label, hint, control) {
    return '<div class="k-frow"><div><div class="k-frow__label">' + label + '</div>' + (hint ? '<div class="k-frow__hint">' + hint + '</div>' : '') + '</div><div class="k-frow__control">' + control + '</div></div>';
  }
  function input(key, label, placeholder) {
    return '<input class="k-input m-in k-mono" data-key="' + key + '" value="' + esc(draft[key]) + '" placeholder="' + placeholder + '" aria-label="' + label + '" aria-describedby="e-' + key + '" autocomplete="off" spellcheck="false"' + (ADMIN ? '' : ' readonly') + '>';
  }
  function error(key) { return '<span class="k-field__error" id="e-' + key + '" data-err="' + key + '" role="alert" hidden></span>'; }
  function setup() {
    var labels = LABELS.filter(function (x) { return draft[x[0]] || (x[0] === 'purchase' ? data.selling : has(x[0])); });
    var ids = row('Google Tag Manager', 'Kontejner, přes který web posílá data dál.', input('container', 'ID kontejneru Google Tag Manageru', 'GTM-XXXXXXX') + error('container'))
      + row('Google Analytics 4', 'Měřicí ID datového streamu webu.', input('ga4', 'Měřicí ID Google Analytics', 'G-XXXXXXXXXX') + error('ga4'))
      + (data.selling && data.on ? row('Klíč pro odeslání ze serveru', 'Díky němu se nákup počítá, i když zákazník po zaplacení zavře okno. Uložený je jen na serveru webu.', slot('key', 'srv', 'm-key-row')) : '')
      + row('Google Ads', 'Štítek ukazuje Google Ads u konverzní akce. Konverze bez štítku se nehlásí.',
        [['ads', 'Účet', 'AW-XXXXXXXXX']].concat(labels.map(function (x) { return [x[0], x[1], 'štítek']; })).map(function (x) {
          return '<div class="k-field"><span class="k-field__label">' + x[1] + '</span>' + input(x[0], 'Google Ads: ' + x[1].toLowerCase(), x[2]) + error(x[0]) + '</div>';
        }).join(''))
      + (has('generate_lead') || draft.lead_value ? row('Hodnota poptávky', 'Kolik průměrně vynese jedna poptávka. Reklamy podle ní poznají, kolik smí stát.',
        '<span class="k-input k-affix m-in--sm"><input data-key="lead_value" inputmode="decimal" value="' + esc(draft.lead_value) + '" aria-label="Hodnota poptávky" aria-describedby="e-lead_value"' + (ADMIN ? '' : ' readonly') + '><span class="k-affix__unit">Kč</span></span>' + error('lead_value')) : '');
    var mode = function (v, title, text) {
      return '<label><input class="k-radio" type="radio" name="mode" value="' + v + '"' + (draft.mode === v ? ' checked' : '') + (ADMIN ? '' : ' disabled') + '><b>' + title + '</b><span>' + text + '</span></label>';
    };
    var con = row('Než návštěvník rozhodne', 'Režim souhlasu Google (Consent Mode v2).', '<div class="m-pick" role="radiogroup" aria-label="Režim souhlasu">'
        + mode('basic', 'Nic se neodesílá', 'Tag Manager se načte až po povolení. Kdo měření odmítne, v datech není.')
        + mode('advanced', 'Odejde zpráva bez cookies', 'Google dostane adresu stránky, IP adresu a prohlížeč a chybějící konverze dopočítá. Smysl má od tisíce událostí denně a zásady webu to musí říct.') + '</div>')
      + (data.on ? row('Zeptat se znovu', 'Lišta se ukáže i těm, kdo měření povolili. Kdo odmítl, toho se web zeptá nejdřív ' + many(data.settings.consent.remind, 'měsíc', 'měsíce', 'měsíců') + ' po odmítnutí.',
        ADMIN ? button('Zeptat se znovu', 'data-ask', 'refresh-cw') : mark('off', 'Znění ' + data.settings.consent.revision)) : '');
    return card('ids', 'Kam se měří', ADMIN ? '' : 'mění správce webu', ids) + card('cm', 'Souhlas návštěvníků', '', con)
      + (data.on ? '<div class="k-cols"><div class="k-stack">' + slot('gtm', 'box') + (data.ads.length ? slot('gads', 'box') : '') + '</div>' + slot('ga', 'box') + '</div>' : '');
  }
  function keyRow() {
    if (srv === undefined) return mark('off', 'Ověřuje se');
    if (!srv || srv.error) return mark('off', 'Editor teď nevidí na server webu');
    if (!ADMIN) return srv.key ? mark('ok', 'Uložený') : mark('warn', 'Chybí');
    return srv.key ? mark('ok', 'Uložený') + button('Poslat zkušební událost', 'data-test') + button('Vyměnit', 'data-secret', '', 'ghost')
      : button('Vložit klíč', 'data-secret', 'key-round') + '<span class="m-sub">Bez klíče hlásí nákup jen prohlížeč.</span>';
  }
  function gtm() {
    var others = box && box.others || [];
    return card('gtm', 'V Google Tag Manageru', box && box.checked ? 'ověřeno ' + when(box.checked) : '',
      '<div class="m-now">' + published(true) + (box ? button('Ověřit znovu', 'data-fresh', 'refresh-cw', 'ghost') : '') + '</div>'
      + (others.length ? '<div class="m-now m-now--note">' + mark('warn', 'V kontejneru jsou i značky, které nejsou z tohoto webu: ' + others.slice(0, 5).map(function (x) {
        return /^(G|AW)-/.test(x) ? '<span class="k-mono">' + esc(x) + '</span>' : esc(x);
      }).join(', ') + (others.length > 5 ? ' a ' + many(others.length - 5, 'další', 'další', 'dalších') : '') + '. Měří-li totéž, data se počítají dvakrát. V Tag Manageru je smažte.') + '</div>' : '')
      + '<ol class="m-steps"><li><div><b>Stáhněte kontejner</b><p>Značky, spouštěče a proměnné přesně podle toho, co web měří.</p></div>'
      + '<a class="k-btn k-btn--secondary k-btn--sm" href="' + BASE + '/_mereni/kontejner.json" download>' + ic('download') + 'Stáhnout</a></li>'
      + '<li><div><b>Nahrajte ho do Tag Manageru</b><p>Správce, Importovat kontejner, volby Sloučit a Přepsat konfliktní značky. Vaše vlastní značky zůstanou, i značka konverze, kterou jste tady zrušili. Tu smažte ručně.</p></div></li>'
      + '<li><div><b>Publikujte verzi</b><p>Editor sám pozná, jestli publikovaná verze sedí s webem.</p></div></li></ol>');
  }
  function account(id, title, platform, list) {
    var seen = list.some(function (s) { return s.items.some(function (x) { return done(x) !== undefined; }); });
    return card(id, title, seen ? 'ověřeno ' + when(box.checked) : 'nastavuje se jednou',
      (box && (box.unknown || []).indexOf(platform) > -1 ? '<div class="m-now m-now--note">' + mark('err', UNKNOWN + ': <span class="k-mono">' + esc(data.platforms[platform]) + '</span>') + '</div>' : '')
      + '<dl class="m-todo">' + list.map(function (s) {
        return '<div><dt>' + esc(s.title) + '</dt><dd><table class="m-params">' + s.items.map(function (x) {
          var ok = done(x);
          return '<tr><td' + (/^[a-z0-9_]+$/.test(x[0]) ? ' class="k-mono"' : '') + '>' + esc(x[0]) + '</td><td>' + esc(x[1])
            + (ok === undefined ? '' : mark(ok ? 'ok' : 'warn', ok ? 'Nastavené' : 'Zbývá nastavit')) + '</td></tr>';
        }).join('') + '</table></dd></div>';
      }).join('') + '</dl>');
  }
  function complain() {
    $$('[data-err]', root).forEach(function (el) {
      var text = wrong[el.dataset.err], i = $('[data-key="' + el.dataset.err + '"]', root);
      el.hidden = !text;
      el.innerHTML = text ? ic('circle-alert') + '<span>' + text + '</span>' : '';
      if (text) i.setAttribute('aria-invalid', 'true'); else i.removeAttribute('aria-invalid');
    });
  }

  /* ── uložení ── */
  var bar = document.createElement('div');
  bar.className = 'k-savebar';
  bar.hidden = true;
  bar.setAttribute('role', 'region');
  bar.setAttribute('aria-label', 'Neuložené změny');
  bar.innerHTML = '<div class="k-savebar__msg">' + ic('pencil') + '<span>Neuložené změny měření</span></div><div class="k-savebar__actions">'
    + '<button class="k-btn k-btn--ghost k-btn--sm" type="button" data-drop>Zahodit</button><button class="k-btn k-btn--primary k-btn--sm" type="button" data-save>Uložit</button></div>';
  root.parentNode.appendChild(bar);
  function showBar() { bar.hidden = !ADMIN || !dirty(); }
  window.addEventListener('beforeunload', function (e) { if (dirty()) e.preventDefault(); });

  /* První volání vrátí, co se změní, a token. Zapíše až druhé, po potvrzení. again = zeptat se návštěvníků znovu. */
  function save(btn, again, confirm) {
    var f = again ? form(data.settings) : draft;
    wrong = again ? {} : check(f);
    var bad = Object.keys(wrong)[0];
    if (bad && tab !== 'nastaveni') go('nastaveni'); else complain();
    if (bad) { $('[data-key="' + bad + '"]', root).focus(); return; }
    busy(btn, true);
    KE.api('POST', '/api/measurement/settings', Object.assign({v: data.v, settings: values(f)}, again ? {again: true} : {}, confirm ? {confirm: confirm, owners: true} : {})).then(function (r) {
      busy(btn, false);
      var b = r.body;
      if (r.ok && b.confirm) question(btn, again, b);
      else if (r.ok && b.unchanged) { draft = form(data.settings); draw(); }
      else if (r.ok) {
        renew(b, again);                                   // „Zeptat se znovu“ rozepsaná pole neukládá, zůstanou rozepsaná
        draw();
        loadServer();
        if (data.on) loadBox();
        KE.toast('Nastavení je uložené.', 'ok');
      } else if (b.code === 'stale') { KE.toast(b.error, 'err'); load(); }
      else KE.ask({title: b.error || 'Nastavení se neuložilo.', body: (b.details || []).length ? '<ul class="ke-list">' + b.details.map(function (x) { return '<li>' + esc(x) + '</li>'; }).join('') + '</ul>' : ''});
    }, function () { busy(btn, false); KE.offline(); });
  }
  function question(btn, again, b) {
    var stop = b.changes.some(function (c) { return c.key === 'container' && !c.new; });
    var dlg = KE.ask({title: again ? 'Zeptat se návštěvníků znovu?' : stop ? 'Vypnout měření na webu?' : 'Uložit nastavení měření?', cls: 'k-dialog--lg',
      body: '<table class="m-diff"><thead><tr><th></th><th>Teď</th><th>Nově</th></tr></thead><tbody>' + b.changes.map(function (c) {
        return '<tr><th scope="row">' + esc(c.label) + '</th><td>' + esc(c.old || 'nic') + '</td><td>' + esc(c.new || 'nic') + '</td></tr>';
      }).join('') + '</tbody></table><p class="m-text">Změní se ' + many(b.pages, 'stránka', 'stránky', 'stránek') + ', na web to pustí až Publikovat.'
        + (b.container && !stop ? ' Potom nahrajte do Tag Manageru nový kontejner, postup zůstane v nastavení.' : '') + '</p>' + KE.ownersHtml(b.owners, 'hlavičku s měřením mají stejnou'),
      yes: again ? 'Zeptat se znovu' : stop ? 'Vypnout měření' : 'Uložit',
      done: function (yes) { if (yes) save(btn, again, b.confirm); }});
    KE.ownersGate(dlg);
  }

  /* ── klíč, zkušební událost a výmaz ── */
  function act(op, more) {
    return KE.api('POST', '/api/measurement', Object.assign({op: op}, more)).then(function (r) { return r.ok ? null : r.body.error || 'Nepovedlo se to.'; }, offline);
  }
  function secret() {
    var d = KE.dialog('<form novalidate><div class="k-dialog__head"><div><h2 class="k-dialog__title">Klíč pro odeslání ze serveru</h2>'
      + '<p class="k-dialog__desc">V Google Analytics: Správce, Datové streamy, stream webu, Tajné klíče rozhraní Measurement Protocol API, Vytvořit.</p></div><button class="k-ibtn" type="button" data-close aria-label="Zavřít">' + ic('x') + '</button></div>'
      + '<div class="k-dialog__body"><label class="k-field"><span class="k-field__label">Hodnota tajného klíče</span><input class="k-input k-mono" name="secret" autocomplete="off" spellcheck="false">'
      + '<span class="k-field__hint">Editor si ho nepamatuje, drží ho jen server webu.</span></label><p class="k-field__error m-err" role="alert" hidden></p></div>'
      + '<div class="k-dialog__foot"><button class="k-btn k-btn--secondary" type="button" data-close>Zrušit</button><button class="k-btn k-btn--primary" type="submit">Uložit klíč</button></div></form>');
    var i = $('input', d), err = $('.m-err', d), yes = $('[type="submit"]', d);
    i.focus();
    $('form', d).addEventListener('submit', function (e) {
      e.preventDefault();
      busy(yes, true);
      act('key', {secret: i.value.trim()}).then(function (text) {
        busy(yes, false);
        err.hidden = !text;
        err.innerHTML = text ? ic('circle-alert') + '<span>' + esc(text) + '</span>' : '';
        if (text) { i.focus(); return; }
        srv.key = true;
        paint('srv');
        KE.closeDialog('yes');
        KE.toast('Klíč je uložený na serveru webu.', 'ok');
      });
    });
  }
  function test(btn) {
    busy(btn, true);
    act('test').then(function (text) { busy(btn, false); KE.toast(text || 'Zkušební událost odešla. V Google Analytics ji ukáže DebugView.', text ? 'err' : 'ok'); });
  }
  function forgotten() {
    var ids = srv.consent.forget.slice();                 // jen ti, které člověk na obrazovce viděl
    KE.ask({title: 'Je to v Google Analytics smazané?', desc: 'Seznam tu pak zmizí a znovu ho vyvolat nejde.', yes: 'Už je to smazané', done: function (yes) {
      if (yes) act('forgotten', {clients: ids}).then(function (text) {
        if (text) { KE.toast(text, 'err'); return; }
        srv.consent.forget = srv.consent.forget.filter(function (x) { return ids.indexOf(x) < 0; });
        paint('srv');
      });
    }});
  }

  /* ── vykreslení ── */
  var SLOTS = {path: path, conv: conv, left: left, key: keyRow, gtm: gtm,
    ga: function () { return account('ga', 'V Google Analytics', 'ga4', data.ga4); },
    gads: function () { return account('gads', 'V Google Ads', 'google_ads', data.ads); }};
  function slot(name, need, cls) { return '<div' + (cls ? ' class="' + cls + '"' : '') + ' data-slot="' + name + '" data-need="' + need + '">' + SLOTS[name]() + '</div>'; }
  function paint(what) { if (data) $$('[data-need~="' + what + '"]', root).forEach(function (el) { el.innerHTML = SLOTS[el.dataset.slot](); }); }
  function notice(kind, icon, title, text, action) {
    return '<div class="k-notice k-notice--' + kind + '">' + ic(icon) + '<div class="k-notice__body"><b>' + title + '</b>' + (text ? '<span>' + text + '</span>' : '') + '</div>' + (action ? '<div class="k-notice__action">' + action + '</div>' : '') + '</div>';
  }
  function draw() {
    if (!data) return;
    $$('.k-tab').forEach(function (t) { t.setAttribute('aria-selected', String(t.dataset.tab === tab)); });
    root.innerHTML = '<div class="k-stack">' + (tab === 'udalosti' ? events() : tab === 'nastaveni' ? setup() : overview()) + '</div>';
    complain();
    showBar();
    var bad = data.pages.problems;
    $('#mNotices').innerHTML = (bad.length ? notice('err', 'circle-alert', 'Stránky nesedí s plánem měření',
      bad.slice(0, 3).map(function (x) { return esc(x.page) + ': ' + esc(x.text); }).join('<br>') + (bad.length > 3 ? '<br>a ' + many(bad.length - 3, 'další', 'další', 'dalších') : '')) : '')
      + (data.pending ? notice('warn', 'cloud-upload', 'Nastavení je uložené, na webu ještě není', 'Měřit podle něj začne po publikaci.',
        PUBLISH ? '<a class="k-btn k-btn--secondary k-btn--sm" href="' + esc(BASE) + '/#publikovat">Publikovat</a>' : '') : '');
  }
  function go(name) { tab = name; history.replaceState(null, '', '#' + name); draw(); }
  document.addEventListener('click', function (e) {
    var at = function (s) { return e.target.closest(s); }, x;
    if ((x = at('.k-tab'))) go(x.dataset.tab);
    else if ((x = at('[data-go]'))) go(x.dataset.go);
    else if ((x = at('[data-only]'))) { only = x.dataset.only; all = false; paint('srv'); }
    else if (at('[data-all]')) { all = true; paint('srv'); }
    else if (at('[data-again]')) loadServer();
    else if ((x = at('[data-fresh]'))) { busy(x, true); loadBox(true); }
    else if (at('[data-drop]')) { draft = form(data.settings); wrong = {}; draw(); }
    else if ((x = at('[data-save]'))) save(x);
    else if ((x = at('[data-ask]'))) save(x, true);
    else if (at('[data-secret]')) secret();
    else if ((x = at('[data-test]'))) test(x);
    else if (at('[data-forgotten]')) forgotten();
    else if ((x = at('tr[data-ev]'))) eventSheet(x.dataset.ev);
    else if ((x = at('tr[data-id]'))) conversionSheet(x.dataset.id);
  });
  root.addEventListener('input', function (e) {
    var k = e.target.dataset.key, v = e.target.value.trim(), tag = /^(AW-\d+)\/([\w-]+)$/i.exec(v);
    if (e.target.name === 'mode') draft.mode = e.target.value;
    if (k) {
      // vložená celá značka konverze: účet patří do svého pole, do štítku jen část za lomítkem
      if (tag && k !== 'lead_value') {
        draft.ads = tag[1].toUpperCase();
        $('[data-key="ads"]', root).value = draft.ads;
        v = k === 'ads' ? draft.ads : tag[2];
        e.target.value = v;
      }
      draft[k] = RULES[k] ? v.toUpperCase() : v;
      if (wrong[k]) { wrong = check(draft); complain(); }
    }
    showBar();
  });
  root.addEventListener('focusout', function (e) {
    var k = e.target.dataset.key, found;
    if (!k || !ADMIN) return;
    e.target.value = draft[k];
    found = check(draft)[k];
    if (found) wrong[k] = found; else delete wrong[k];
    complain();
  });

  /* ── načtení ── */
  function offline() { return KE.meta('ke-offline') || 'Server editoru neodpovídá. Zkuste to za chvíli znovu.'; }
  function broken(text) { root.innerHTML = '<section class="k-card">' + state('circle-alert', 'Měření se nepodařilo načíst', esc(text), '', true) + '</section>'; }
  /* Nová data ze serveru. mine = co má člověk rozepsané, zůstane. */
  function renew(body, mine) {
    var saved = mine && data && form(data.settings), was = draft;
    data = body;
    draft = form(data.settings);
    if (saved) Object.keys(was).forEach(function (k) { if (was[k] !== saved[k]) draft[k] = was[k]; });
  }
  function load() {
    return KE.api('GET', '/api/measurement').then(function (r) {
      if (!r.ok) { broken(r.body.error || 'Zkuste to za chvíli znovu.'); return; }
      renew(r.body, true);
      draw();
    }, function () { broken(offline()); });
  }
  function loadServer() {
    srv = undefined;
    paint('srv');
    return KE.api('GET', '/api/measurement/server').then(function (r) { srv = !r.ok ? {error: r.body.error || 'Zkuste to za chvíli znovu.'} : r.body.totals ? r.body : null; },
      function () { srv = {error: offline()}; }).then(function () { paint('srv'); });
  }
  function loadBox(fresh) {
    return KE.api('GET', '/api/measurement/container' + (fresh ? '?fresh=1' : '')).then(function (r) { box = r.ok ? r.body : {state: 'unreachable'}; },
      function () { box = {state: 'unreachable'}; }).then(function () { paint('box'); });
  }
  load().then(function () {
    if (!data) return;
    loadServer();
    if (data.on) loadBox();
  });
});
