/* Přehled poptávek (Khoder CMS, kostra stránky cms/app.py inquiries_page). Data a akce dává zdroj poptávek přes
   /api/inquiries, jejich tvar popisuje cms/inquiries.py. Co stránka ukáže a co na ní jde dělat, říká zdroj
   v options. Poptávky píše kdokoli z internetu: každý text jde přes esc() a odkaz přes link(). Základ je v overview.js. */
document.addEventListener('DOMContentLoaded', function () {
  'use strict';

  if (!document.getElementById('oTodo')) return;     // editor bez přístupu k poptávkám, stránka říká, co chybí
  var ko = window.KO({api: '/api/inquiries', key: 'id', name: 'inquiry', list: 'all', failed: 'Poptávky se nenačetly',
    title: function (id) { var x = view.data && find(id); return x ? who(x) : 'Poptávka'; },
    render: render, show: show,
    done: function (r, op, id) {
      if (op !== 'delete') { if (view.id) ko.refresh(); } else if (view.id === String(id)) KE.closeSheet();
    },
    find: function (d) { return find(d.n); },
    acts: {done: function (b, x) { status(b, x, statuses().pop(), 'Poptávka je vyřízená.'); },
      undone: function (b, x) { status(b, x, statuses()[0], 'Poptávka je zpátky v K vyřízení.'); },
      email: function (b, x) { direct(b, 'email', x.id, {}, 'Upozornění odešlo.'); }, remove: remove}});
  var KE = ko.KE, esc = ko.esc, ic = ko.ic, $ = ko.$, view = ko.view, when = ko.when, lines = ko.lines, button = ko.button, sub = ko.sub, sec = ko.sec, dl = ko.dl, direct = ko.direct;
  var SMALL = 'k-btn--secondary k-btn--sm';

  function find(id) { return view.data.todo.concat(view.data.inquiries).filter(function (x) { return String(x.id) === String(id); })[0]; }
  function statuses() { return view.data.options.statuses.slice(); }                      // první čeká na vyřízení, poslední je hotovo
  function can(op) { return view.data.options.actions.indexOf(op) >= 0; }
  function closed(x) { return x.status.id === statuses().pop().id; }
  function status(b, x, to, said) { direct(b, 'status', x.id, {statusId: to.id}, said); }

  /* ── text a odkazy ── */
  function who(x) { return x.fullName || x.email || ko.phone(x.phone); }
  // odkaz jen na web nebo na stránku editoru, jiné schéma (javascript:) zůstane textem
  function link(text, url) {
    return /^(https?:\/\/|\/(?!\/))/i.test(url || '') ? '<a class="k-link" href="' + esc(url) + '" target="_blank" rel="noopener noreferrer">' + esc(text) + '</a>' : esc(text);
  }
  // předmět, který zákazník napsal jako odkaz („instagram.com/p/…“)
  function about(x) {
    var s = x.subject;
    return link(s.name, s.url || (/^(https:\/\/)?[a-z\d-]+(\.[a-z\d-]+)+\/\S*$/i.test(s.name) ? 'https://' + s.name.replace(/^https:\/\//i, '') : ''));
  }
  function thumb(x, sm) {
    if (!view.data.options.images) return '';        // web bez kolekce nemá co ukázat
    var src = x.subject && x.subject.image;
    return ko.thumb(src && src.charAt(0) === '/' ? KE.meta('ke-base') + src : src, sm, 'message-square-text');
  }
  function answer(x, long) {
    return x.email ? {icon: 'send', label: long ? 'Odpovědět e-mailem' : 'Odpovědět', self: true, href: 'mailto:' + encodeURIComponent(x.email).replace('%40', '@')
        + '?subject=' + encodeURIComponent('Vaše poptávka' + (x.subject ? ': ' + ko.short(x.subject.name, 60) : ''))}
      : {icon: 'smartphone', label: 'Zavolat', self: true, href: 'tel:' + x.phone};
  }
  // tlačítka k poptávce: zdroj, který ji vede jinde, dá místo Vyřízeno odkaz tam
  function steps(x, long) {
    var elsewhere = x.link && {icon: 'external-link', label: x.link.label, href: x.link.url};
    var done = can('status') && !closed(x) && {icon: 'check', label: 'Vyřízeno', act: 'done'};
    return (long ? [elsewhere, answer(x, true), done] : [answer(x), elsewhere, done]).filter(Boolean);
  }

  /* ── přehled ── */
  function row(x) {
    var o = view.data.options, title = [x.kind, x.subject && x.subject.name].filter(Boolean).join(': ');
    return '<li class="o-row" data-n="' + x.id + '">' + thumb(x)
      + '<div class="o-row__what"><button class="o-open" type="button" data-act="open">' + esc(who(x)) + '</button>'
      + (x.fullName ? '<span class="o-sub">' + esc(x.email || ko.phone(x.phone)) + '</span>' : '')
      + '<span class="o-sub">' + when(x.creationTime) + (x.suspicious ? ', možná spam' : '')
      + (x.mail === 'failed' ? ', <span class="o-sub--err">upozornění vám nedošlo</span>' : x.mail ? ', upozornění se posílá znovu' : '') + '</span></div>'
      + '<div class="o-row__next"><b>' + esc(title || (o.subject ? o.none : 'Zpráva')) + '</b><span>' + esc(brief(x, 170)) + '</span></div>'
      + '<div class="o-row__acts">' + steps(x).map(function (b) { return button(b, 'k-btn--secondary'); }).join('') + '</div></li>';
  }
  function brief(x, max) { return ko.short(String(x.message || '').replace(/\s+/g, ' '), max); }
  function render() {
    var d = view.data, o = d.options, any = d.counts.all > 0, lost = d.mail;
    KE.banner('mail', lost ? ic('triangle-alert') + '<div class="k-notice__body"><span><b>Upozornění na ' + KE.plural(lost.failed, 'poptávku', 'poptávky', 'poptávek')
      + ' vám nedošlo.</b> ' + esc(lost.error || '') + ' Poptávky jsou uložené tady, žádná se neztratila.</span></div>'
      + (can('email') ? '<div class="k-notice__action"><button class="k-btn ' + SMALL + '" type="button" data-mailagain>' + ic('send') + 'Poslat znovu</button></div>' : '') : null,
      'k-notice k-notice--warn o-tone');
    $('#oAllCard').hidden = !any;
    $('#oSearch').placeholder = o.search || '';
    ko.todo(d.todo.map(row), any ? ['check', 'Nic nečeká', 'Všechny poptávky jsou vyřízené.'] : ['inbox', 'Zatím žádná poptávka', o.empty || ''], o.images ? '' : ' p-plain');
    ko.waiting(d.counts[o.statuses[0].id]);
    ko.lists([['all', 'Vše', d.counts.all]].concat(o.statuses.map(function (s) { return [s.id, s.plural, d.counts[s.id]]; })));
    table();
  }
  function table() {
    var o = view.data.options, all = view.data.inquiries, what = o.subject || all.some(function (x) { return x.kind; });
    var rows = all.map(function (x) {
      var name = x.subject ? x.subject.name : o.subject ? o.none : x.kind || '';
      return '<tr data-n="' + x.id + '"><td><button class="o-open" type="button" data-act="open">' + esc(who(x)) + '</button>' + sub(when(x.creationTime)) + '</td>'
        + (what ? '<td class="is-wrap"><div class="k-entity">' + thumb(x, true) + '<div><span class="k-entity__name">' + esc(name) + '</span>' + (o.subject ? sub(x.kind) : '') + '</div></div></td>' : '')
        + '<td class="is-wrap o-opt p-text">' + esc(brief(x, 110)) + '</td><td class="p-state">' + esc(x.status.name) + '</td></tr>';
    });
    $('#oAll').innerHTML = ko.table('<th>Poptávka</th>' + (what ? '<th>' + esc(o.subject || 'O co jde') + '</th>' : '') + '<th class="o-opt">Zpráva</th><th>Stav</th>', rows, '', ' p-list')
      + (rows.length && o.note ? '<p class="o-hint p-keep">' + esc(o.note) + '</p>' : '') + ko.pager();
  }

  /* ── detail v zásuvce ── */
  function show(x) {
    if (!view.data) { setTimeout(function () { if (view.id === String(x.id)) show(x); }, 200); return; }       // z odkazu v e-mailu: options přijdou s přehledem
    view.item = x;
    $('.k-drawer__title', view.body.parentNode).textContent = who(x);
    var o = view.data.options, buttons = steps(x, true), now, s = x.subject;
    if (x.now) now = ko.now(/^(calm|wait|err)$/.test(x.now.tone) ? x.now.tone : '', esc(x.now.title), lines(x.now.text), buttons);
    else if (closed(x)) now = ko.now('calm', esc(x.status.name), x.closedTime ? 'Označeno ' + when(x.closedTime) + '.' : '', []);
    else now = ko.now('', 'Odpovězte zákazníkovi', (x.email ? 'Odpověď půjde z vaší pošty na ' + esc(x.email) + '.' : 'E-mail nenechal, zavolejte mu na ' + esc(ko.phone(x.phone)) + '.')
      + (can('status') ? ' Pak poptávku označte jako vyřízenou.' : ''), buttons);
    // bez vlastních polí formuláře patří předmět k zákazníkovi (třeba adresa jeho e-shopu)
    var topic = o.images || x.fields.length, subject = s && !s.image && [esc(o.subject || 'O co jde'), about(x)];
    var goods = (s && s.image ? '<div class="k-entity o-piece">' + thumb(x) + about(x) + '</div>' : '')
      + ko.dl(x.fields.map(function (f) { return [esc(f.label), lines(f.value)]; }).concat([subject]));
    var more = (can('status') && closed(x) ? [button({icon: 'rotate-ccw', label: 'Vrátit k vyřízení', act: 'undone'}, SMALL)] : [])
      .concat(can('delete') ? [button({icon: 'trash-2', label: 'Smazat poptávku', act: 'remove'}, 'k-btn--ghost k-btn--sm')] : []);
    view.body.innerHTML = now
      + (x.message ? sec('Zpráva', '<p class="o-text">' + lines(x.message) + '</p>') : '')
      + (topic && (s || x.fields.length) ? sec('O co jde', goods) : '')
      + sec('Zákazník', dl([x.fullName && ['Jméno', esc(x.fullName)], x.email && ['E-mail', ko.mailto(x.email)], x.phone && ['Telefon', ko.tel(x.phone)], !topic && subject]))
      + (can('notes') || x.notes.eshopRemark ? ko.remark(x.notes.eshopRemark, can('notes')) : '')
      + sec('Odkud přišla', dl([x.page.path && ['Stránka', link(x.page.title || x.page.path, x.page.url)], ['Odesláno', ko.full(x.creationTime)],
        x.suspicious && ['Filtr spamu', 'Bylo vyplněné i skryté pole, do kterého píšou roboti. Nejspíš ho doplnil prohlížeč, ale může jít o spam.']]))
      + (x.emails.length ? sec('E-maily', '<ul class="o-mails">' + x.emails.map(email).join('') + '</ul>') : '')
      + x.extra.map(function (e) { return sec(esc(e.title), dl(e.rows.map(function (r) { return [esc(r[0]), link(r[1], r[2])]; }))); }).join('')
      + (more.length ? sec('Změnit ručně', ko.acts(more)) : '')
      + (x.history.length ? ko.log(x.history.map(function (h) { return [h.creationTime, h.author, h.text]; })) : '');
    if (x.emails.some(function (m) { return (m.status === 'waiting' || m.status === 'running') && !m.error; })) ko.poll();
  }
  function email(m) {
    var note = {done: 'odesláno', failed: 'neodešlo. ' + m.error}[m.status] || (m.error ? 'zatím neodešlo, zkouší se znovu. ' + m.error : 'odesílá se');
    return '<li><div><span>' + esc(m.name) + '</span><span class="o-sub' + (m.status === 'failed' ? ' o-sub--err' : '') + '">vám, ' + lines(note) + '</span></div>'
      + (can('email') ? '<button class="k-btn k-btn--ghost k-btn--sm" type="button" data-act="email">Poslat znovu</button>' : '') + '</li>';
  }

  /* ── akce ── */
  function remove(b, x) {
    ko.dialog({title: 'Smazat poptávku?', desc: esc(who(x) + (x.subject ? ', ' + x.subject.name : '')) + '. Vrátit to nepůjde.', yes: 'Smazat', danger: true,
      run: function () { return ko.send('delete', x.id, {}, 'Poptávka je smazaná.'); }});
  }
  document.addEventListener('click', function (e) {
    var b = e.target.closest && e.target.closest('[data-mailagain]');
    if (b) direct(b, 'email', '', {}, view.data.mail.failed > 1 ? 'Upozornění se posílají.' : 'Upozornění odešlo.');
  });

  ko.start();
});
