// Formulář poptávky: odešle ho bez načtení stránky a ukáže, jak to dopadlo. Texty jsou v HTML, skript je jen ukazuje.
// data-poptavka-message="<důvod>": hláška po odeslání, důvody vypisuje hlavička www/poptavky/api.php
// data-poptavka-field="<pole>": hláška u pole, které je prázdné nebo špatně
(function () {
  'use strict';
  var form = document.querySelector('form[data-poptavka]');
  if (!form) return;
  var opened = Date.now(), field = form.elements, query = new URLSearchParams(location.search);
  var messages = document.querySelectorAll('[data-poptavka-message]');

  function show(reason) {
    var known = [].some.call(messages, function (m) { return m.dataset.poptavkaMessage === reason; });
    messages.forEach(function (m) { m.hidden = m.dataset.poptavkaMessage !== (known || !reason ? reason : 'error'); });
  }
  function check(input) {
    var error = form.querySelector('[data-poptavka-field="' + input.name + '"]'), ok = input.checkValidity();
    if (error) {
      error.hidden = ok;
      if (ok) input.removeAttribute('aria-invalid'); else input.setAttribute('aria-invalid', 'true');
    }
    return ok;
  }
  function done(reason) {
    form.hidden = reason === 'sent';
    show(reason);
  }

  ['zajem', 'kus'].forEach(function (name) { if (query.get(name)) field[name].value = query.get(name); });      // odkaz ze stránky kusu
  if (query.has('odeslano')) done('sent');                             // odeslal ho prohlížeč, skript tehdy neběžel
  else if (query.has('chyba')) done(query.get('chyba'));

  form.addEventListener('input', function (e) { if (e.target.hasAttribute('aria-invalid')) check(e.target); });
  form.addEventListener('submit', function (e) {
    e.preventDefault();
    var button = form.querySelector('[type="submit"]');
    if (button.getAttribute('aria-busy')) return;
    var wrong = [].filter.call(field, function (x) { return x.name && !check(x); });
    if (wrong.length) { wrong[0].focus(); return; }
    field.page_path.value = location.pathname;
    field.page_title.value = document.title;
    field.vyplneni.value = Math.round((Date.now() - opened) / 1000);
    show('');
    button.setAttribute('aria-busy', 'true');
    fetch(form.action, {method: 'POST', body: new FormData(form), headers: {Accept: 'application/json', 'X-Requested-With': 'fetch'}})
      .then(function (r) { return r.json(); })
      .then(function (r) { done(r.ok ? 'sent' : r.reason); }, function () { done('save_failed'); })
      .then(function () { button.removeAttribute('aria-busy'); });
  });
})();
