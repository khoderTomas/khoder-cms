# -*- coding: utf-8 -*-
"""Přihlášení AI asistenta (oauth.py): metadata, registrace, žádost o souhlas, kód s PKCE, točení tokenů a konec
připojení. Bez HTTP, nad databází sezení v paměti; adresy a stránky zkouší test_mcp.py.

  python -m unittest discover -s tests -t tests -p "test_oauth.py"
"""
import sys
import unittest
import urllib.parse
from pathlib import Path

CMS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CMS))
import login as L   # noqa: E402
import oauth as O   # noqa: E402

BASE = "https://editor.example.cz"
CLAUDE = {"client_id": "claude", "redirect_uri": "https://claude.ai/api/mcp/auth_callback"}
CHATGPT = {"client_id": "https://chatgpt.com/oauth/abc-123/client.json",
           "redirect_uri": "https://chatgpt.com/connector_platform_oauth_redirect"}
VERIFIER = "overovaci-retezec-dlouhy-aspon-ctyricet-tri-znaku"


class Users:
    """Soubor uživatelů: jen hash hesla, změna hesla je změna hashe."""

    def __init__(self):
        self.hashes = {"jana": "h1", "petr": "h2"}

    def password_hash(self, login):
        return self.hashes.get(login)


class OAuthTest(unittest.TestCase):
    def setUp(self):
        self.time, self.users, self.db = 1_800_000_000, Users(), L.Sessions(None)
        self.addCleanup(self.db.close)
        self.o = O.OAuth(self.db, self.users, BASE, "Editor webu www.example.com", clock=lambda: self.time)

    def ask(self, app=CLAUDE, **kw):
        return dict({"response_type": "code", "state": "s1", "code_challenge": O.pkce(VERIFIER), "code_challenge_method": "S256",
                     "resource": BASE + "/mcp"}, **dict(app, **kw))

    def swap(self, code, app=CLAUDE, **kw):
        return self.o.token(dict({"grant_type": "authorization_code", "code": code, "code_verifier": VERIFIER}, **dict(app, **kw)))

    def connect(self, login="jana", app=CLAUDE):
        return self.swap(self.o.code(self.o.request(self.ask(app)), login), app)

    def refresh(self, token, **kw):
        return self.o.token(dict({"grant_type": "refresh_token", "refresh_token": token, "client_id": "claude"}, **kw))

    def who(self, tokens):
        return self.o.check("Bearer " + tokens["access_token"])

    def refused(self, error, call, *a, **kw):
        with self.assertRaises(O.OAuthError) as e:
            call(*a, **kw)
        self.assertEqual(e.exception.error, error)
        self.assertTrue(e.exception.text.isascii(), e.exception.text)     # RFC 6749: popis chyby jen v ASCII

    # ── metadata a klienti ──
    def test_metadata_describe_the_resource_and_the_server(self):
        for path in ("/.well-known/oauth-protected-resource", "/.well-known/oauth-protected-resource/mcp"):
            m = self.o.metadata(path)
            self.assertEqual((m["resource"], m["authorization_servers"]), (BASE + "/mcp", [BASE]))
            self.assertEqual(m["scopes_supported"], ["web:koncept"])
        m = self.o.metadata("/.well-known/oauth-authorization-server")
        self.assertEqual(m["issuer"], BASE)
        self.assertEqual(m["code_challenge_methods_supported"], ["S256"])
        self.assertEqual(m["token_endpoint_auth_methods_supported"], ["none"])
        self.assertIn("offline_access", m["scopes_supported"])             # ChatGPT podle něj čeká obnovovací token
        self.assertTrue(m["client_id_metadata_document_supported"] and m["authorization_response_iss_parameter_supported"])
        self.assertIsNone(self.o.metadata("/.well-known/openid-configuration"))
        self.assertIn('resource_metadata="%s/.well-known/oauth-protected-resource/mcp"' % BASE, self.o.challenge(False))
        self.assertNotIn("error=", self.o.challenge(False))
        self.assertIn('error="invalid_token"', self.o.challenge(True))

    def test_only_claude_and_chatgpt_can_register(self):
        r = O.register({"redirect_uris": [CLAUDE["redirect_uri"]], "client_name": "Cokoli"})
        self.assertEqual((r["client_id"], r["client_name"], r["token_endpoint_auth_method"]), ("claude", "Claude", "none"))
        self.assertEqual(O.register({"redirect_uris": ["https://chatgpt.com/connector/oauth/Ab_1-2"]})["client_id"], "chatgpt")
        for backs in (["https://evil.example/cb"], [CLAUDE["redirect_uri"], "https://evil.example/cb"], [], None, "x", [1],
                      ["https://claude.ai.evil.example/api/mcp/auth_callback"], ["https://claude.ai/api/mcp/auth_callback?x=1"],
                      ["http://claude.ai/api/mcp/auth_callback"], ["https://claude.ai/api/mcp/auth_callback\n"]):
            self.refused("invalid_redirect_uri", O.register, {"redirect_uris": backs})
        self.refused("invalid_redirect_uri", O.register, ["x"])

    def test_foreign_client_or_address_is_never_redirected(self):
        for kw in ({"client_id": "nekdo"}, {"redirect_uri": "https://evil.example/cb"}, {"redirect_uri": ""}, {"client_id": ""},
                   {"redirect_uri": CHATGPT["redirect_uri"]}, {"client_id": CHATGPT["client_id"]},
                   {"client_id": "https://claude.ai.evil.example/client.json"}):
            with self.assertRaises(O.UnknownClient, msg=str(kw)):
                self.o.request(self.ask(**kw))
        self.assertEqual(self.o.request(self.ask(CHATGPT))["client"].name, "ChatGPT")
        self.assertEqual(self.o.request(self.ask(client_id="https://claude.ai/oauth/mcp-client.json"))["client"].name, "Claude")

    def test_wrong_request_goes_back_with_an_error(self):
        for kw, error in (({"response_type": "token"}, "unsupported_response_type"), ({"code_challenge_method": "plain"}, "invalid_request"),
                          ({"code_challenge": ""}, "invalid_request"), ({"code_challenge": "krátký"}, "invalid_request"),
                          ({"resource": "https://jiny.example/mcp"}, "invalid_target")):
            self.assertEqual(self.o.request(self.ask(**kw))["error"], error, kw)
        req = self.o.request(self.ask(state="a&b=c"))
        self.assertIsNone(req["error"])
        back = urllib.parse.urlsplit(self.o.back(req, code="k"))
        self.assertEqual(dict(urllib.parse.parse_qsl(back.query)), {"code": "k", "state": "a&b=c", "iss": BASE})
        self.assertNotIn("state=", self.o.back(self.o.request(self.ask(state="")), code="k"))

    # ── kód ──
    def test_code_gives_tokens_once(self):
        code = self.o.code(self.o.request(self.ask()), "jana")
        t = self.swap(code)
        self.assertEqual((t["token_type"], t["expires_in"], t["scope"]), ("Bearer", 3600, "web:koncept offline_access"))
        self.assertEqual({k: v for k, v in self.who(t).items() if k != "id"}, {"login": "jana", "client": "Claude"})
        self.refused("invalid_grant", self.swap, code)

    def test_code_belongs_to_one_app_one_verifier_and_ten_minutes(self):
        for kw in ({"code_verifier": "jiny-" + VERIFIER}, {"code_verifier": ""}, {"client_id": "chatgpt"},
                   {"redirect_uri": "https://claude.com/api/mcp/auth_callback"}):
            code = self.o.code(self.o.request(self.ask()), "jana")
            self.refused("invalid_grant", self.swap, code, **kw)
            self.refused("invalid_grant", self.swap, code)                # nepovedená výměna kód spotřebuje
        code = self.o.code(self.o.request(self.ask()), "jana")
        self.time += O.CODE_S + 1
        self.refused("invalid_grant", self.swap, code)
        self.refused("invalid_target", self.swap, "x", resource="https://jiny.example/mcp")
        self.refused("unsupported_grant_type", self.o.token, {"grant_type": "password"})

    def test_password_change_before_the_exchange_kills_the_code(self):
        code = self.o.code(self.o.request(self.ask()), "jana")
        self.users.hashes["jana"] = "nove"
        self.refused("invalid_grant", self.swap, code)

    # ── tokeny ──
    def test_access_token_expires_and_refresh_rotates(self):
        t = self.connect()
        self.time += O.ACCESS_S + 1
        self.assertIsNone(self.who(t))
        new = self.refresh(t["refresh_token"])
        self.assertEqual(self.who(new)["login"], "jana")
        self.assertNotEqual(new["refresh_token"], t["refresh_token"])
        self.assertEqual(len(self.o.links()), 1)                          # pořád totéž připojení

    def test_reused_refresh_token_ends_the_connection_after_the_grace(self):
        t = self.connect()
        a = self.refresh(t["refresh_token"])
        self.time += O.GRACE_S - 1
        b = self.refresh(t["refresh_token"])                              # odpověď se ztratila, klient to zkusil znovu
        self.assertTrue(self.who(a) and self.who(b))
        self.time += 2
        self.refused("invalid_grant", self.refresh, t["refresh_token"])   # teď už ho má někdo cizí
        self.assertIsNone(self.who(a) or self.who(b))
        self.refused("invalid_grant", self.refresh, b["refresh_token"])
        self.assertEqual(self.o.links(), [])

    def test_refresh_of_another_app_is_refused(self):
        self.refused("invalid_grant", self.refresh, self.connect()["refresh_token"], client_id="chatgpt")

    def test_access_token_is_not_a_refresh_token_and_back(self):
        t = self.connect()
        self.assertIsNone(self.o.check("Bearer " + t["refresh_token"]))
        self.refused("invalid_grant", self.refresh, t["access_token"])
        self.assertTrue(self.who(t))
        for header in (None, "", "Bearer", "Bearer ", "Basic " + t["access_token"], t["access_token"], "Bearer " + "x" * 300):
            self.assertIsNone(self.o.check(header), header)

    def test_unused_connection_ends_after_ninety_days(self):
        t = self.connect()
        self.time += O.REFRESH_S - 10
        t = self.refresh(t["refresh_token"])                              # použití ho prodlouží
        self.time += O.REFRESH_S - 10
        self.assertEqual(len(self.o.links()), 1)
        self.time += 20
        self.assertEqual(self.o.links(), [])
        self.refused("invalid_grant", self.refresh, t["refresh_token"])

    # ── konec připojení ──
    def test_password_change_and_deleted_user_end_the_connection(self):
        for change in (lambda: self.users.hashes.update(jana="nove"), lambda: self.users.hashes.pop("jana")):
            t, other = self.connect(), self.connect("petr")
            change()
            self.assertEqual([c["login"] for c in self.o.links()][:1], ["petr"])
            self.assertIsNone(self.who(t))
            self.refused("invalid_grant", self.refresh, t["refresh_token"])
            self.assertEqual(self.who(other)["login"], "petr")

    def test_links_and_revoke(self):
        a, b = self.connect(), self.connect("petr", CHATGPT)
        self.assertEqual([(c["client"], c["login"], c["used"]) for c in self.o.links()], [("ChatGPT", "petr", None), ("Claude", "jana", None)])
        self.who(a)
        mine = self.o.links("jana")
        self.assertEqual([(c["login"], c["used"]) for c in mine], [("jana", self.time)])
        self.assertFalse(self.o.revoke(mine[0]["id"], "petr"))            # cizí připojení
        self.assertTrue(self.who(a))
        self.assertTrue(self.o.revoke(mine[0]["id"], "jana"))
        self.assertIsNone(self.who(a))
        self.assertFalse(self.o.revoke(mine[0]["id"]))
        self.o.revoke_token("neznamy")
        self.o.revoke_token(b["refresh_token"])
        self.assertIsNone(self.who(b))

    def test_database_holds_only_digests(self):
        code = self.o.code(self.o.request(self.ask()), "jana")
        t = self.connect()
        with self.db.con() as con:
            dump = repr([con.execute("SELECT * FROM " + n).fetchall() for n in ("mcp_codes", "mcp_links", "mcp_tokens")])
        for secret in (code, t["access_token"], t["refresh_token"], VERIFIER, "'h1'"):
            self.assertNotIn(secret, dump)


if __name__ == "__main__":
    unittest.main()
