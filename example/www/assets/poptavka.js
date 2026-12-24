// Formulář poptávky: odešle ho bez načtení stránky a ukáže, jak to dopadlo. Texty jsou v HTML, skript je jen ukazuje.
// data-poptavka-message="<důvod>": hláška po odeslání, důvody vypisuje hlavička www/poptavky/api.php
// data-poptavka-field="<pole>": hláška u pole, které je prázdné nebo špatně
// Měření (cms/measurement/mereni.js) poslouchá události form:sent a form:error, bez něj je nikdo nečte.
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
  function tell(name, detail) { form.dispatchEvent(new CustomEvent('form:' + name, {bubbles: true, detail: detail})); }
  // kus jen z odkazu na jeho stránce: co do pole napíše zákazník, do měření nepatří
  function lead(id) {
    var kind = form.querySelector('[name="zajem"]:checked'), piece = field.kus.value;
    return {id: id, type: kind ? kind.value : '', item: piece === query.get('kus') ? piece : '', email: field.email.value, phone: field.telefon.value};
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
    if (wrong.length) { wrong[0].focus(); tell('error', {error: 'invalid_' + wrong[0].name}); return; }
    field.page_path.value = location.pathname;
    field.page_title.value = document.title;
    field.vyplneni.value = Math.round((Date.now() - opened) / 1000);
    show('');
    button.setAttribute('aria-busy', 'true');
    fetch(form.action, {method: 'POST', body: new FormData(form), headers: {Accept: 'application/json', 'X-Requested-With': 'fetch'}})
      .then(function (r) { return r.json(); })
      .catch(function () { return {ok: false, reason: 'save_failed'}; })
      .then(function (r) {
        if (!r.ok) tell('error', {error: r.reason}); else if (!r.silent) tell('sent', lead(r.lead_id));
        done(r.ok ? 'sent' : r.reason);
      })
      .then(function () { button.removeAttribute('aria-busy'); });
  });
})();
