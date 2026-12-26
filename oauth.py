# -*- coding: utf-8 -*-
"""Přihlášení AI asistenta do editoru: autorizační server OAuth 2.1 pro server MCP (mcp.py, cesta /mcp).

Editor je zároveň chráněný zdroj (<adresa editoru>/mcp) i autorizační server. Připojit se smí jen Claude a ChatGPT
(CLIENTS): zpětné adresy a adresy klientů jsou pevně v kódu, jiná aplikace se odmítne a nikam se nepřesměruje. Klient
je veřejný, buď ho /oauth/register vydá jako „claude“ nebo „chatgpt“ (DCR), nebo se představí adresou svého dokumentu
(CIMD); ten editor nestahuje, protože kam se smí vrátit, ví sám. Kód chrání PKCE S256.

Uživatel se přihlásí jako do editoru (login.py, i s brzdou) a na stránce souhlasu klikne na Povolit. Tím vznikne kód na
CODE_S a z něj připojení: přístupový token na ACCESS_S a obnovovací na REFRESH_S. Obnovovací se při použití točí, takže
připojení bez použití po REFRESH_S skončí. Použitý obnovovací token platí ještě GRACE_S (klient nemusel odpověď dostat),
pak znamená, že ho má někdo cizí, a celé připojení se zruší.

V databázi sezení (CMS_SESSIONS, bez ní paměť procesu) jsou jen otisky kódů a tokenů. Kód i připojení nesou otisk hashe
hesla: změna hesla nebo smazání uživatele připojení ukončí, stejně jako tlačítko Odpojit na stránce Připojení.
Co asistent smí, řídí assistant.py; role se čte při každém volání ze souboru uživatelů.
"""
import base64
import hashlib
import re
import secrets
import time
import urllib.parse
from collections import namedtuple

import login as L

PATH = "/mcp"
AUTHORIZE, TOKEN, REGISTER, REVOKE = "/oauth/authorize", "/oauth/token", "/oauth/register", "/oauth/revoke"
WELL_KNOWN = "/.well-known/"
RESOURCE_META = WELL_KNOWN + "oauth-protected-resource"
SERVER_META = WELL_KNOWN + "oauth-authorization-server"
SCOPE = "web:koncept"
GRANT = SCOPE + " offline_access"     # obnovovací token dostane každý, ChatGPT se podle toho jména ptá, jestli ho čekat
CODE_S = 10 * 60
ACCESS_S = 60 * 60
REFRESH_S = 90 * 24 * 3600
GRACE_S = 60
MARK_S = 60                 # čas posledního použití se zapisuje nejvýš takhle často

# name = jméno pro lidi, id = klient z registrace, url = adresa dokumentu klienta (CIMD), back = zpětná adresa
Client = namedtuple("Client", "name id url back origin")
CLIENTS = (
    Client("Claude", "claude", re.compile(r"https://claude\.(?:ai|com)/[\w./-]{1,300}", re.A),
           re.compile(r"https://claude\.(?:ai|com)/api/mcp/auth_callback"), ("https://claude.ai", "https://claude.com")),
    Client("ChatGPT", "chatgpt", re.compile(r"https://chatgpt\.com/oauth/(?:[\w-]{1,200}/)?client\.json", re.A),
           re.compile(r"https://chatgpt\.com/(?:connector_platform_oauth_redirect|connector/oauth/[\w-]{1,200})", re.A),
           ("https://chatgpt.com",)),
)
ORIGINS = tuple(o for c in CLIENTS for o in c.origin)
SCHEMA = """
CREATE TABLE IF NOT EXISTS mcp_codes (
  digest TEXT PRIMARY KEY, client TEXT NOT NULL, back TEXT NOT NULL, challenge TEXT NOT NULL,
  login TEXT NOT NULL, pw TEXT NOT NULL, valid_until INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS mcp_links (
  id INTEGER PRIMARY KEY AUTOINCREMENT, client TEXT NOT NULL, login TEXT NOT NULL, pw TEXT NOT NULL,
  created INTEGER NOT NULL, used INTEGER
);
CREATE TABLE IF NOT EXISTS mcp_tokens (
  digest TEXT PRIMARY KEY, link INTEGER NOT NULL, kind TEXT NOT NULL, valid_until INTEGER NOT NULL, used INTEGER
);
CREATE INDEX IF NOT EXISTS mcp_tokens_link ON mcp_tokens (link);
"""


