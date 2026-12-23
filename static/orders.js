/* Přehled objednávek (Khoder CMS, kostra stránky cms/app.py orders_page). Data a akce dává PHP část prodeje přes
   /api/orders ve tvaru Shoptet API, token k ní zná jen server editoru. Dialogy, zásuvku, hlášky a ikony sdílí
   s editor.js (window.KE), který se spouští až po tomhle souboru, proto čekání na DOMContentLoaded. */
document.addEventListener('DOMContentLoaded', function () {
  'use strict';

  var KE = window.KE, esc = KE.esc, ic = KE.ic, BASE = KE.meta('ke-base'), NB = String.fromCharCode(160);
  var $ = function (s, r) { return (r || document).querySelector(s); };
  if (!$('#oTodo')) return;                          // editor bez přístupu k objednávkám, stránka říká, co chybí
  var LISTS = [['paid', 'Zaplacené'], ['unpaid', 'Nezaplacené']];
  // stavy objednávky mají čísla z shop/lib/Orders.php a názvy chodí s daty
  var RECEIVED = -1, PROCESSING = -2, DONE = -3, CANCELED = -4, READY = 1, SENT = 2;
  var MOVES = {}, RANK = {};                         // text tlačítka a jak daleko objednávka v tom stavu je
  MOVES[READY] = 'Připraveno'; MOVES[SENT] = 'Odesláno'; MOVES[DONE] = 'Předáno';
  RANK[PROCESSING] = 0; RANK[READY] = RANK[SENT] = 1; RANK[DONE] = 2;
  var list = 'paid', q = '', page = 1;               // co ukazuje dolní karta
  var data = null, order = null, number = null;      // přehled, otevřená objednávka a její kód
  var seq = 0, at = 0, timer = 0, polls = 0, body = null;

  /* ── čas, peníze a text ── */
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
  function money(o, v) {                             // „2479.00“ na „2 479 Kč“
    var c = o.price.currencyCode, p = v.split('.'), czk = c === 'CZK';
    return p[0].replace(/\B(?=(\d{3})+$)/g, NB) + (czk && p[1] === '00' ? '' : ',' + p[1]) + NB + (czk ? 'Kč' : c === 'EUR' ? '€' : c);
  }
  function phone(t) { return String(t || '').replace(/^(\+\d{3})(\d{3})(\d{3})(\d{3})$/, ['$1', '$2', '$3', '$4'].join(NB)); }
  function tel(t) { return '<a class="k-link" href="tel:' + esc(t) + '">' + esc(phone(t)) + '</a>'; }
  function mailto(t) { return '<a class="k-link" href="mailto:' + esc(t) + '">' + esc(t) + '</a>'; }
  function zip(t) { return String(t || '').replace(/^(\d{3})(\d{2})$/, '$1' + NB + '$2'); }
  function lines(t) { return esc(t).replace(/\n/g, '<br>'); }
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
  function button(b, cls) {
    var inner = (b.flip ? '' : ic(b.icon)) + esc(b.label);
    return b.href ? '<a class="k-btn ' + cls + '" href="' + esc(b.href) + '" target="_blank" rel="noopener">' + inner + '</a>'
      : '<button class="k-btn ' + cls + '" type="button" data-act="' + b.act + '"' + (b.v ? ' data-v="' + esc(b.v) + '"' : '') + '>' + inner + '</button>';
  }
  function thumb(image, sm) {
    var cls = 'k-thumb' + (sm ? ' k-thumb--sm' : '');
    return image ? '<img class="' + cls + '" src="' + esc(image.name) + '" alt="" loading="lazy">' : '<span class="' + cls + ' k-thumb--empty">' + ic('image') + '</span>';
  }

  /* ── přehled ── */
  function load() {
    var mine = ++seq;
    clearTimeout(timer);
    return KE.api('GET', '/api/orders?list=' + list + '&page=' + page + '&q=' + encodeURIComponent(q)).then(function (r) {
      if (mine !== seq) return;                      // odpověď předběhl novější dotaz
      if (!r.ok) { broken(r.body.error); return; }
      data = r.body;
      at = Date.now();
      render();
    }, function () { if (mine === seq) broken(KE.meta('ke-offline') || 'Server editoru neodpovídá. Zkuste to za chvíli znovu.'); });
  }
  function broken(text) {
    if (data) { KE.toast(text, 'err'); return; }
    $('#oTodo').innerHTML = '<div class="k-state k-state--err"><span class="k-state__icon">' + ic('circle-alert') + '</span>'
      + '<h3 class="k-state__title">Objednávky se nenačetly</h3><p class="k-state__desc">' + lines(text) + '</p>'
      + '<div class="k-state__actions"><button class="k-btn k-btn--secondary" type="button" data-again>' + ic('refresh-cw') + 'Zkusit znovu</button></div></div>';
  }
  function notices() {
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
      sold.length ? off : KE.meta('ke-publish') === '1' ? '<a class="k-btn k-btn--secondary k-btn--sm" href="' + esc(BASE) + '/#publikovat">' + ic('send') + 'Publikovat</a>' : '');
    note('again', 'Na webu jsou v nabídce kusy, které se už jednou prodaly:', again, ' Koupit je teď nejde.',
      off + '<button class="k-btn k-btn--secondary k-btn--sm" type="button" data-again-sell>Vrátit do prodeje</button>');
  }
  // prodané kusy, které web nabízí: sold = objednávka se teprve vyřizuje, again = je vyřízená, kus se vrátil nebo je to další stejný
  function offered(which) {
    return data.soldProducts.filter(function (p) { return p.move && p.release === (which === 'again'); });
  }
  function names(products) {
    return esc(products.slice(0, 3).map(function (p) { return p.name; }).join(', ')) + (products.length > 3 ? ' a další' : '');
  }
  function trial(o) { return o.test ? ', zkušební' : ''; }
  function short(t) { return t.length > 140 ? t.slice(0, 137).replace(/\s+\S*$/, '') + '…' : t; }
  function row(o) {
    var s = step(o);
    return '<li class="o-row' + (s.tone ? ' o-row--' + s.tone : '') + '" data-n="' + esc(o.code) + '">' + thumb(o.product.mainImage)
      + '<div class="o-row__what"><button class="o-open" type="button" data-act="open">' + esc(o.product.name) + '</button>'
      + '<span class="o-sub">' + esc(o.fullName) + ', ' + money(o, o.price.toPay) + '</span><span class="o-sub">' + esc(o.code) + ', ' + when(o.paidTime) + trial(o) + '</span></div>'
      + '<div class="o-row__next"><b>' + s.title + '</b><span>' + s.text + '</span>'
      + (o.remark ? '<span>Zákazník píše: „' + esc(short(o.remark)) + '“</span>' : '') + '</div>'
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
    var urgent = function (o) { return step(o).tone === 'err'; }, todo = data.todo;
    var rows = todo.filter(urgent).map(row).concat(data.withdrawals.map(loose), todo.filter(function (o) { return !urgent(o); }).map(row));
    $('#oTodo').innerHTML = rows.length ? '<ul class="o-todo">' + rows.join('') + '</ul>'
      : '<div class="k-state k-state--row"><span class="k-state__icon">' + ic('check') + '</span><div><h3 class="k-state__title">Nic nečeká</h3>'
        + '<p class="k-state__desc">' + (data.counts.paid ? 'Všechny objednávky jsou vyřízené.' : 'Až si někdo něco koupí, objednávka se ukáže tady a přijde vám e-mail.') + '</p></div></div>';
    $('#oTodoMeta').textContent = rows.length ? KE.plural(rows.length, 'čeká', 'čekají', 'čeká') + ' na vás' : '';
    $('#oSeg').innerHTML = LISTS.map(function (l) {
      return '<button class="k-seg__opt" type="button" role="radio" aria-checked="' + (l[0] === list && !q) + '" data-list="' + l[0] + '">' + l[1]
        + ' <span class="k-seg__count">' + data.counts[l[0]] + '</span></button>';
    }).join('');
    table();
    if (todo.some(function (o) { return o.next.step === 'shipment-requested'; })) timer = setTimeout(load, 5000);
  }
  function under(o) {                                // co k názvu stavu ještě patří
    if (o.status.id === RECEIVED) return 'do ' + when(o.claimedUntil);
    if (o.status.id === CANCELED) return o.paid ? 'peníze vrácené' : 'nezaplacená';
    return o.refunded ? 'vráceno ' + money(o, o.refunded) : o.shipment && o.shipment.trackingNumber || '';
  }
  function sub(t) { return t ? '<div class="o-sub">' + esc(t) + '</div>' : ''; }
  function table() {
    var rows = data.orders.map(function (o) {
      return '<tr data-n="' + esc(o.code) + '"><td><button class="o-open" type="button" data-act="open">' + esc(o.code) + '</button>' + sub(when(o.paidTime || o.creationTime) + trial(o)) + '</td>'
        + '<td class="is-wrap"><div class="k-entity">' + thumb(o.product.mainImage, true) + '<span class="k-entity__name">' + esc(o.product.name) + '</span></div></td>'
        + '<td class="is-wrap o-who">' + esc(o.fullName) + sub(o.company) + '</td><td class="is-wrap o-opt">' + esc(o.shipping.name) + '</td>'
        + '<td class="o-st">' + esc(o.status.name) + sub(under(o)) + '</td><td class="is-num">' + money(o, o.price.toPay) + '</td></tr>';
    });
    var hint = list === 'unpaid' && !q ? '<p class="o-hint">Kus drží nezaplacená objednávka jen po dobu platby, pak se vrátí do prodeje. Po 30 dnech se smaže i s údaji zákazníka.</p>' : '';
    var p = data.paginator, turn = function (to, text, off) {
      return '<button class="k-btn k-btn--secondary k-btn--sm" type="button" data-page="' + to + '"' + (off ? ' disabled' : '') + '>' + text + '</button>';
    };
    $('#oAll').innerHTML = hint + (rows.length
      ? '<div class="k-card__table"><table class="k-table o-list"><thead><tr><th>Objednávka</th><th>Kus</th><th>Zákazník</th><th class="o-opt">Doprava</th><th>Stav</th><th class="is-num">Celkem</th></tr></thead><tbody>'
        + rows.join('') + '</tbody></table></div>'
      : '<p class="o-none">' + (q ? 'Nic nenalezeno.' : list === 'unpaid' ? 'Žádná nezaplacená objednávka.' : 'Zatím tu nic není.') + '</p>')
      + (p.pageCount > 1 ? '<div class="k-card__foot o-pager"><span class="o-sub">Strana ' + p.page + ' z ' + p.pageCount + '</span>'
        + turn(p.page - 1, ic('chevron-left') + 'Novější', p.page < 2) + turn(p.page + 1, 'Starší' + ic('chevron-right'), p.page >= p.pageCount) + '</div>' : '');
  }

  /* ── detail v zásuvce ── */
  // detail má objednávku zvlášť, jak ji vrací API; dál se s ním pracuje stejně jako s řádkem seznamu
  function flat(d) {
    return Object.assign({}, d.order, d, {fullName: d.order.billingAddress.fullName, remark: d.order.notes.customerRemark,
      product: d.order.items.filter(function (i) { return i.itemType === 'product'; })[0]});
  }
  function address(code) {
    var u = new URL(location.href);
    if (code) u.searchParams.set('code', code); else u.searchParams.delete('code');
    history.replaceState(null, '', u);
  }
  function open(code) {
    number = code;
    order = null;
    polls = 0;
    address(code);
    body = KE.sheet('Objednávka ' + code, {name: 'order', cls: 'k-drawer--md o-sheet',
      back: function () { return $('[data-n="' + code + '"] .o-open'); },
      onClose: function () { number = order = null; address(null); }});
    body.innerHTML = '<div class="o-load"><span class="k-skel k-skel--block"></span></div>';
    refresh();
  }
  function refresh() {
    var n = number;
    KE.api('GET', '/api/orders/detail?code=' + encodeURIComponent(n)).then(function (r) {
      if (n !== number) return;
      if (r.ok) { show(r.body); return; }
      if (order) KE.toast(r.body.error, 'err'); else body.innerHTML = '<p class="o-none">' + lines(r.body.error) + '</p>';
    }, KE.offline);
  }
  function sec(title, html) { return '<section class="k-block"><h3 class="o-sec">' + title + '</h3>' + html + '</section>'; }
  function dl(rows) {
    return '<dl class="k-dl o-dl">' + rows.filter(Boolean).map(function (r) { return '<dt>' + r[0] + '</dt><dd>' + r[1] + '</dd>'; }).join('') + '</dl>';
  }
  function acts(buttons) { return buttons.length ? '<div class="o-acts">' + buttons.join('') + '</div>' : ''; }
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
    var o = order = flat(d), s = step(o, true), can = o.next.options, a = o.billingAddress, to = o.deliveryAddress, branch = o.shippingDetails;
    var now = s ? '<div class="o-now' + (s.tone ? ' o-now--' + s.tone : '') + '" tabindex="-1"><b>' + s.title + '</b><p>' + s.text + '</p>'
        + (s.acts.length ? '<div class="o-now__acts">' + s.acts.filter(Boolean).map(function (b, i) { return button(b, i ? 'k-btn--secondary' : 'k-btn--primary'); }).join('') + '</div>' : '') + '</div>'
      : '<div class="o-now o-now--calm" tabindex="-1"><b>' + esc(o.status.name) + '</b><p>' + calm(o) + '</p></div>';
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
    var mine = o.notes.eshopRemark;
    body.innerHTML = now
      + sec('Kus a cena', '<div class="k-entity o-piece">' + thumb(o.product.mainImage) + '<a class="k-link" href="' + esc(o.productUrl) + '" target="_blank" rel="noopener">' + esc(o.product.name) + '</a></div>'
        + dl([['Cena kusu', money(o, o.product.itemPrice.withVat)], [esc(o.shipping.name), Number(cost.itemPrice.withVat) ? money(o, cost.itemPrice.withVat) : 'zdarma'],
          ['<b>Celkem</b>', '<b>' + money(o, o.price.toPay) + '</b>'], o.vatPayer && ['Z toho DPH', money(o, o.price.vat)],
          o.refunded && ['Vráceno zákazníkovi', money(o, o.refunded)]]))
      + sec('Zákazník', dl(customer) + acts(can.edit ? [button({icon: 'pencil', label: 'Upravit údaje', act: 'edit'}, 'k-btn--secondary k-btn--sm')] : []))
      + (parcel.length ? sec('Zásilka', (o.shipment && o.shipment.trackingNumber ? '<p class="o-code">' + esc(o.shipment.trackingNumber) + '</p>' : '') + acts(parcel)) : '')
      + sec('Vaše poznámka', (mine ? '<p class="o-text">' + lines(mine) + '</p>' : '')
        + acts([button({icon: mine ? 'pencil' : 'plus', label: mine ? 'Upravit poznámku' : 'Přidat poznámku', act: 'note'}, 'k-btn--secondary k-btn--sm')]))
      + sec('Platba', dl([['Objednáno', full(o.creationTime)], ['Zaplaceno', o.paidTime ? full(o.paidTime) : 'zatím ne'], ['Způsob', esc(o.billingMethod.name)]])
        + acts(o.payment ? [button({icon: 'external-link', label: 'Otevřít ve ' + o.payment.gateway, href: o.payment.url}, 'k-btn--secondary k-btn--sm')] : []))
      + (o.emails.length ? sec('E-maily', '<ul class="o-mails">' + o.emails.map(email).join('') + '</ul>') : '')
      + (more.length ? sec('Změnit ručně', acts(more)) : '')
      + sec('Historie', '<ol class="o-log">' + o.orderHistory.map(function (e) {
        return '<li><span class="o-sub">' + when(e.creationTime) + (e.user ? ', ' + esc(e.user.name) : '') + '</span>' + lines(e.text) + '</li>';
      }).join('') + '</ol>');
    // e-maily a zásilka se dělají až po odpovědi serveru, výsledek je za chvíli
    var busy = o.next.step === 'shipment-requested' || o.emails.some(function (m) { return (m.status === 'waiting' || m.status === 'running') && !m.error; });
    if (busy && polls++ < 6) setTimeout(function () { if (number === o.code && order === o) refresh(); }, 2500);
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
  // Pošle akci a překreslí, co se jí změnilo. Vrací Promise s textem chyby, nebo null.
  function send(op, code, more, said, url) {
    return KE.api('POST', url || '/api/orders', Object.assign({op: op, code: code}, more)).then(function (r) {
      if (!r.ok) {
        if (r.status === 409) { load(); if (number) refresh(); }
        return r.body.error || 'Nepovedlo se to.';
      }
      var d = r.body.order;
      if (d && d.order.code === number) { polls = 0; show(d); }
      if (said) KE.toast(typeof said === 'function' ? said(r.body) : said, 'ok');
      load();
      return null;
    }, function () { return KE.meta('ke-offline') || 'Server editoru neodpovídá. Zkuste to za chvíli znovu.'; });
  }
  function busy(b, on) { if (b && b.isConnected) { b.disabled = on; b.setAttribute('aria-busy', String(on)); } }
  function direct(btn, op, code, more, said, url) {
    busy(btn, true);
    send(op, code, more, said, url).then(function (err) { busy(btn, false); if (err) KE.toast(err, 'err'); });
  }
  // Dialog akce: zůstane otevřený, dokud ji server nepřijme. o.body = pole, o.run(dialog) = Promise z send()
  function dialog(o) {
    var d = KE.dialog('<form class="o-form" novalidate><div class="k-dialog__head"><div><h2 class="k-dialog__title">' + esc(o.title) + '</h2>'
      + (o.desc ? '<p class="k-dialog__desc">' + o.desc + '</p>' : '') + '</div><button class="k-ibtn" type="button" data-close aria-label="Zavřít">' + ic('x') + '</button></div>'
      + '<div class="k-dialog__body">' + (o.body || '') + '<p class="k-field__error" role="alert" hidden></p></div>'
      + '<div class="k-dialog__foot"><button class="k-btn k-btn--secondary" type="button" data-close>Zrušit</button>'
      + '<button class="k-btn k-btn--primary" type="submit">' + esc(o.yes) + '</button></div></form>', null, o.cls);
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
  function input(name, label, value, hint, attrs) {
    return '<label class="k-field"><span class="k-field__label">' + label + '</span><input class="k-input" name="' + name + '" value="' + esc(value || '') + '" autocomplete="off" spellcheck="false"' + (attrs || '') + '>'
      + (hint ? '<span class="k-field__hint">' + hint + '</span>' : '') + '</label>';
  }
  function tick(name, text, on) { return '<label class="o-tick"><input class="k-check" type="checkbox" name="' + name + '"' + (on ? ' checked' : '') + '><span>' + text + '</span></label>'; }
  function val(d, name) { return $('[name="' + name + '"]', d).value.trim(); }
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
  var ACTS = {
    open: function (b, o) { open(o.code); },
    move: function (b, o) { move(b, o, Number(b.dataset.v)); },
    ship: function (b, o) {
      direct(b, 'shipment', o.code, {action: 'create'}, function (r) {
        var p = r.order.shipment;
        return p && p.trackingNumber ? 'Zásilka ' + p.trackingNumber + ' je založená.' : 'Zásilka se zase nezaložila.';
      });
    },
    link: function (b, o) {
      dialog({title: 'Doplnit číslo zásilky', yes: 'Uložit', body: input('number', 'Číslo zásilky', '', 'Najdete ho ve svém účtu u dopravce, třeba Z 123 4567 890.'),
        run: function (d) { return send('shipment', o.code, {action: 'link', trackingNumber: val(d, 'number')}, 'Číslo zásilky je uložené.'); }});
    },
    unship: function (b, o) {
      dialog({title: 'Zrušit zásilku ' + o.shipment.trackingNumber + '?', desc: 'Jde to, jen dokud balík nepodáte. Novou zásilku potom založíte tady.', yes: 'Zrušit zásilku',
        run: function () { return send('shipment', o.code, {action: 'cancel'}, 'Zásilka je zrušená.'); }});
    },
    edit: function (b, o) {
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
    },
    note: function (b, o) {
      dialog({title: 'Vaše poznámka', desc: 'Zákazník ji neuvidí.', yes: 'Uložit',
        body: '<textarea class="k-input" name="note" rows="4" maxlength="2000" aria-label="Poznámka">' + esc(o.notes.eshopRemark || '') + '</textarea>',
        run: function (d) { return send('notes', o.code, {eshopRemark: val(d, 'note')}, 'Poznámka je uložená.'); }});
    },
    solved: function (b, o) {
      dialog({title: 'Je platba vyřešená?', desc: 'Objednávka pak pokračuje jako každá jiná.', yes: 'Vyřešeno',
        run: function () { return send('problem', o.code, {}, 'Vyřešeno.'); }});
    },
    closed: function (b, o) {                        // o = objednávka, nebo odstoupení bez objednávky
      dialog({title: 'Je odstoupení vyřízené?', desc: o.next ? 'Potvrďte, až zákazníkovi vrátíte peníze.' : 'Potvrďte, až se se zákazníkem domluvíte.', yes: 'Vyřízeno',
        run: function () { return send('withdrawal', o.code || '', {id: o.next ? o.next.withdrawalId : o.id}, 'Odstoupení je vyřízené.'); }});
    },
    letter: function (b, o) {
      var kind = b.dataset.v || lost(o).kind, name = o.emails.filter(function (m) { return m.kind === kind; })[0].name;
      var fix = !toSeller(kind) && o.next.options.edit;
      var go = function () { return send('email', o.code, {kind: kind}, 'E-mail se odesílá.'); };
      dialog({title: 'Poslat znovu', desc: esc(name), yes: 'Odeslat', body: fix ? input('email', 'E-mail zákazníka', o.email, '', ' type="email"') : '',
        run: function (d) {
          if (!fix || val(d, 'email') === o.email) return go();
          return send('head', o.code, Object.assign(head(o), {email: val(d, 'email')})).then(function (err) { return err || go(); });
        }});
    },
    letterdone: function (b, o) { direct(b, 'email', o.code, {kind: lost(o).kind, resolved: true}, 'Vyřešeno.'); },
    release: function (b, o) { release([o.code], esc(o.product.name)); }
  };
  function release(orders, what) {
    var said = function (r) {
      return r.stuck ? 'Koupit to už jde, do nabídky na webu to ale vraťte ručně. ' + r.stuck
        : r.moved.length ? 'Vráceno do prodeje. Na webu se ukáže, až úpravy publikujete.' : 'Vráceno do prodeje.';
    };
    dialog({title: 'Vrátit do prodeje?', desc: what + '. Na webu to půjde znovu koupit. Potvrďte, až máte kus zpátky, nebo když máte další stejný.', yes: 'Vrátit do prodeje',
      run: function () { return send('', '', {orders: orders}, said, '/api/orders/release'); }});
  }

  /* ── ovládání ── */
  document.addEventListener('click', function (e) {
    var t = e.target.closest && e.target;
    if (!t) return;
    var b = t.closest('[data-act]'), host = t.closest('[data-n], [data-w]');
    if (b) {
      if (b.closest('.o-sheet')) { ACTS[b.dataset.act](b, order); return; }
      if (host) {
        var o = host.dataset.w ? data.withdrawals.filter(function (w) { return String(w.id) === host.dataset.w; })[0]
          : data.todo.concat(data.orders).filter(function (x) { return x.code === host.dataset.n; })[0];
        ACTS[b.dataset.act](b, o);
      }
      return;
    }
    if (host && host.tagName === 'TR' && !t.closest('a, button')) { open(host.dataset.n); return; }
    if (t.closest('[data-again]')) { load(); return; }
    var sold = t.closest('[data-sold]');
    if (sold) {
      direct(sold, '', '', {products: offered(sold.dataset.sold).map(function (p) { return p.code; })},
        'Přesunuto. Na web se to dostane, až úpravy publikujete.', '/api/orders/sold');
      return;
    }
    if (t.closest('[data-again-sell]')) {
      release(offered('again').map(function (p) { return p.orderCode; }), names(offered('again')));
      return;
    }
    var l = t.closest('[data-list]'), p = t.closest('[data-page]');
    if (l) { list = l.dataset.list; q = $('#oSearch').value = ''; page = 1; load(); }
    if (p && !p.disabled) { page = Number(p.dataset.page); load(); }
  });
  var typing = 0;
  $('#oSearch').addEventListener('input', function () {
    clearTimeout(typing);
    typing = setTimeout(function () { q = $('#oSearch').value.trim(); page = 1; load(); }, 300);
  });
  // stránka bývá otevřená celý den: po návratu k ní ukázat, co je nového
  document.addEventListener('visibilitychange', function () {
    if (document.hidden || Date.now() - at < 30000) return;
    load();
    if (number) refresh();
  });
  load();
  var asked = new URL(location.href).searchParams.get('code');       // odkaz z e-mailu prodejci
  if (asked) open(asked);
});
