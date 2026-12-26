# -*- coding: utf-8 -*-
"""Připojení AI asistenta ve službě editoru (CMS_MCP=1): adresy serveru MCP a OAuth, stránka souhlasu a stránka Připojení.

  /.well-known/…            metadata pro Claude a ChatGPT (oauth.py), ostatní tamní adresy 404
  /mcp                      server MCP (mcp.py), jen s platným tokenem, jen POST
  /oauth/authorize          souhlas přihlášeného uživatele, bez přihlášení nejdřív přihlašovací stránka
  /oauth/token, register, revoke    rozhraní aplikací bez cookie, proto bez kontroly Origin
  /_pripojeni               kdo je připojený, tlačítko Odpojit a jak se připojit
  /_pripojeni/odpojit       formulář Odpojit; editor ukončí svoje připojení, admin čí chce

Požadavky sem posílá editor.Handler, který už ověřil Host. Bez CMS_MCP tenhle modul nevznikne a adresy neexistují.
"""
import html
import json
import re
import time
import urllib.parse

import apply as A
import mcp as M
import oauth as O
import publish as P

PAGE, DISCONNECT = "/_pripojeni", "/_pripojeni/odpojit"
JSON_CT, HTML_CT = "application/json; charset=utf-8", "text/html; charset=utf-8"
# po Povolit prohlížeč odchází do aplikace a Chrome hlídá podle form-action i přesměrování po odeslání formuláře
CONSENT_CSP = ("default-src 'none'; style-src 'self'; font-src 'self'; img-src 'self' data:; form-action 'self' %s; "
               "frame-ancestors 'none'; base-uri 'none'" % " ".join(O.ORIGINS))
FIELDS = ("response_type", "client_id", "redirect_uri", "state", "code_challenge", "code_challenge_method", "resource")
MAY = (("book-open", "číst texty webu, údaje pro vyhledávače a položky, které v editoru upravujete"),
       ("file-pen-line", "ukládat úpravy textů jako koncept do Změn pod vaším jménem"))
MUST_NOT = "Publikovat nemůže. Na web úpravy pustí až člověk v&nbsp;editoru."


def _first(q):
    """Parametry s jedinou hodnotou: opakovaný parametr OAuth zakazuje, proto se zahodí (a žádost neprojde)."""
    return {k: v[0] for k, v in q.items() if len(v) == 1}


def _day(t):
    d = time.localtime(t)
    return "%d. %d. %d" % (d.tm_mday, d.tm_mon, d.tm_year)


def _when(t):
    d = time.localtime(t)
    return "%s %d:%02d" % (_day(t), d.tm_hour, d.tm_min)


