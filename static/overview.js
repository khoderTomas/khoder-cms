/* Společný základ přehledů, které mají nahoře kartu K vyřízení a pod ní seznam všeho (kostra stránky cms/app.py
   _cards): načítání, hledání, stránkování, detail v zásuvce, dialogy a akce. Stojí na něm orders.js a inquiries.js.
   Dialogy, zásuvku, hlášky a ikony sdílí s editor.js (window.KE), který se spouští až po tomhle souboru, proto je
   přehled funkce a volá se až po DOMContentLoaded.

   conf: api       adresa dat, detail je na <api>/detail a akce jdou na <api>
         key       jak se jmenuje klíč záznamu v dotazu na detail, v akcích a v adrese stránky (odkaz z e-mailu)
         name      jméno zásuvky, title(klíč) její nadpis
         list      který seznam je v dolní kartě na začátku
         failed    nadpis, když se data nenačtou
         render()  vykreslí přehled z view.data
         show(d)   vykreslí detail z odpovědi serveru a nastaví view.item
         done(b, op, id)   po akci: b je odpověď serveru, má překreslit otevřený detail
         find(ds)  záznam seznamu podle data- atributů řádku
         acts      akce tlačítek: {jméno: function (tlačítko, záznam)}; open a note jsou tady */
window.KO = function (conf) {
  'use strict';

  var KE = window.KE, esc = KE.esc, ic = KE.ic, NB = String.fromCharCode(160);
  var $ = function (s, r) { return (r || document).querySelector(s); };
  // data = přehled, id a item = otevřený záznam, body = obsah zásuvky; list, q a page = co ukazuje dolní karta
  var view = {data: null, id: null, item: null, body: null, list: conf.list, q: '', page: 1};
  var seq = 0, at = 0, timer = 0, polls = 0;

  /* ── čas a text ── */
  function time(iso) { return new Date(String(iso).replace(/([+-]\d\d)(\d\d)$/, '$1:$2')); }     // Safari chce posun s dvojtečkou
  function date(iso, year) {
    var d = time(iso);
    return d.getDate() + '.' + NB + (d.getMonth() + 1) + '.' + (year || d.getFullYear() !== new Date().getFullYear() ? NB + d.getFullYear() : '');
  }
  function clock(iso) { var d = time(iso); return d.getHours() + ':' + (d.getMinutes() < 10 ? '0' : '') + d.getMinutes(); }
  function when(iso) {
    var days = Math.round((new Date().setHours(0, 0, 0, 0) - time(iso).setHours(0, 0, 0, 0)) / 86400000);
    return (days === 0 ? 'dnes' : days === 1 ? 'včera' : date(iso)) + ' ' + clock(iso);
  }
  function full(iso) { return date(iso, true) + ' ' + clock(iso); }
  function phone(t) { return String(t || '').replace(/^(\+\d{3})(\d{3})(\d{3})(\d{3})$/, ['$1', '$2', '$3', '$4'].join(NB)); }
  function tel(t) { return '<a class="k-link" href="tel:' + esc(t) + '">' + esc(phone(t)) + '</a>'; }
  function mailto(t) { return '<a class="k-link" href="mailto:' + esc(t) + '">' + esc(t) + '</a>'; }
  function lines(t) { return esc(t).replace(/\n/g, '<br>'); }
  function short(t, max) { return t.length > max ? t.slice(0, max - 3).replace(/\s+\S*$/, '') + '…' : t; }

  /* ── prvky ── */
  // b: icon, label a k tomu href, nebo act a v; self = odkaz zůstane v téhle kartě prohlížeče (pošta, telefon)
  function button(b, cls) {
    var inner = (b.flip ? '' : ic(b.icon)) + esc(b.label);
    return b.href ? '<a class="k-btn ' + cls + '" href="' + esc(b.href) + '"' + (b.self ? '' : ' target="_blank" rel="noopener"') + '>' + inner + '</a>'
      : '<button class="k-btn ' + cls + '" type="button" data-act="' + b.act + '"' + (b.v ? ' data-v="' + esc(b.v) + '"' : '') + '>' + inner + '</button>';
  }
  function thumb(src, sm, icon) {
    var cls = 'k-thumb' + (sm ? ' k-thumb--sm' : '');
    return src ? '<img class="' + cls + '" src="' + esc(src) + '" alt="" loading="lazy">' : '<span class="' + cls + ' k-thumb--empty">' + ic(icon || 'image') + '</span>';
  }
  function sub(t) { return t ? '<div class="o-sub">' + esc(t) + '</div>' : ''; }
  function sec(title, html) { return '<section class="k-block"><h3 class="o-sec">' + title + '</h3>' + html + '</section>'; }
  function dl(rows) {
    return '<dl class="k-dl o-dl">' + rows.filter(Boolean).map(function (r) { return '<dt>' + r[0] + '</dt><dd>' + r[1] + '</dd>'; }).join('') + '</dl>';
  }
  // odkaz jen na web nebo na stránku editoru, jiné schéma (javascript:) zůstane textem
  function link(text, url) {
    return /^(https?:\/\/|\/(?!\/))/i.test(url || '') ? '<a class="k-link" href="' + esc(url) + '" target="_blank" rel="noopener noreferrer">' + esc(text) + '</a>' : esc(text);
  }
  function rows(list) { return (list || []).map(function (r) { return [esc(r[0]), link(r[1], r[2])]; }); }      // [popisek, text, odkaz] ze serveru do dl()
  function acts(buttons) { return buttons.length ? '<div class="o-acts">' + buttons.join('') + '</div>' : ''; }
  // rámeček nahoře v detailu: co je teď na řadě
  function now(tone, title, text, buttons) {
    return '<div class="o-now' + (tone ? ' o-now--' + tone : '') + '" tabindex="-1"><b>' + title + '</b><p>' + text + '</p>'
      + (buttons.length ? '<div class="o-now__acts">' + buttons.map(function (b, i) { return button(b, i ? 'k-btn--secondary' : 'k-btn--primary'); }).join('') + '</div>' : '') + '</div>';
  }
  function remark(text, edit) {
    return sec('Vaše poznámka', (text ? '<p class="o-text">' + lines(text) + '</p>' : '')
      + acts(edit ? [button({icon: text ? 'pencil' : 'plus', label: text ? 'Upravit poznámku' : 'Přidat poznámku', act: 'note'}, 'k-btn--secondary k-btn--sm')] : []));
  }
  function log(rows) {                               // [čas, kdo, co]
    return sec('Historie', '<ol class="o-log">' + rows.map(function (r) {
      return '<li><span class="o-sub">' + when(r[0]) + (r[1] ? ', ' + esc(r[1]) : '') + '</span>' + lines(r[2]) + '</li>';
    }).join('') + '</ol>');
  }
  // karta K vyřízení: řádky, nebo klidný stav [ikona, nadpis, text]
  function todo(rows, calm, cls) {
    $('#oTodo').innerHTML = rows.length ? '<ul class="o-todo' + (cls || '') + '">' + rows.join('') + '</ul>'
      : '<div class="k-state k-state--row"><span class="k-state__icon">' + ic(calm[0]) + '</span><div><h3 class="k-state__title">' + calm[1] + '</h3>'
        + '<p class="k-state__desc">' + esc(calm[2]) + '</p></div></div>';
  }
  function waiting(n) {
    $('#oTodoMeta').textContent = n ? KE.plural(n, 'čeká', 'čekají', 'čeká') + ' na vás' : '';
    KE.badge(conf.api.split('/').pop(), n);          // totéž číslo u části webu v rámu
  }
  function lists(items) {                            // [klíč, popisek, počet]
    $('#oSeg').innerHTML = items.map(function (l) {
      return '<button class="k-seg__opt" type="button" role="radio" aria-checked="' + (String(l[0]) === view.list && !view.q) + '" data-list="' + esc(l[0]) + '">' + esc(l[1])
        + ' <span class="k-seg__count">' + l[2] + '</span></button>';
    }).join('');
  }
  function table(head, rows, none, cls) {
    return rows.length ? '<div class="k-card__table"><table class="k-table o-list' + (cls || '') + '"><thead><tr>' + head + '</tr></thead><tbody>' + rows.join('') + '</tbody></table></div>'
      : '<p class="o-none">' + (view.q ? 'Nic nenalezeno.' : none || 'Zatím tu nic není.') + '</p>';
  }
  function pager() {
    var p = view.data.paginator, turn = function (to, text, off) {
      return '<button class="k-btn k-btn--secondary k-btn--sm" type="button" data-page="' + to + '"' + (off ? ' disabled' : '') + '>' + text + '</button>';
    };
    return p.pageCount > 1 ? '<div class="k-card__foot o-pager"><span class="o-sub">Strana ' + p.page + ' z ' + p.pageCount + '</span>'
      + turn(p.page - 1, ic('chevron-left') + 'Novější', p.page < 2) + turn(p.page + 1, 'Starší' + ic('chevron-right'), p.page >= p.pageCount) + '</div>' : '';
  }

  /* ── data ── */
  function silent() { return KE.meta('ke-offline') || 'Server editoru neodpovídá. Zkuste to za chvíli znovu.'; }
  function load() {
    var mine = ++seq;
    clearTimeout(timer);
    return KE.api('GET', conf.api + '?list=' + view.list + '&page=' + view.page + '&q=' + encodeURIComponent(view.q)).then(function (r) {
      if (mine !== seq) return;                      // odpověď předběhl novější dotaz
      if (!r.ok) { broken(r.body.error); return; }
      view.data = r.body;
      at = Date.now();
      conf.render();
    }, function () { if (mine === seq) broken(silent()); });
  }
  function later(ms) { timer = setTimeout(load, ms); }
  function broken(text) {
    if (view.data) { KE.toast(text, 'err'); return; }
    $('#oTodo').innerHTML = '<div class="k-state k-state--err"><span class="k-state__icon">' + ic('circle-alert') + '</span>'
      + '<h3 class="k-state__title">' + conf.failed + '</h3><p class="k-state__desc">' + lines(text) + '</p>'
      + '<div class="k-state__actions"><button class="k-btn k-btn--secondary" type="button" data-again>' + ic('refresh-cw') + 'Zkusit znovu</button></div></div>';
  }

  /* ── detail v zásuvce ── */
  function address(id) {
    var u = new URL(location.href);
    if (id) u.searchParams.set(conf.key, id); else u.searchParams.delete(conf.key);
    history.replaceState(null, '', u);
  }
  function open(id) {
    view.id = String(id);
    view.item = null;
    polls = 0;
    address(id);
    view.body = KE.sheet(conf.title(view.id), {name: conf.name, cls: 'k-drawer--md o-sheet',
      back: function () { return $('[data-n="' + CSS.escape(id) + '"] .o-open'); },
      onClose: function () { view.id = view.item = null; address(null); }});
    view.body.innerHTML = '<div class="o-load"><span class="k-skel k-skel--block"></span></div>';
    refresh();
  }
  function refresh() {
    var id = view.id;
    KE.api('GET', conf.api + '/detail?' + conf.key + '=' + encodeURIComponent(id)).then(function (r) {
      if (id !== view.id) return;
      if (r.ok) { conf.show(r.body); return; }
      if (view.item) KE.toast(r.body.error, 'err'); else view.body.innerHTML = '<p class="o-none">' + lines(r.body.error) + '</p>';
    }, KE.offline);
  }
  function show(d) { polls = 0; conf.show(d); }
  function poll() {                                  // server ještě pracuje, výsledek je za chvíli
    var item = view.item;
    if (polls++ < 6) setTimeout(function () { if (item && view.item === item) refresh(); }, 2500);
  }

  /* ── akce ── */
  // Pošle akci a překreslí, co se jí změnilo. Vrací Promise s textem chyby, nebo null.
  function send(op, id, more, said, url) {
    var data = {op: op};
    data[conf.key] = id;
    return KE.api('POST', url || conf.api, Object.assign(data, more)).then(function (r) {
      if (!r.ok) {
        if (r.status === 409) { load(); if (view.id) refresh(); }
        return r.body.error || 'Nepovedlo se to.';
      }
      conf.done(r.body, op, id);
      load();
      if (r.body.error) return r.body.error;         // akce proběhla, ale nepomohla (e-mail zase neodešel)
      if (said) KE.toast(typeof said === 'function' ? said(r.body) : said, 'ok');
      return null;
    }, silent);
  }
  function busy(b, on) { if (b && b.isConnected) { b.disabled = on; b.setAttribute('aria-busy', String(on)); } }
  function direct(btn, op, id, more, said, url) {
    busy(btn, true);
    send(op, id, more, said, url).then(function (err) { busy(btn, false); if (err) KE.toast(err, 'err'); });
  }
  // Dialog akce: zůstane otevřený, dokud ji server nepřijme. o.body = pole, o.run(dialog) = Promise z send()
  function dialog(o) {
    var d = KE.dialog('<form class="o-form" novalidate><div class="k-dialog__head"><div><h2 class="k-dialog__title">' + esc(o.title) + '</h2>'
      + (o.desc ? '<p class="k-dialog__desc">' + o.desc + '</p>' : '') + '</div><button class="k-ibtn" type="button" data-close aria-label="Zavřít">' + ic('x') + '</button></div>'
      + '<div class="k-dialog__body">' + (o.body || '') + '<p class="k-field__error" role="alert" hidden></p></div>'
      + '<div class="k-dialog__foot"><button class="k-btn k-btn--secondary" type="button" data-close>Zrušit</button>'
      + '<button class="k-btn ' + (o.danger ? 'k-btn--danger-solid' : 'k-btn--primary') + '" type="submit">' + esc(o.yes) + '</button></div></form>', null, o.cls);
    var yes = $('[type="submit"]', d), err = $('.k-field__error', d), fields = d.querySelectorAll('input:not([type="checkbox"]), textarea');
    (fields[0] || yes).focus();
    if (fields.length === 1 && fields[0].tagName === 'INPUT') fields[0].select();
    $('form', d).addEventListener('submit', function (e) {
      e.preventDefault();
      busy(yes, true);
      err.hidden = true;
      o.run(d).then(function (text) {
        busy(yes, false);
        if (!text) { KE.closeDialog('yes'); return; }
        err.innerHTML = ic('circle-alert') + '<span>' + lines(text) + '</span>';
        err.hidden = false;
        err.scrollIntoView({block: 'nearest'});
      });
    });
    return d;
  }
  function val(d, name) { return $('[name="' + name + '"]', d).value.trim(); }
  var ACTS = Object.assign({
    open: function (b, o) { open(o[conf.key]); },
    note: function (b, o) {
      dialog({title: 'Vaše poznámka', desc: 'Zákazník ji neuvidí.', yes: 'Uložit',
        body: '<textarea class="k-input" name="note" rows="4" maxlength="2000" aria-label="Poznámka">' + esc(o.notes.eshopRemark || '') + '</textarea>',
        run: function (d) { return send('notes', o[conf.key], {eshopRemark: val(d, 'note')}, 'Poznámka je uložená.'); }});
    }
  }, conf.acts);

  /* ── ovládání ── */
  document.addEventListener('click', function (e) {
    var t = e.target.closest && e.target;
    if (!t) return;
    var b = t.closest('[data-act]'), host = t.closest('[data-n], [data-w]');
    if (b) {
      var o = b.closest('.o-sheet') ? view.item : host && conf.find(host.dataset);
      if (o) ACTS[b.dataset.act](b, o);
      return;
    }
    // klik kamkoli do řádku otevře detail, jen označování textu ne
    if (host && host.dataset.n && !t.closest('a, button') && !String(getSelection())) { open(host.dataset.n); return; }
    if (t.closest('[data-again]')) { load(); return; }
    var l = t.closest('[data-list]'), p = t.closest('[data-page]');
    if (l) { view.list = l.dataset.list; view.q = $('#oSearch').value = ''; view.page = 1; load(); }
    if (p && !p.disabled) { view.page = Number(p.dataset.page); load(); }
  });
  var typing = 0;
  $('#oSearch').addEventListener('input', function () {
    clearTimeout(typing);
    typing = setTimeout(function () { view.q = $('#oSearch').value.trim(); view.page = 1; load(); }, 300);
  });
  // stránka bývá otevřená celý den: po návratu k ní ukázat, co je nového
  document.addEventListener('visibilitychange', function () {
    if (document.hidden || Date.now() - at < 30000) return;
    load();
    if (view.id) refresh();
  });

  return {KE: KE, esc: esc, ic: ic, NB: NB, $: $, view: view, time: time, date: date, clock: clock, when: when, full: full, phone: phone, tel: tel, mailto: mailto,
    lines: lines, short: short, button: button, thumb: thumb, sub: sub, sec: sec, dl: dl, link: link, rows: rows, acts: acts, now: now, remark: remark, log: log, todo: todo, waiting: waiting,
    lists: lists, table: table, pager: pager, later: later, open: open, refresh: refresh, show: show, poll: poll, send: send, direct: direct, dialog: dialog, val: val,
    start: function () {
      load();
      var asked = new URL(location.href).searchParams.get(conf.key);   // odkaz z e-mailu
      if (asked) open(asked);
    }};
};
