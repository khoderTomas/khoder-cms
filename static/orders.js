/* Přehled objednávek (Khoder CMS, kostra stránky cms/app.py orders_page). Data a akce dává PHP část prodeje přes
   /api/orders ve tvaru Shoptet API, token k ní zná jen server editoru. Základ přehledu je v overview.js. */
document.addEventListener('DOMContentLoaded', function () {
  'use strict';

  if (!document.getElementById('oTodo')) return;     // editor bez přístupu k objednávkám, stránka říká, co chybí
  var ko = window.KO({api: '/api/orders', key: 'code', name: 'order', list: 'paid', failed: 'Objednávky se nenačetly',
    title: function (code) { return 'Objednávka ' + code; },
    render: render, show: show,
    done: function (r) { if (r.order && r.order.order.code === view.id) ko.show(r.order); },
    find: function (d) {
      return d.w ? view.data.withdrawals.filter(function (w) { return String(w.id) === d.w; })[0]
        : view.data.todo.concat(view.data.orders).filter(function (x) { return x.code === d.n; })[0];
    },
    acts: {move: function (b, o) { move(b, o, Number(b.dataset.v)); }, ship: ship, link: link, unship: unship, edit: edit, solved: solved, closed: closed,
      letter: letter, letterdone: letterdone, release: function (b, o) { release([o.code], esc(o.product.name)); }}});
  var KE = ko.KE, esc = ko.esc, ic = ko.ic, NB = ko.NB, $ = ko.$, view = ko.view, BASE = KE.meta('ke-base');
  var date = ko.date, clock = ko.clock, when = ko.when, full = ko.full, phone = ko.phone, tel = ko.tel, mailto = ko.mailto, lines = ko.lines;
  var button = ko.button, thumb = ko.thumb, sub = ko.sub, sec = ko.sec, dl = ko.dl, acts = ko.acts, send = ko.send, direct = ko.direct, dialog = ko.dialog, val = ko.val;
  var LISTS = [['paid', 'Zaplacené'], ['unpaid', 'Nezaplacené']];
  // stavy objednávky mají čísla z shop/lib/Orders.php a názvy chodí s daty
  var RECEIVED = -1, PROCESSING = -2, DONE = -3, CANCELED = -4, READY = 1, SENT = 2;
  var MOVES = {}, RANK = {};                         // text tlačítka a jak daleko objednávka v tom stavu je
  MOVES[READY] = 'Připraveno'; MOVES[SENT] = 'Odesláno'; MOVES[DONE] = 'Předáno';
  RANK[PROCESSING] = 0; RANK[READY] = RANK[SENT] = 1; RANK[DONE] = 2;

  /* ── peníze a text ── */
  function money(o, v) {                             // „2479.00“ na „2 479 Kč“
    var c = o.price.currencyCode, p = v.split('.'), czk = c === 'CZK';
    return p[0].replace(/\B(?=(\d{3})+$)/g, NB) + (czk && p[1] === '00' ? '' : ',' + p[1]) + NB + (czk ? 'Kč' : c === 'EUR' ? '€' : c);
  }
  function zip(t) { return String(t || '').replace(/^(\d{3})(\d{2})$/, '$1' + NB + '$2'); }
  function lower(t) { return t.charAt(0).toLowerCase() + t.slice(1); }

  /* ── další krok: co má prodejce udělat, a tlačítka k tomu ── */
  // main = v detailu, kde je první krok hlavní tlačítko a je místo na celé vysvětlení
  function step(o, main) {
    var n = o.next, where = esc([o.shipping.name, o.place].filter(Boolean).join(': '));
    var label = {icon: 'download', label: 'Štítek', href: BASE + '/_objednavky/' + o.code + '.pdf'};
    var move = function (to) { return {icon: 'check', label: MOVES[to], act: 'move', v: to}; };
    var ship = {icon: 'refresh-cw', label: 'Založit znovu', act: 'ship'}, link = {icon: 'pencil', label: 'Doplnit číslo zásilky', act: 'link'};
    var pay = o.payment && {icon: 'external-link', label: (n.step === 'withdrawal' ? 'Vrátit peníze ve ' : 'Otevřít platbu ve ') + o.payment.gateway, href: o.payment.url};
    var solve = main ? null : [{icon: 'arrow-left', flip: true, label: 'Vyřešit', act: 'open'}];
    switch (n.step) {
      case 'withdrawal':
        return {tone: 'err', title: 'Vraťte peníze do ' + date(n.refundUntil, true),
          text: 'Zákazník odstoupil od smlouvy.' + (o.status.id === PROCESSING || o.status.id === READY ? ' Kus už neposílejte ani nepředávejte.'
            : main ? ' Počkat můžete, dokud kus nedostanete zpátky nebo zákazník nedoloží, že ho poslal.' : '')
            + (main ? ' Když peníze vrátíte ve ' + esc(o.payment ? o.payment.gateway : 'platební bráně') + ', objednávka se tu uzavře sama.' : '')
            + (n.reason ? '<br>Potvrzení odstoupení mu nedošlo, předejte mu ho jinak. ' + lines(n.reason) : ''),
          acts: [pay, {icon: 'check', label: 'Vyřízeno', act: 'closed'}]};
      case 'problem':
        return {tone: 'err', title: 'Vyřešte platbu', text: esc(n.reason), acts: solve || [pay, {icon: 'check', label: 'Vyřešeno', act: 'solved'}]};
      case 'mail':
        return {tone: 'err', title: 'Zákazníkovi nedošel e-mail', text: lines(n.reason), acts: solve || [{icon: 'send', label: 'Opravit adresu a poslat', act: 'letter'},
          {icon: 'check', label: 'Vyřešeno', act: 'letterdone'}]};
      case 'shipment-requested':
        return {tone: 'wait', title: 'Zakládá se zásilka', text: 'Štítek tu bude za chvíli.', acts: []};
      case 'shipment-created':
        return {title: 'Nalepte štítek a podejte balík', text: where + (main ? '' : '<br>Zásilka ' + esc(o.shipment.trackingNumber)), acts: [label, move(SENT)]};
      case 'shipment-failed':
        return {tone: 'err', title: 'Zásilka se nezaložila', text: lines(n.reason) + (main ? '<br>Když je chyba v údajích zákazníka, opravte je níž a založte zásilku znovu. '
            + 'Kdyby to nešlo, založte ji u dopravce ručně a doplňte sem její číslo.' : ''),
          acts: solve || [ship, link]};
      case 'shipment-unsure':
        return {tone: 'err', title: 'Zkontrolujte zásilku u dopravce', text: 'Spojení s dopravcem vypadlo a není jisté, jestli zásilka vznikla.'
          + (main ? ' Podívejte se do svého účtu u dopravce: když tam je, doplňte její číslo, jinak ji založte znovu.' : ''), acts: solve || [link, ship]};
      case 'send':
        return {title: 'Pošlete balík', text: where, acts: [move(SENT)]};
      case 'prepare':
        return {title: 'Připravte kus k vyzvednutí', text: 'Zákazník čeká na zprávu, že si může přijet.', acts: [move(READY)]};
      case 'hand-over':
        return {title: 'Předejte kus zákazníkovi', text: 'Zákazník ví, že si může přijet. Telefon ' + tel(o.phone), acts: [move(DONE)]};
      case 'deliver':
        return {title: 'Domluvte dovoz', text: where + '<br>Telefon ' + tel(o.phone), acts: [move(DONE)]};
    }
    return null;
  }

  /* ── přehled ── */
  function notices() {
    var data = view.data;
    KE.banner('test', data.test ? ic('info') + '<span><b>Zkušební režim.</b> Platby nejsou skutečné a zásilky se u dopravce nezakládají.</span>' : null, 'k-notice');
    KE.banner('setup', data.notices.length ? ic('triangle-alert') + '<div class="k-notice__body">'
      + data.notices.map(function (t) { return '<span>' + esc(t) + '</span>'; }).join('') + '</div>' : null, 'k-notice k-notice--warn o-tone');
    var sold = offered('sold'), again = offered('again'), wait = data.soldProducts.filter(function (p) { return !p.move; });
    var off = '<button class="k-btn k-btn--secondary k-btn--sm" type="button" data-sold="%">Přesunout do „' + esc(KE.meta('ke-sold')) + '“</button>';
    var note = function (key, title, products, text, acts) {
      KE.banner(key, products.length ? ic('package') + '<div class="k-notice__body"><span><b>' + title + '</b> ' + names(products) + '.' + text + '</span></div>'
        + (acts ? '<div class="k-notice__action">' + acts.replace('%', key) + '</div>' : '') : null, 'k-notice k-notice--warn o-tone');
    };
    note('sold', 'Na webu jsou pořád v nabídce prodané kusy:', sold.length ? sold : wait, sold.length ? '' : ' Zmizí, až úpravy publikujete.',
      sold.length ? off : KE.meta('ke-publish') === '1' ? '<a class="k-btn k-btn--secondary k-btn--sm" href="' + esc(BASE) + '/#publikovat">' + ic('cloud-upload') + 'Publikovat</a>' : '');
    note('again', 'Na webu jsou v nabídce kusy, které se už jednou prodaly:', again, ' Koupit je teď nejde.',
      off + '<button class="k-btn k-btn--secondary k-btn--sm" type="button" data-again-sell>Vrátit do prodeje</button>');
  }
  // prodané kusy, které web nabízí: sold = objednávka se teprve vyřizuje, again = je vyřízená, kus se vrátil nebo je to další stejný
  function offered(which) {
    return view.data.soldProducts.filter(function (p) { return p.move && p.release === (which === 'again'); });
  }
  function names(products) {
    return esc(products.slice(0, 3).map(function (p) { return p.name; }).join(', ')) + (products.length > 3 ? ' a další' : '');
  }
  function photo(o) { return o.product.mainImage && o.product.mainImage.name; }
  function trial(o) { return o.test ? ', zkušební' : ''; }
  function row(o) {
    var s = step(o);
    return '<li class="o-row' + (s.tone ? ' o-row--' + s.tone : '') + '" data-n="' + esc(o.code) + '">' + thumb(photo(o))
      + '<div class="o-row__what"><button class="o-open" type="button" data-act="open">' + esc(o.product.name) + '</button>'
      + '<span class="o-sub">' + esc(o.fullName) + ', ' + money(o, o.price.toPay) + '</span><span class="o-sub">' + esc(o.code) + ', ' + when(o.paidTime) + trial(o) + '</span></div>'
      + '<div class="o-row__next"><b>' + s.title + '</b><span>' + s.text + '</span>'
      + (o.remark ? '<span>Zákazník píše: „' + esc(ko.short(o.remark, 140)) + '“</span>' : '') + '</div>'
      + '<div class="o-row__acts">' + s.acts.filter(Boolean).map(function (b) { return button(b, 'k-btn--secondary'); }).join('') + '</div></li>';
  }
  // odstoupení, ke kterému se nenašla zaplacená objednávka
  function loose(w) {
    return '<li class="o-row o-row--err" data-w="' + w.id + '"><span class="k-thumb k-thumb--empty">' + ic('rotate-ccw') + '</span>'
      + '<div class="o-row__what"><b class="o-name">' + esc(w.fullName) + '</b><span class="o-sub">' + mailto(w.email) + '</span>'
      + '<span class="o-sub">' + when(w.creationTime) + '</span></div>'
      + '<div class="o-row__next"><b>Odstoupení bez objednávky</b><span>Zákazník napsal: ' + esc(w.contract) + '<br>Žádná zaplacená objednávka k tomu nesedí. Peníze by se vracely do '
      + date(w.refundUntil, true) + '.' + (w.error ? '<br>Potvrzení mu nedošlo: ' + esc(w.error) : '') + '</span></div>'
      + '<div class="o-row__acts">' + button({icon: 'check', label: 'Vyřízeno', act: 'closed'}, 'k-btn--secondary') + '</div></li>';
  }
  function render() {
    notices();
    var data = view.data, urgent = function (o) { return step(o).tone === 'err'; }, todo = data.todo;
    var rows = todo.filter(urgent).map(row).concat(data.withdrawals.map(loose), todo.filter(function (o) { return !urgent(o); }).map(row));
    ko.todo(rows, ['check', 'Nic nečeká', data.counts.paid ? 'Všechny objednávky jsou vyřízené.'
      : 'Až si někdo něco koupí, objednávka se ukáže tady a přijde vám e-mail.']);
    ko.waiting(rows.length);
    ko.lists(LISTS.map(function (l) { return [l[0], l[1], data.counts[l[0]]]; }));
    table();
    if (todo.some(function (o) { return o.next.step === 'shipment-requested'; })) ko.later(5000);
  }
  function under(o) {                                // co k názvu stavu ještě patří
    if (o.status.id === RECEIVED) return 'do ' + when(o.claimedUntil);
    if (o.status.id === CANCELED) return o.paid ? 'peníze vrácené' : 'nezaplacená';
    return o.refunded ? 'vráceno ' + money(o, o.refunded) : o.shipment && o.shipment.trackingNumber || '';
  }
  function table() {
    var unpaid = view.list === 'unpaid' && !view.q, rows = view.data.orders.map(function (o) {
      return '<tr data-n="' + esc(o.code) + '"><td><button class="o-open" type="button" data-act="open">' + esc(o.code) + '</button>' + sub(when(o.paidTime || o.creationTime) + trial(o)) + '</td>'
        + '<td class="is-wrap"><div class="k-entity">' + thumb(photo(o), true) + '<span class="k-entity__name">' + esc(o.product.name) + '</span></div></td>'
        + '<td class="is-wrap o-who">' + esc(o.fullName) + sub(o.company) + '</td><td class="is-wrap o-opt">' + esc(o.shipping.name) + '</td>'
        + '<td class="o-st">' + esc(o.status.name) + sub(under(o)) + '</td><td class="is-num">' + money(o, o.price.toPay) + '</td></tr>';
    });
    $('#oAll').innerHTML = (unpaid ? '<p class="o-hint">Kus drží nezaplacená objednávka jen po dobu platby, pak se vrátí do prodeje. Po 30 dnech se smaže i s údaji zákazníka.</p>' : '')
      + ko.table('<th>Objednávka</th><th>Kus</th><th>Zákazník</th><th class="o-opt">Doprava</th><th>Stav</th><th class="is-num">Celkem</th>', rows,
        unpaid && 'Žádná nezaplacená objednávka.')
      + ko.pager();
  }

  /* ── detail v zásuvce ── */
  // detail má objednávku zvlášť, jak ji vrací API; dál se s ním pracuje stejně jako s řádkem seznamu
  function flat(d) {
    return Object.assign({}, d.order, d, {fullName: d.order.billingAddress.fullName, remark: d.order.notes.customerRemark,
      product: d.order.items.filter(function (i) { return i.itemType === 'product'; })[0]});
  }
  function where(a) { return a.street + ' ' + a.houseNumber + '\n' + zip(a.zip) + ' ' + a.city; }
  function calm(o) {                                 // nic nečeká na prodejce
    switch (o.status.id) {
      case RECEIVED: return 'Zákazník má čas zaplatit do ' + clock(o.claimedUntil) + '. Do té doby kus nikdo jiný nekoupí.';
      case CANCELED: return o.paid ? 'Zákazník dostal zpátky ' + money(o, o.refunded) + '.' : 'Zákazník nezaplatil, kus se vrátil do prodeje.';
      case SENT: return 'Balík je na cestě k zákazníkovi.';
      case DONE: return 'Zákazník kus převzal.';
    }
    return '';
  }
  function show(d) {
    var o = view.item = flat(d), s = step(o, true), can = o.next.options, a = o.billingAddress, to = o.deliveryAddress, branch = o.shippingDetails;
    var now = s ? ko.now(s.tone, s.title, s.text, s.acts.filter(Boolean)) : ko.now('calm', esc(o.status.name), calm(o), []);
    var cost = o.items.filter(function (i) { return i.itemType === 'shipping'; })[0];
    var customer = [['Jméno', esc(a.fullName)],
      a.company && ['Firma', esc(a.company) + '<br>IČO ' + esc(a.companyId) + (a.vatId ? ', DIČ ' + esc(a.vatId) : '')],
      ['E-mail', mailto(o.email)], ['Telefon', tel(o.phone)],
      branch && ['Výdejní místo', lines([branch.name, [branch.street, [zip(branch.zipCode), branch.city].filter(Boolean).join(' ')]
        .filter(function (x) { return x && branch.name.indexOf(x) < 0; }).join(', ')].filter(Boolean).join('\n'))],
      to && ['Doručit na', lines([to.company, to.fullName, where(to)].filter(Boolean).join('\n'))],
      [o.delivery === 'address' && !to ? 'Adresa' : 'Adresa na doklad', lines(where(a))],
      o.remark && ['Poznámka zákazníka', lines(o.remark)]];
    var parcel = [];
    if (o.shipment && o.shipment.trackingUrl) parcel.push(button({icon: 'external-link', label: 'Sledovat', href: o.shipment.trackingUrl}, 'k-btn--secondary k-btn--sm'));
    if (can.label) parcel.push(button({icon: 'download', label: 'Štítek', href: BASE + '/_objednavky/' + o.code + '.pdf'}, 'k-btn--secondary k-btn--sm'));
    if (can.cancel) parcel.push(button({icon: 'x', label: 'Zrušit zásilku', act: 'unship'}, 'k-btn--ghost k-btn--sm'));
    if (can.create && o.next.step === 'send') parcel.push(button({icon: 'package', label: 'Založit zásilku', act: 'ship'}, 'k-btn--secondary k-btn--sm'),
      button({icon: 'pencil', label: 'Doplnit číslo', act: 'link'}, 'k-btn--ghost k-btn--sm'));
    var back = can.statuses.filter(function (x) { return RANK[x.id] < RANK[o.status.id] || (o.status.id === DONE && x.id === READY); });
    var skip = can.statuses.filter(function (x) { return back.indexOf(x) < 0 && !(s && s.acts.some(function (b) { return b && b.v === x.id; })); });
    var more = skip.map(function (x) { return button({icon: 'check', label: MOVES[x.id], act: 'move', v: x.id}, 'k-btn--secondary k-btn--sm'); })
      .concat(back.map(function (x) { return button({icon: 'rotate-ccw', label: 'Zpět na „' + x.name + '“', act: 'move', v: x.id}, 'k-btn--ghost k-btn--sm'); }));
    // po předání jen jako méně nápadná možnost, patří k ní až další stejný kus
    var returned = o.withdrawals.length || o.status.id === CANCELED;
    if (can.release) more[returned || o.test ? 'unshift' : 'push'](button({icon: 'package', label: 'Vrátit kus do prodeje', act: 'release'},
      (more.length && !returned ? 'k-btn--ghost' : 'k-btn--secondary') + ' k-btn--sm'));
    view.body.innerHTML = now
      + sec('Kus a cena', '<div class="k-entity o-piece">' + thumb(photo(o)) + '<a class="k-link" href="' + esc(o.productUrl) + '" target="_blank" rel="noopener">' + esc(o.product.name) + '</a></div>'
        + dl([['Cena kusu', money(o, o.product.itemPrice.withVat)], [esc(o.shipping.name), Number(cost.itemPrice.withVat) ? money(o, cost.itemPrice.withVat) : 'zdarma'],
          ['<b>Celkem</b>', '<b>' + money(o, o.price.toPay) + '</b>'], o.vatPayer && ['Z toho DPH', money(o, o.price.vat)],
          o.refunded && ['Vráceno zákazníkovi', money(o, o.refunded)]]))
      + sec('Zákazník', dl(customer) + acts(can.edit ? [button({icon: 'pencil', label: 'Upravit údaje', act: 'edit'}, 'k-btn--secondary k-btn--sm')] : []))
      + (parcel.length ? sec('Zásilka', (o.shipment && o.shipment.trackingNumber ? '<p class="o-code">' + esc(o.shipment.trackingNumber) + '</p>' : '') + acts(parcel)) : '')
      + ko.remark(o.notes.eshopRemark, true)
      + sec('Platba', dl([['Objednáno', full(o.creationTime)], ['Zaplaceno', o.paidTime ? full(o.paidTime) : 'zatím ne'], ['Způsob', esc(o.billingMethod.name)]])
        + acts(o.payment ? [button({icon: 'external-link', label: 'Otevřít ve ' + o.payment.gateway, href: o.payment.url}, 'k-btn--secondary k-btn--sm')] : []))
      + ((o.visit || []).length ? sec('Odkud přišel', dl(ko.rows(o.visit))) : '')
      + (o.emails.length ? sec('E-maily', '<ul class="o-mails">' + o.emails.map(email).join('') + '</ul>') : '')
      + (more.length ? sec('Změnit ručně', acts(more)) : '')
      + ko.log(o.orderHistory.map(function (e) { return [e.creationTime, e.user && e.user.name, e.text]; }));
    // e-maily a zásilka se dělají až po odpovědi serveru, výsledek je za chvíli
    var busy = o.next.step === 'shipment-requested' || o.emails.some(function (m) { return (m.status === 'waiting' || m.status === 'running') && !m.error; });
    if (busy) ko.poll();
  }
  function toSeller(kind) { return /-seller$/.test(kind); }
  function lost(o) { return o.emails.filter(function (m) { return m.status === 'failed' && !toSeller(m.kind); })[0]; }
  function email(m) {
    var note = {done: 'odesláno', resolved: 'neodešlo, vyřešeno jinak', failed: 'neodešlo. ' + m.error}[m.status]
      || (m.error ? 'zatím neodešlo, zkouší se znovu. ' + m.error : 'odesílá se');
    return '<li><div><span>' + esc(m.name) + '</span><span class="o-sub' + (m.status === 'failed' ? ' o-sub--err' : '') + '">' + (toSeller(m.kind) ? 'vám, ' : 'zákazníkovi, ') + lines(note) + '</span></div>'
      + '<button class="k-btn k-btn--ghost k-btn--sm" type="button" data-act="letter" data-v="' + esc(m.kind) + '">Poslat znovu</button></li>';
  }

  /* ── akce ── */
  function input(name, label, value, hint, attrs) {
    return '<label class="k-field"><span class="k-field__label">' + label + '</span><input class="k-input" name="' + name + '" value="' + esc(value || '') + '" autocomplete="off" spellcheck="false"' + (attrs || '') + '>'
      + (hint ? '<span class="k-field__hint">' + hint + '</span>' : '') + '</label>';
  }
  function tick(name, text, on) { return '<label class="o-tick"><input class="k-check" type="checkbox" name="' + name + '"' + (on ? ' checked' : '') + '><span>' + text + '</span></label>'; }
  function move(btn, o, to) {
    var name = o.next.options.statuses.filter(function (x) { return x.id === to; })[0].name;
    var said = 'Objednávka ' + o.code + ': ' + lower(name) + '.';
    if (RANK[to] <= RANK[o.status.id] || to === DONE) { direct(btn, 'status', o.code, {statusId: to}, said); return; }
    var sent = to === SENT;
    dialog({title: sent ? 'Označit jako odeslanou?' : 'Je připravená k vyzvednutí?', yes: MOVES[to], desc: esc(o.product.name) + ', ' + esc(o.fullName) + '.',
      body: tick('mail', sent ? 'Napsat zákazníkovi, že je balík na cestě' + (o.shipment && o.shipment.trackingUrl ? ', a poslat mu odkaz na sledování' : '')
        : 'Napsat zákazníkovi, že si může přijet', true),
      run: function (d) { return send('status', o.code, {statusId: to, suppressEmailSending: !$('[name="mail"]', d).checked}, said); }});
  }
  // údaje zákazníka v těle, které bere úprava objednávky
  function head(o) {
    var a = function (x) { return x && {fullName: x.fullName, streetWithNr: x.street + ' ' + x.houseNumber, city: x.city, zip: x.zip, company: x.company || ''}; };
    return {email: o.email, phone: o.phone, addressesEqual: o.addressesEqual, deliveryAddress: a(o.deliveryAddress),
      billingAddress: Object.assign(a(o.billingAddress), {companyId: o.billingAddress.companyId || '', vatId: o.billingAddress.vatId || ''})};
  }
  function place(key, a) {
    a = a || {};
    return input(key + '.fullName', 'Jméno a příjmení', a.fullName) + input(key + '.streetWithNr', 'Ulice a číslo domu', a.streetWithNr)
      + input(key + '.city', 'Město', a.city) + input(key + '.zip', 'PSČ', zip(a.zip), '', ' inputmode="numeric"');
  }
  function ship(b, o) {
    direct(b, 'shipment', o.code, {action: 'create'}, function (r) {
      var p = r.order.shipment;
      return p && p.trackingNumber ? 'Zásilka ' + p.trackingNumber + ' je založená.' : 'Zásilka se zase nezaložila.';
    });
  }
  function link(b, o) {
    dialog({title: 'Doplnit číslo zásilky', yes: 'Uložit', body: input('number', 'Číslo zásilky', '', 'Najdete ho ve svém účtu u dopravce, třeba Z 123 4567 890.'),
      run: function (d) { return send('shipment', o.code, {action: 'link', trackingNumber: val(d, 'number')}, 'Číslo zásilky je uložené.'); }});
  }
  function unship(b, o) {
    dialog({title: 'Zrušit zásilku ' + o.shipment.trackingNumber + '?', desc: 'Jde to, jen dokud balík nepodáte. Novou zásilku potom založíte tady.', yes: 'Zrušit zásilku',
      run: function () { return send('shipment', o.code, {action: 'cancel'}, 'Zásilka je zrušená.'); }});
  }
  function edit(b, o) {
    var h = head(o), a = h.billingAddress, ways = o.delivery === 'address', made = o.next.options.cancel;
    var d = dialog({title: 'Upravit údaje zákazníka', yes: 'Uložit', cls: 'k-dialog--lg',
      desc: made ? 'Zásilka ' + esc(o.shipment.trackingNumber) + ' zůstane s údaji, se kterými vznikla. Když měníte telefon nebo kam balík půjde, zrušte ji a založte znovu.' : '',
      body: '<div class="o-fields">' + input('email', 'E-mail', h.email, '', ' type="email"') + input('phone', 'Telefon', phone(h.phone), '', ' type="tel"') + place('billingAddress', a)
        + input('billingAddress.company', 'Firma, nepovinná', a.company) + input('billingAddress.companyId', 'IČO', a.companyId, '', ' inputmode="numeric"') + input('billingAddress.vatId', 'DIČ, nepovinné', a.vatId) + '</div>'
        + (ways ? tick('other', 'Doručit na jinou adresu', !h.addressesEqual) + '<div class="o-fields" data-other' + (h.addressesEqual ? ' hidden' : '') + '>' + place('deliveryAddress', h.deliveryAddress) + '</div>' : ''),
      run: function (d) {
        var x = {addressesEqual: !(ways && $('[name="other"]', d).checked), deliveryAddress: Object.assign({}, h.deliveryAddress), billingAddress: {}};
        d.querySelectorAll('input:not([type="checkbox"])').forEach(function (n) {
          var p = n.name.split('.');
          (p[1] ? x[p[0]] : x)[p[1] || p[0]] = n.value.trim();
        });
        return send('head', o.code, x, 'Údaje jsou uložené.');
      }});
    if (ways) $('[name="other"]', d).addEventListener('change', function (e) { $('[data-other]', d).hidden = !e.target.checked; });
  }
  function solved(b, o) {
    dialog({title: 'Je platba vyřešená?', desc: 'Objednávka pak pokračuje jako každá jiná.', yes: 'Vyřešeno',
      run: function () { return send('problem', o.code, {}, 'Vyřešeno.'); }});
  }
  function closed(b, o) {                        // o = objednávka, nebo odstoupení bez objednávky
    dialog({title: 'Je odstoupení vyřízené?', desc: o.next ? 'Potvrďte, až zákazníkovi vrátíte peníze.' : 'Potvrďte, až se se zákazníkem domluvíte.', yes: 'Vyřízeno',
      run: function () { return send('withdrawal', o.code || '', {id: o.next ? o.next.withdrawalId : o.id}, 'Odstoupení je vyřízené.'); }});
  }
  function letter(b, o) {
    var kind = b.dataset.v || lost(o).kind, name = o.emails.filter(function (m) { return m.kind === kind; })[0].name;
    var fix = !toSeller(kind) && o.next.options.edit;
    var go = function () { return send('email', o.code, {kind: kind}, 'E-mail se odesílá.'); };
    dialog({title: 'Poslat znovu', desc: esc(name), yes: 'Odeslat', body: fix ? input('email', 'E-mail zákazníka', o.email, '', ' type="email"') : '',
      run: function (d) {
        if (!fix || val(d, 'email') === o.email) return go();
        return send('head', o.code, Object.assign(head(o), {email: val(d, 'email')})).then(function (err) { return err || go(); });
      }});
  }
  function letterdone(b, o) { direct(b, 'email', o.code, {kind: lost(o).kind, resolved: true}, 'Vyřešeno.'); }
  function release(orders, what) {
    var said = function (r) {
      return r.stuck ? 'Koupit to už jde, do nabídky na webu to ale vraťte ručně. ' + r.stuck
        : r.moved.length ? 'Vráceno do prodeje. Na webu se ukáže, až úpravy publikujete.' : 'Vráceno do prodeje.';
    };
    dialog({title: 'Vrátit do prodeje?', desc: what + '. Na webu to půjde znovu koupit. Potvrďte, až máte kus zpátky, nebo když máte další stejný.', yes: 'Vrátit do prodeje',
      run: function () { return send('', '', {orders: orders}, said, '/api/orders/release'); }});
  }

  /* ── kusy v nabídce webu ── */
  document.addEventListener('click', function (e) {
    var t = e.target.closest && e.target;
    if (!t) return;
    var sold = t.closest('[data-sold]');
    if (sold) {
      direct(sold, '', '', {products: offered(sold.dataset.sold).map(function (p) { return p.code; })},
        'Přesunuto. Na web se to dostane, až úpravy publikujete.', '/api/orders/sold');
    }
    if (t.closest('[data-again-sell]')) release(offered('again').map(function (p) { return p.orderCode; }), names(offered('again')));
  });

  ko.start();
});