class Connect:
    """app = editor.App ve službě s přihlášením. Metody get a post vracejí odpověď přes h = editor.Handler."""

    def __init__(self, app):
        base = "%s://%s" % (app.public.scheme, app.public.netloc)
        self.app, self.base = app, base
        self.oauth = O.OAuth(app.sessions, app.users, base, "Editor webu %s" % app.title)
        self.mcp = M.Mcp(app.web, base)

    @staticmethod
    def owns(path):
        return path in (O.PATH, PAGE, DISCONNECT) or path.startswith((O.WELL_KNOWN, "/oauth/"))

    # ── HTTP ──
    def get(self, h, path, q):
        if path.startswith(O.WELL_KNOWN):
            doc = self.oauth.metadata(path)
            return self._json(h, doc) if doc else self._json(h, {"error": "not_found"}, 404)
        if path == O.PATH:                               # proud událostí server nenabízí
            if not self._caller(h):
                return self._challenge(h)
            return self._json(h, {"error": "method_not_allowed"}, 405, {"Allow": "POST"})
        if path == O.AUTHORIZE:
            return self._authorize(h, q)
        if path == PAGE:
            if not h._auth_ok():
                return h._deny(path)
            with A.acting(h.user, h._ip()):
                return h._send(self.page(h.user, "odpojeno" in q), HTML_CT)
        return self._json(h, {"error": "not_found"}, 404)

    def post(self, h, path, raw):
        if path == O.PATH:
            return self._call(h, raw)
        if path in (O.TOKEN, O.REGISTER, O.REVOKE):
            return self._oauth(h, path, raw)
        if path in (O.AUTHORIZE, DISCONNECT):
            if not h._form_ok():
                return h._send("Odmítnuto: formulář jen ze stránky editoru.", "text/plain; charset=utf-8", 403)
            form = _first(urllib.parse.parse_qs(raw.decode("utf-8", "replace"), keep_blank_values=True))
            if not h._auth_ok():                         # přihlášení mezitím vypršelo, po něm se stránka ukáže znovu
                again = (O.AUTHORIZE + "?" + urllib.parse.urlencode({k: form[k] for k in FIELDS if k in form})
                         if path == O.AUTHORIZE else PAGE)
                return h._see_other("/prihlaseni?dalsi=" + urllib.parse.quote(again, safe=""))
            return self._decide(h, form) if path == O.AUTHORIZE else self._disconnect(h, form)
        return self._json(h, {"error": "not_found"}, 404)

    @staticmethod
    def _json(h, data, code=200, headers=None):
        body = b"" if data is None else json.dumps(data, ensure_ascii=False).encode("utf-8")
        return h._send(body, JSON_CT, code, headers)

    # ── server MCP ──
    def _caller(self, h):
        """Připojení a jeho uživatel podle tokenu, nebo None. Role a jméno jsou vždy dnešní ze souboru uživatelů."""
        link = self.oauth.check(h.headers.get("Authorization"))
        user = self.app.users.info(link["login"]) if link else None
        return dict(user, id=link["id"], client=link["client"]) if user else None

    def _challenge(self, h):
        return self._json(h, {"error": "unauthorized"}, 401,
                          {"WWW-Authenticate": self.oauth.challenge(bool(h.headers.get("Authorization")))})

    def _call(self, h, raw):
        origin = h.headers.get("Origin")                 # server bez prohlížeče Origin neposílá, cizí stránka ano
        if origin and origin not in O.ORIGINS and origin not in self.app.origins():
            return self._json(h, {"error": "forbidden_origin"}, 403)
        who = self._caller(h)
        if not who:
            return self._challenge(h)
        code, body = self.mcp.handle(raw, h.headers.get("Content-Type"), h.headers.get("MCP-Protocol-Version"), who, h._ip())
        return self._json(h, body, code)

    # ── OAuth ──
    def _oauth(self, h, path, raw):
        try:
            if path == O.REGISTER:
                try:
                    data = json.loads(raw)
                except (ValueError, RecursionError):
                    raise O.OAuthError("invalid_client_metadata", "Expected a JSON body.") from None
                return self._json(h, O.register(data), 201)
            form = _first(urllib.parse.parse_qs(raw.decode("utf-8", "replace"), keep_blank_values=True))
            if path == O.REVOKE:
                self.oauth.revoke_token(form.get("token"))
                return self._json(h, {})
            return self._json(h, self.oauth.token(form), headers={"Pragma": "no-cache"})
        except O.OAuthError as e:
            return self._json(h, e.json(), e.status)

    def _request(self, h, params):
        """Žádost o souhlas, nebo None, když už odpověď odešla (cizí aplikace, chyba vrácená aplikaci)."""
        try:
            req = self.oauth.request(params)
        except O.UnknownClient:
            h._send(self.stranger_page(), HTML_CT, 400, {"Content-Security-Policy": CONSENT_CSP})
            return None
        if req["error"]:
            h._see_other(self.oauth.back(req, error=req["error"]))
            return None
        return req

    def _authorize(self, h, q):
        params = _first(q)
        req = self._request(h, params)
        if req is None:
            return None
        if not h._auth_ok():
            return h._deny(O.AUTHORIZE)
        return h._send(self.consent_page(req, params, h.user), HTML_CT,
                       headers={"Content-Security-Policy": CONSENT_CSP, "X-Frame-Options": "DENY"})

    def _decide(self, h, form):
        req = self._request(h, form)
        if req is None:
            return None
        if form.get("rozhodnuti") != "povolit":
            return h._see_other(self.oauth.back(req, error="access_denied"))
        self._log(h, "mcp-connect", req["client"].name)
        return h._see_other(self.oauth.back(req, code=self.oauth.code(req, h.user["login"])))

    def _disconnect(self, h, form):
        link = int(form["id"]) if re.fullmatch(r"[0-9]{1,18}", form.get("id") or "", re.A) else 0
        hit = next((c for c in self.oauth.links() if c["id"] == link), None)
        if self.oauth.revoke(link, None if h.user["role"] == "admin" else h.user["login"]):
            self._log(h, "mcp-disconnect", hit["client"] if hit else "", hit["login"] if hit else "")
        return h._see_other(PAGE + "?odpojeno=1")        # připojení, které už skončilo, je taky odpojené

    def _log(self, h, action, client, owner=None):
        with A.acting(h.user, h._ip()):
            self.app.web.editor.audit(action, via=client, **({"owner": owner} if owner else {}))

    # ── stránky ──
    def _card(self, title, inner):
        """Samostatná stránka s kartou jako přihlášení."""
        return self.app.auth_page(title, '<div class="k-auth">%s\n%s</div>' % (self.app.auth_brand(), inner))

    def consent_page(self, req, params, user):
        esc, ic, name = html.escape, self.app.web.host.ic, req["client"].name
        hidden = "".join('<input type="hidden" name="%s" value="%s">' % (k, esc(params[k])) for k in FIELDS if k in params)
        rows = "".join('<li>%s<span>%s</span></li>' % (ic(i), esc(t)) for i, t in MAY)
        host = urllib.parse.urlsplit(req["redirect_uri"]).netloc
        return self._card("Připojit %s" % name, """<form class="k-auth__card" method="post" action="%s">%s
    <h1 class="k-auth__title">Připojit %s k editoru?</h1>
    <p class="k-auth__desc">Přihlášený uživatel: %s</p>
    <div class="k-scope h-scope"><b>%s bude moct:</b><ul>%s</ul></div>
    <div class="k-notice">%s<span>%s</span></div>
    <div class="k-stack h-login">
      <button class="k-btn k-btn--primary k-btn--block" type="submit" name="rozhodnuti" value="povolit">Povolit</button>
      <button class="k-btn k-btn--secondary k-btn--block" type="submit" name="rozhodnuti" value="odmitnout">Odmítnout</button>
    </div>
    <div class="k-auth__foot">Potom se vrátíte na %s. Odpojit ho můžete kdykoli v&nbsp;editoru na stránce Připojení.</div>
  </form>""" % (O.AUTHORIZE, hidden, name, esc(user.get("name") or user["login"]), name, rows, ic("lock"), MUST_NOT, esc(host)))

    def stranger_page(self):
        return self._card("Připojení", """<div class="k-auth__card">
    <h1 class="k-auth__title">Tuhle aplikaci připojit nejde</h1>
    <p class="k-auth__desc">K&nbsp;editoru se připojí jen Claude a ChatGPT. Tahle žádost přišla odjinud nebo není celá.
      Spusťte připojení znovu přímo v&nbsp;Claude nebo v&nbsp;ChatGPT.</p>
  </div>""")

    def page(self, user, done=False):
        """Připojení: kdo je připojený (admin vidí všechny) a jak asistenta připojit."""
        esc, ic, admin = html.escape, self.app.web.host.ic, user["role"] == "admin"
        links = self.oauth.links(None if admin else user["login"])
        names = {login: (self.app.users.info(login) or {}).get("name") or login for login in {c["login"] for c in links}}
        rows = "".join(
            '<li><div><b>%s</b> <span>%s</span><p>připojeno %s, %s</p></div>'
            '<form method="post" action="%s"><input type="hidden" name="id" value="%d">'
            '<button class="k-btn k-btn--secondary k-btn--sm" type="submit" aria-label="Odpojit %s, %s">Odpojit</button></form></li>'
            % (esc(c["client"]), esc(names[c["login"]]), _day(c["created"]),
               "naposledy použito " + _when(c["used"]) if c["used"] else "zatím nepoužito",
               DISCONNECT, c["id"], esc(c["client"]), esc(names[c["login"]])) for c in links)
        table = ('<ul class="h-links">%s</ul>' % rows if links else
                 '<div class="k-state k-state--row"><p class="k-state__desc">Není připojený žádný asistent.</p></div>')
        days = P.plural(O.REFRESH_S // 86400, "den", "dny", "dnech")
        body = """<div class="k-page-head"><div class="k-page-head__text"><h1 class="k-h1">Připojení</h1>
<p class="k-lead">Claude nebo ChatGPT najde na webu texty a připraví jejich úpravy. Publikuje vždy člověk v&nbsp;editoru.</p></div></div>
<div class="nb-notices" id="wNotices">%s</div>
<div class="k-stack">
<section class="k-card" aria-labelledby="h-links">
<div class="k-card__head k-card__head--bd"><h2 class="k-card__title" id="h-links">Připojené aplikace</h2></div>
%s<div class="k-card__foot"><span class="k-card__foot-label">Připojení skončí po %s bez použití a po změně hesla.</span></div>
</section>
<section class="k-card" aria-labelledby="h-how">
<div class="k-card__head k-card__head--bd"><h2 class="k-card__title" id="h-how">Jak asistenta připojit</h2></div>
<div class="k-card__body h-how">
<div class="k-field"><label class="k-field__label" for="hUrl">Adresa serveru</label>
<div class="h-copy"><input class="k-input k-mono" id="hUrl" readonly value="%s">
<button class="k-btn k-btn--secondary" type="button" data-copy="hUrl">%sKopírovat</button></div></div>
<dl class="k-dl"><dt>Claude</dt>
<dd>Otevřete <a class="k-link" href="https://claude.ai/settings/connectors" target="_blank" rel="noopener">Konektory</a>,
zvolte Přidat a Přidat vlastní konektor (Add custom connector) a vložte adresu.</dd>
<dt>ChatGPT</dt>
<dd>Otevřete Pluginy, klikněte na plus, zvolte Přidat vlastní server MCP (Add custom MCP server) a vložte adresu.</dd>
<dt>Povolení</dt><dd>Aplikace otevře tenhle editor. Přihlaste se a klikněte na Povolit.</dd></dl>
<p class="k-field__hint">Ve firemním tarifu přidává konektor správce účtu, ostatní se pak jen připojí. Úpravy od asistenta najdete ve Změnách,
za jménem mají „přes Claude“ nebo „přes ChatGPT“.</p></div></section>
</div>""" % ('<div class="k-notice k-notice--ok" role="status">%s<span>Odpojeno.</span></div>' % ic("circle-check") if done else "",
             table, days, esc(self.oauth.resource), ic("copy"))
        return self.app.page("Připojení · editor webu", body, None, {"ke-part": "pripojeni", "ke-mode": "connect"}, self.app.web)


def link(ic, cls):
    """Odkaz na stránku Připojení do rámu editoru."""
    return '<a class="%s" href="%s">%sPřipojení</a>' % (cls, PAGE, ic("plug"))