class OAuthError(Exception):
    """Chyba tokenového endpointu a registrace podle RFC 6749 a 7591 (error, popis pro aplikaci v ASCII, HTTP stav)."""

    def __init__(self, error, text, status=400):
        super().__init__(text)
        self.error, self.text, self.status = error, text, status

    def json(self):
        return {"error": self.error, "error_description": self.text}


class UnknownClient(Exception):
    """Žádost o souhlas od neznámé aplikace nebo s cizí zpětnou adresou: nesmí se nikam přesměrovat."""


# ── klienti ──
def client_of(client_id, back=None):
    """Client podle client_id (a zpětné adresy, když je), nebo None."""
    for c in CLIENTS:
        if (client_id == c.id or c.url.fullmatch(client_id or "")) and (back is None or c.back.fullmatch(back)):
            return c
    return None


def client_name(client_id):
    c = client_of(client_id)
    return c.name if c else client_id


def pkce(verifier):
    return base64.urlsafe_b64encode(hashlib.sha256(verifier.encode("ascii", "replace")).digest()).rstrip(b"=").decode()


def register(data):
    """Dynamická registrace (RFC 7591): Claude a ChatGPT dostanou pevného klienta, nic se neukládá."""
    backs = data.get("redirect_uris") if isinstance(data, dict) else None
    ok = isinstance(backs, list) and backs and all(isinstance(b, str) for b in backs)
    c = next((c for c in CLIENTS if all(c.back.fullmatch(b) for b in backs)), None) if ok else None
    if c is None:
        raise OAuthError("invalid_redirect_uri", "Only Claude and ChatGPT can connect.")
    return {"client_id": c.id, "client_name": c.name, "redirect_uris": backs, "token_endpoint_auth_method": "none",
            "grant_types": ["authorization_code", "refresh_token"], "response_types": ["code"], "scope": GRANT}


class OAuth:
    """sessions = login.Sessions (databáze), users = login.Users, base = veřejná adresa editoru bez lomítka na konci."""

    def __init__(self, sessions, users, base, name="Editor webu", clock=time.time):
        self.db, self.users, self.base, self.name, self.clock = sessions, users, base.rstrip("/"), name, clock
        self.resource = self.base + PATH
        with self.db.con() as con:
            for statement in SCHEMA.split(";"):
                if statement.strip():
                    con.execute(statement)

    def now(self):
        return int(self.clock())

    def _pw(self, login):
        """Otisk dnešního hashe hesla, None = uživatel není."""
        h = self.users.password_hash(login)
        return L.digest(h) if h else None

    # ── metadata ──
    def metadata(self, path):
        """Dokument na adrese /.well-known/…: chráněný zdroj (RFC 9728), autorizační server (RFC 8414), jinak None."""
        if path in (RESOURCE_META, RESOURCE_META + PATH):
            return {"resource": self.resource, "authorization_servers": [self.base], "scopes_supported": [SCOPE],
                    "bearer_methods_supported": ["header"], "resource_name": self.name}
        if path == SERVER_META:
            return {"issuer": self.base, "authorization_endpoint": self.base + AUTHORIZE, "token_endpoint": self.base + TOKEN,
                    "registration_endpoint": self.base + REGISTER, "revocation_endpoint": self.base + REVOKE,
                    "response_types_supported": ["code"], "response_modes_supported": ["query"],
                    "grant_types_supported": ["authorization_code", "refresh_token"],
                    "code_challenge_methods_supported": ["S256"], "token_endpoint_auth_methods_supported": ["none"],
                    "revocation_endpoint_auth_methods_supported": ["none"], "scopes_supported": GRANT.split(),
                    "client_id_metadata_document_supported": True, "authorization_response_iss_parameter_supported": True}
        return None

    def challenge(self, sent):
        """Hlavička WWW-Authenticate odpovědi 401. sent = klient nějaký token poslal, jen neplatí."""
        return 'Bearer resource_metadata="%s%s", scope="%s"%s' % (self.base, RESOURCE_META + PATH, SCOPE,
                                                                  ', error="invalid_token"' if sent else "")

    # ── žádost o souhlas ──
    def request(self, q):
        """Žádost z /oauth/authorize (q = {parametr: hodnota}). Cizí aplikace = UnknownClient, chyba, kterou jde
        poslat zpět, je v error. Vrací {client, client_id, redirect_uri, state, code_challenge, error}."""
        def g(k):
            return (q.get(k) or "").strip()
        c = client_of(g("client_id"), g("redirect_uri"))
        if c is None:
            raise UnknownClient
        error = None
        if g("response_type") != "code":
            error = "unsupported_response_type"
        elif g("code_challenge_method") != "S256" or not re.fullmatch(r"[\w-]{43}", g("code_challenge"), re.A):
            error = "invalid_request"
        elif not self._is_resource(g("resource")):
            error = "invalid_target"
        return {"client": c, "client_id": g("client_id"), "redirect_uri": g("redirect_uri"), "state": g("state"),
                "code_challenge": g("code_challenge"), "error": error}

    def _is_resource(self, value):
        """Token platí jen pro tenhle editor; starší klient zdroj neposílá."""
        return value.rstrip("/") in ("", self.base, self.resource)

    def back(self, req, **params):
        """Adresa, na kterou se prohlížeč vrátí do aplikace: params (code, nebo error), state a iss (RFC 9207)."""
        if req["state"]:
            params["state"] = req["state"]
        return req["redirect_uri"] + "?" + urllib.parse.urlencode(dict(params, iss=self.base))

    def code(self, req, login):
        """Jednorázový kód po kliknutí na Povolit."""
        code = secrets.token_urlsafe(32)
        with self.db.con() as con:
            con.execute("DELETE FROM mcp_codes WHERE valid_until < ?", (self.now(),))
            con.execute("INSERT INTO mcp_codes (digest, client, back, challenge, login, pw, valid_until) VALUES (?, ?, ?, ?, ?, ?, ?)",
                        (L.digest(code), req["client_id"], req["redirect_uri"], req["code_challenge"], login,
                         self._pw(login) or "", self.now() + CODE_S))
        return code

    # ── tokeny ──
    def token(self, form):
        """Tokenový endpoint: form = {parametr: hodnota}, vrací JSON odpovědi, nebo OAuthError."""
        def g(k):
            return (form.get(k) or "").strip()
        if not self._is_resource(g("resource")):
            raise OAuthError("invalid_target", "This server issues tokens only for %s." % self.resource)
        if g("grant_type") == "authorization_code":
            return self._from_code(g("code"), g("redirect_uri"), g("code_verifier"), g("client_id"))
        if g("grant_type") == "refresh_token":
            return self._refresh(g("refresh_token"), g("client_id"))
        raise OAuthError("unsupported_grant_type", "Use authorization_code or refresh_token.")

    def _from_code(self, code, back, verifier, client_id):
        now, key = self.now(), L.digest(code)
        with self.db.con() as con:                    # kód platí jen jednou, i když výměna selže
            row = con.execute("SELECT client, back, challenge, login, pw, valid_until FROM mcp_codes WHERE digest = ?",
                              (key,)).fetchone()
            mine = con.execute("DELETE FROM mcp_codes WHERE digest = ?", (key,)).rowcount == 1
        if not row or not mine or row[5] < now or row[4] != self._pw(row[3]):
            raise OAuthError("invalid_grant", "The code is not valid or was already used.")
        client, want_back, challenge, login, pw, _ = row
        if client_id != client or (back and back != want_back):
            raise OAuthError("invalid_grant", "The code was issued to another client.")
        if not verifier or not secrets.compare_digest(pkce(verifier), challenge):
            raise OAuthError("invalid_grant", "The PKCE verifier does not match.")
        with self.db.con() as con:
            link = con.execute("INSERT INTO mcp_links (client, login, pw, created) VALUES (?, ?, ?, ?)",
                               (client, login, pw, now)).lastrowid
            return self._issue(con, link, now)

    def _refresh(self, token, client_id):
        now, key = self.now(), L.digest(token)
        with self.db.con() as con:
            con.execute("UPDATE mcp_tokens SET used = ? WHERE digest = ? AND kind = 'refresh' AND used IS NULL", (now, key))
            row = con.execute("SELECT t.link, t.valid_until, t.used, l.login, l.pw, l.client FROM mcp_tokens t "
                              "JOIN mcp_links l ON l.id = t.link WHERE t.digest = ? AND t.kind = 'refresh'", (key,)).fetchone()
            if row and row[1] >= now:
                link, _, used, login, pw, client = row
                if used >= now - GRACE_S and pw == self._pw(login) and client_id in ("", client):
                    return self._issue(con, link, now)
                self._drop(con, link)                 # výjimka až za with, jinak by se zrušení nezapsalo
        raise OAuthError("invalid_grant", "The connection has ended, connect again.")

    def _issue(self, con, link, now):
        access, refresh = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
        con.execute("DELETE FROM mcp_tokens WHERE valid_until < ?", (now,))
        con.execute("DELETE FROM mcp_links WHERE id != ? AND id NOT IN (SELECT link FROM mcp_tokens)", (link,))
        con.executemany("INSERT INTO mcp_tokens (digest, link, kind, valid_until) VALUES (?, ?, ?, ?)",
                        [(L.digest(access), link, "access", now + ACCESS_S), (L.digest(refresh), link, "refresh", now + REFRESH_S)])
        return {"access_token": access, "token_type": "Bearer", "expires_in": ACCESS_S, "refresh_token": refresh, "scope": GRANT}

    def check(self, authorization):
        """Kdo volá, podle hlavičky Authorization: {id, login, client}, nebo None."""
        kind, _, token = (authorization or "").strip().partition(" ")
        if kind.lower() != "bearer" or not 0 < len(token) <= 200:
            return None
        now = self.now()
        with self.db.con() as con:
            row = con.execute("SELECT l.id, l.login, l.client, l.pw, l.used FROM mcp_tokens t JOIN mcp_links l ON l.id = t.link "
                              "WHERE t.digest = ? AND t.kind = 'access' AND t.valid_until >= ?", (L.digest(token.strip()), now)).fetchone()
            if not row:
                return None
            link, login, client, pw, used = row
            if pw != self._pw(login):
                self._drop(con, link)
                return None
            if (used or 0) < now - MARK_S:
                con.execute("UPDATE mcp_links SET used = ? WHERE id = ?", (now, link))
        return {"id": link, "login": login, "client": client_name(client)}

    # ── odpojení ──
    def revoke_token(self, token):
        """/oauth/revoke (RFC 7009): token ukončí celé svoje připojení, neznámý token nevadí."""
        with self.db.con() as con:
            row = con.execute("SELECT link FROM mcp_tokens WHERE digest = ?", (L.digest(token or ""),)).fetchone()
            if row:
                self._drop(con, row[0])

    def revoke(self, link, login=None):
        """Odpojit: připojení link, s login jen když patří tomuhle uživateli. Vrací True, když skončilo."""
        with self.db.con() as con:
            row = con.execute("SELECT login FROM mcp_links WHERE id = ?", (link,)).fetchone()
            if not row or login not in (None, row[0]):
                return False
            self._drop(con, link)
        return True

    @staticmethod
    def _drop(con, link):
        con.execute("DELETE FROM mcp_tokens WHERE link = ?", (link,))
        con.execute("DELETE FROM mcp_links WHERE id = ?", (link,))

    def links(self, login=None):
        """Platná připojení (uživatele login, bez něj všech), nejnovější první: [{id, client, login, created, used}]."""
        with self.db.con() as con:
            rows = con.execute("SELECT id, client, login, created, used, pw FROM mcp_links WHERE id IN "
                               "(SELECT link FROM mcp_tokens WHERE valid_until >= ?) ORDER BY id DESC", (self.now(),)).fetchall()
        return [{"id": i, "client": client_name(c), "login": who, "created": created, "used": used}
                for i, c, who, created, used, pw in rows if login in (None, who) and pw == self._pw(who)]
