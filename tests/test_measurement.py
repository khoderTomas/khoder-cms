# -*- coding: utf-8 -*-
"""Měření (measurement.py, tagmanager.py a PHP část measurement/) nad kopií ukázkového webu: doklady o souhlasu, nákup
a vratka ze serveru do GA4, výpadky, poptávka z formuláře, kontejner pro GTM a panel v editoru. PHP běží doopravdy,
falešné je jen GA4, brána a pošta (shop_world.py).

  python -m unittest discover -s tests -t tests -p "test_measurement.py"
"""
import contextlib
import json
import re
import shutil
import sqlite3
import subprocess
import sys
import time
import unittest
import urllib.error
import urllib.parse
from pathlib import Path
from unittest import mock

CMS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CMS))
sys.path.insert(0, str(CMS / "tests"))
import adapter as AD                                                 # noqa: E402
import measurement as ME                                             # noqa: E402
import measuring as MG                                               # noqa: E402
import tagmanager as TM                                              # noqa: E402
import inquiries as I                                                # noqa: E402
from shop_world import EXAMPLE, TOKEN, World, editor_call, php       # noqa: E402

AD.load(EXAMPLE)
PIECE = "orechova-policka"
KEY = "tajny-klic-0123456789"
CLIENT, SESSION, VISITOR = "1184620377.1765993920", "1766496805", "ab12cd34ef56"
ALL = ["analytics", "marketing"]
AD_VISIT = {"s": "google", "m": "cpc", "c": "Nábytek na míru", "p": "/", "gclid": "Cj0KCQiA"}


def cookies(purposes="analytics-marketing", ga=True, first=None, last=AD_VISIT, internal=False, visitor=VISITOR, revision=1, at=None):
    """Cookies návštěvníka tak, jak je posílá prohlížeč."""
    now = int(at or time.time())
    out = {"mereni_souhlas": "1.%d.%d.%s.%s" % (revision, now, purposes, visitor if purposes != "0" else "")}
    if ga:
        out.update({"_ga": "GA1.1." + CLIENT, "_ga_EXAMPLE123": "GS2.1.s%s$o3$g1$t1766496900$j60$l0$h0" % SESSION})
    if last:
        out["mereni_zdroj"] = json.dumps({"f": dict(first or last, t=now - 86400), "l": dict(last, t=now)}, ensure_ascii=False)
    if internal:
        out["mereni_interni"] = "1"
    return "; ".join("%s=%s" % (k, urllib.parse.quote(v)) for k, v in out.items())


def gone(set_cookies):
    """Jména cookies, které odpověď maže."""
    return {c.split("=")[0] for c in set_cookies if re.match(r"[^=]+=(deleted)?; ", c)}


@unittest.skipIf(php() is None, "bez PHP 8.3+ s pdo_sqlite, curl, mbstring, dom a simplexml")
class ServerCase(unittest.TestCase):
    """Jeden svět na třídu, prázdná evidence na zkoušku. PHP nesmí nic napsat do logu."""
    options = {"live": True}                         # zkušební platba se do GA4 nehlásí

    @classmethod
    def setUpClass(cls):
        cls.w = World(**cls.options)
        cls.addClassCleanup(cls.w.close)

    def setUp(self):
        self.w.reset()

    def tearDown(self):
        self.w.tick()
        self.assertEqual(self.w.errors(), [])

    def key(self):
        r = self.w.measurement("key", {"secret": KEY})
        self.assertEqual((r.status, r.data), (200, {"key": True}), r)

    def overview(self, **params):
        r = self.w.measurement("overview", **params)
        self.assertEqual(r.status, 200, r)
        return r.data

    def conversion(self, code):
        return next(c for c in self.overview()["conversions"] if c["id"] == code)

    def consent(self, how, purposes, before=(), visitor=VISITOR, sent=None, **kw):
        """Rozhodnutí z lišty tak, jak ho posílá mereni.js. Vrací (odpověď, [Set-Cookie])."""
        return self.w.measure("consent", dict({"how": how, "purposes": list(purposes), "before": list(before), "revision": 1,
                                               "time": int(time.time()), "id": visitor}, **kw), sent)

    def proofs(self):
        return [(c["revision"], c["purposes"]) for c in self.w.mdb("SELECT revision, purposes FROM consents ORDER BY id")]

    @contextlib.contextmanager
    def published(self, old, new):
        """Web po publikaci jiného nastavení, na konci bloku zase jako dřív."""
        page = self.w.www / "index.html"
        before = page.read_text(encoding="utf-8")
        self.assertIn(old, before)
        page.write_text(before.replace(old, new), encoding="utf-8", newline="")
        try:
            yield
        finally:
            page.write_text(before, encoding="utf-8", newline="")

    def buy(self, code=PIECE, pay=True, **kw):
        """Objednávka návštěvníka (cookies podle kw), vrací (kód, guid, odpověď na objednávku)."""
        change = {k: kw.pop(k) for k in ("measurement", "shippingGuid", "shippingDetails", "to_pay") if k in kw}
        r = self.w.order(code, cookies=cookies(**kw), **change)
        self.assertEqual(r.status, 201, r)
        if pay:
            self.assertEqual(self.w.stripe.pay(self.w.stripe.last()), 200)
            self.w.tick()
        return r.data["order"]["code"], r.data["order"]["guid"], r


class ConsentTest(ServerCase):
    def test_consent_leaves_proof_with_exact_wording(self):
        r, set_cookies = self.consent("all", ALL)
        self.assertEqual((r.status, r.data), (200, None), r)
        self.assertEqual(len(set_cookies), 1)
        self.assertRegex(set_cookies[0], r"^mereni_souhlas=1\.1\.\d{10}\.analytics-marketing\.%s; expires=.*; Max-Age=315\d{5}; path=/; SameSite=Lax$" % VISITOR)
        proof, = self.w.mdb("SELECT c.*, t.text AS words FROM consents c JOIN texts t ON t.hash = c.text")
        self.assertEqual((proof["visitor"], proof["how"], proof["purposes"], proof["client"], proof["revision"]),
                         (VISITOR, "all", "analytics marketing", None, 1))
        self.assertTrue(proof["words"].startswith("<section") and proof["words"].endswith("</section>"), proof["words"])
        for part in ("Smíme měřit", 'data-mereni-purpose="marketing"', "https://business.safety.google/privacy/"):
            self.assertIn(part, proof["words"])

    def test_refusal_is_only_counted(self):
        r, set_cookies = self.consent("none", [], visitor="")
        self.assertEqual(r.status, 200, r)
        self.assertRegex(set_cookies[0], r"^mereni_souhlas=1\.1\.\d{10}\.0\.; expires=.*; Max-Age=157\d{5};")      # půl roku se neptá
        self.assertEqual(self.w.mdb("SELECT * FROM consents"), [])
        self.assertEqual([(d["what"], d["count"]) for d in self.w.mdb("SELECT * FROM days")], [("denied", 1)])

    def test_own_decisions_leave_proof_but_are_not_counted(self):
        """Přehled ukazuje návštěvníky. Interní provoz a prohlížeč, který řídí program, mají doklad i výmaz v GA4 jako oni."""
        visitor = [("analytics marketing", 1), ("denied", 1), ("revoked", 1)]
        for kw, counted in (({"sent": "mereni_interni=1"}, []), ({"automated": True}, []), ({"sent": "mereni_interni=0"}, visitor),
                            ({"automated": False}, visitor), ({}, visitor)):
            with self.subTest(kw):
                self.w.reset()
                self.assertIn(".analytics-marketing." + VISITOR, self.consent("all", ALL, **kw)[1][0])
                self.assertEqual(self.consent("none", [], before=ALL, client=CLIENT, **kw)[0].status, 200)
                self.assertRegex(self.consent("none", [], visitor="", **kw)[1][0], r"^mereni_souhlas=1\.1\.\d{10}\.0\.;")
                self.assertEqual(self.proofs(), [(1, "analytics marketing"), (1, "")])
                self.assertEqual([(d["what"], d["count"]) for d in self.w.mdb("SELECT * FROM days ORDER BY what")], counted)
                c, n = self.overview()["consent"], len(counted) // 3
                self.assertEqual((c["granted"], c["both"], c["denied"], c["revoked"], c["forget"]), (n, n, n, n, [CLIENT]))

    def test_withdrawal_deletes_cookies_of_tags_and_asks_to_forget_in_ga4(self):
        self.consent("all", ALL)
        r, set_cookies = self.consent("none", [], before=ALL, client=CLIENT,
                                      sent=cookies() + "; _gcl_au=1.1.5.6; prodej=neco; sid=prihlaseni; _fbp=fb.1.2.3; FPID=x")
        self.assertEqual(r.status, 200, r)
        self.assertEqual(gone(set_cookies), {"_ga", "_ga_EXAMPLE123", "_gcl_au", "_fbp", "FPID", "mereni_zdroj"})
        c = self.overview()["consent"]
        self.assertEqual((c["granted"], c["both"], c["revoked"], c["forget"]), (1, 1, 1, [CLIENT]))
        for clients, left in (([], [CLIENT]), (["1.1765993920"], [CLIENT]), ([CLIENT], [])):      # jen ti, které správce v panelu viděl
            self.assertEqual(self.w.measurement("forgotten", {"clients": clients}).status, 200)
            self.assertEqual(self.overview()["consent"]["forget"], left)

    def test_only_ads_withdrawn_keeps_analytics(self):
        self.consent("all", ALL)
        r, set_cookies = self.consent("selected", ["analytics"], before=ALL, client=CLIENT, sent=cookies() + "; _gcl_au=1.1.5.6")
        self.assertEqual((r.status, gone(set_cookies)), (200, {"_gcl_au"}), r)
        self.assertEqual(self.overview()["consent"]["forget"], [])
        self.assertIn("mereni_souhlas=1.1.", set_cookies[0])
        self.assertIn(".analytics." + VISITOR, set_cookies[0])
        self.assertEqual(self.proofs(), [(1, "analytics marketing"), (1, "analytics")])

    def test_page_from_before_new_wording_asks_again(self):
        r, set_cookies = self.consent("all", ALL, revision=9)
        self.assertEqual((r.status, r.error, set_cookies), (409, "outdated-consent", []))
        self.assertEqual(self.w.mdb("SELECT * FROM consents") if self.w.mdb_path.is_file() else [], [])

    def test_refusal_of_new_wording_withdraws_old_consent(self):
        self.consent("all", ALL)
        with self.published('"revision":1', '"revision":2'):
            r, set_cookies = self.consent("none", [], before=ALL, revision=2, client=CLIENT, sent=cookies())
            self.assertEqual((r.status, gone(set_cookies)), (200, {"_ga", "_ga_EXAMPLE123", "mereni_zdroj"}), r)
            c = self.overview()["consent"]
            self.assertEqual((c["granted"], c["denied"], c["revoked"], c["forget"]), (1, 1, 0, [CLIENT]))    # dvě otázky, dvě odpovědi
            self.assertEqual(self.proofs(), [(1, "analytics marketing"), (2, "")])

    def test_cookies_from_times_before_the_bar_go_away_with_refusal(self):
        _, set_cookies = self.consent("none", [], visitor="", sent=cookies(purposes="0"))
        self.assertEqual(gone(set_cookies), {"_ga", "_ga_EXAMPLE123", "mereni_zdroj"})

    def test_old_page_can_withdraw_but_not_allow(self):
        """Karta otevřená od doby před změnou znění: odvolání platí, co zůstalo povolené, patří k staršímu znění."""
        self.consent("all", ALL)
        with self.published('"revision":1', '"revision":2'):
            r, set_cookies = self.consent("selected", ["analytics"], before=ALL, sent=cookies() + "; _gcl_au=1.1.5.6")
            self.assertEqual((r.status, {c.split("=")[0] for c in set_cookies}), (200, {"_gcl_au"}), r)      # cookie souhlasu se nepotvrdí
            self.assertEqual(self.proofs(), [(1, "analytics marketing"), (1, "analytics")])
            self.assertEqual(len(self.w.mdb("SELECT DISTINCT text FROM consents")), 1)
            self.assertEqual(self.consent("all", ALL, before=["analytics"])[0].status, 409)

    def test_late_withdrawal_does_not_touch_newer_choice(self):
        """Odvolání, které kvůli výpadku dorazilo až po novém souhlasu téhož člověka."""
        self.consent("all", ALL)
        r, set_cookies = self.consent("none", [], before=ALL, time=int(time.time()) - 3600, client=CLIENT, sent=cookies(visitor="zz99zz99zz99"))
        self.assertEqual((r.status, set_cookies), (200, []))
        self.assertEqual((self.proofs()[-1], self.overview()["consent"]["forget"]), ((1, ""), [CLIENT]))

    def test_flood_of_consents_does_not_stop_withdrawal(self):
        self.consent("all", ALL)
        self.w.mdb("INSERT INTO consents (visitor, time, how, purposes, revision, text, saved) WITH RECURSIVE n (i) AS (SELECT 1 UNION ALL"
                   " SELECT i + 1 FROM n WHERE i < 3000) SELECT 'x' || i, 1, 'kept', 'analytics', 1, (SELECT hash FROM texts), ? FROM n", int(time.time()))
        for _ in range(2):
            r, _ = self.consent("all", ALL, visitor="zz99zz99zz99")
            self.assertEqual((r.status, r.error), (429, "too-many-requests"))
        self.assertEqual(len(self.w.errors()), 1)                               # jeden řádek za hodinu, ne za každý požadavek
        self.assertIn("přes 3000 souhlasů", self.w.errors()[0])
        self.assertEqual(self.consent("none", [], before=ALL)[0].status, 200)
        self.assertEqual(self.w.mdb("SELECT purposes FROM consents WHERE visitor = ? ORDER BY id DESC LIMIT 1", VISITOR), [{"purposes": ""}])
        self.w.seen = (self.w.dir / "php.log").stat().st_size

    def test_consent_without_evidence_is_reported(self):
        self.w.settings_path("measurement").unlink()
        r, set_cookies = self.consent("all", ALL)
        self.assertEqual((r.status, len(set_cookies)), (200, 1))                # návštěvníka se to netýká
        self.assertEqual(len(self.w.errors()), 1)
        self.assertIn("nemá kam zapsat", self.w.errors()[0])
        self.w.seen = (self.w.dir / "php.log").stat().st_size

    def test_visit_prolongs_cookies_and_completes_missing_proof(self):
        month = int(time.time()) - 30 * 86400
        r, set_cookies = self.w.measure("keep", {}, cookies(at=month))
        self.assertEqual(r.status, 200, r)
        ages = {c.split("=")[0]: int(re.search(r"Max-Age=(\d+)", c).group(1)) for c in set_cookies}
        self.assertAlmostEqual(ages["mereni_souhlas"], 12 * 30.4 * 86400 - 30 * 86400, delta=90)       # od rozhodnutí, ne od návštěvy
        self.assertEqual(ages["mereni_zdroj"], 90 * 86400)
        proof, = self.w.mdb("SELECT * FROM consents")
        self.assertEqual((proof["how"], proof["time"], proof["purposes"]), ("kept", month, "analytics marketing"))
        self.w.measure("keep", {}, cookies(at=month))
        self.assertEqual(len(self.w.mdb("SELECT * FROM consents")), 1)
        self.w.measure("keep", {}, cookies(at=9999999999, visitor="zz99zz99zz99"))              # čas z cookie si jde vymyslet
        self.assertLessEqual(self.w.mdb("SELECT MAX(time) AS t FROM consents")[0]["t"], time.time())
        for nobody in (cookies("0"), cookies(revision=7), ""):
            r, set_cookies = self.w.measure("keep", {}, nobody)
            self.assertEqual((r.status, set_cookies), (200, []))

    def test_visit_prolongs_cookies_of_ga4_on_the_whole_domain(self):
        now, host = int(time.time()), {"Host": "www.example.com"}
        session = "GS2.1.s%d$o3$g1$t%d$j60$l0$h0"
        sent = lambda last: "mereni_souhlas=1.1.%d.analytics.%s; _ga=GA1.1.1184620377.%d; _ga_EXAMPLE123=%s" % (       # noqa: E731
            now, VISITOR, now - 100 * 86400, session % (now - 900, last))

        def kept(data, last):
            return {c.split("=")[0]: c for c in self.w.measure("keep", data, sent(last), host)[1]}
        got = kept({}, now - 60)
        self.assertEqual(set(got), {"mereni_souhlas", "_ga"})                   # cookie relace píše během návštěvy jen značka GA4
        self.assertRegex(got["_ga"], r"^_ga=GA1\.1\.1184620377\.\d{10}; expires=.*; Max-Age=2548[78]\d{3}; path=/; domain=example\.com;")        # 395 dní od první návštěvy
        got = kept({"leaving": True}, now - 60)
        self.assertIn("_ga_EXAMPLE123=%s; expires=" % (session % (now - 900, now - 60)), got["_ga_EXAMPLE123"])
        self.assertIn("Max-Age=34128000; path=/; domain=example.com;", got["_ga_EXAMPLE123"])
        self.assertNotIn("_ga_EXAMPLE123", kept({"leaving": True}, now - 1900))  # návštěva už skončila

    def test_foreign_page_and_form_are_refused(self):
        r, _ = self.w.measure("consent", {}, headers={"Sec-Fetch-Site": "cross-site"})
        self.assertEqual((r.status, r.error), (403, "cross-site-request"))
        r, _ = self.w.measure("consent", {}, headers={"Content-Type": "text/plain"})
        self.assertEqual((r.status, r.error), (405, "invalid-request"))
        r, _ = self.w.measure("neco", {})
        self.assertEqual((r.status, r.error), (404, "invalid-url"))


class PurchaseTest(ServerCase):
    """Cena poličky 2 390 Kč (neplátce DPH), doprava na výdejní místo 89 Kč."""

    def test_paid_order_goes_from_server_with_the_same_numbers_as_browser(self):
        self.key()
        first = {"s": "seznam", "m": "organic", "p": "/hotove-kusy"}
        code, guid, r = self.buy(first=first, measurement={"item_list_id": "k-mani", "item_list_name": "Hotové kusy, k mání", "index": 2, "zbytek": 1})
        item = {"item_id": PIECE, "item_name": "Ořechová polička", "item_category": "Hotové kusy", "item_category2": "ořech, masiv",
                "item_availability": "in_stock", "price": 2390, "quantity": 1, "item_list_id": "k-mani", "item_list_name": "Hotové kusy, k mání", "index": 2}
        got = r.data["measurement"]
        self.assertEqual((got["currency"], got["value"], got["payment_type"]), ("CZK", 2390, "Platba online"))
        self.assertEqual(dict(got["items"][0], item_category2=item["item_category2"]), item)
        hit, = self.w.ga4.hits
        event, = hit["events"]
        self.assertEqual(hit["_query"], {"measurement_id": "G-EXAMPLE123", "api_secret": KEY})
        self.assertEqual((hit["client_id"], hit["consent"]), (CLIENT, {"ad_user_data": "GRANTED", "ad_personalization": "GRANTED"}))
        self.assertNotIn("timestamp_micros", hit)
        self.assertEqual(event["name"], "purchase")
        p = event["params"]
        self.assertEqual((p["transaction_id"], p["value"], p["shipping"], p["tax"], p["currency"], p["session_id"], p["event_id"]),
                         (code, 2390, 89, 0, "CZK", SESSION, "purchase." + code))
        self.assertNotIn("debug_mode", p)
        done = self.w.api("order", guid=guid).data
        self.assertEqual(done["state"], "paid")
        self.assertEqual((done["measurement"]["server_side"], done["measurement"]["event_id"]), ({"ga4": True}, p["event_id"]))
        self.assertEqual({k: v for k, v in p.items() if k in done["measurement"]["ecommerce"]}, done["measurement"]["ecommerce"])
        c = self.conversion(code)
        self.assertEqual((c["ga4"]["state"], c["ga4"]["via"], c["ads"]["state"], c["value"], c["trial"]), ("sent", "server", "lost", 2390, None))
        self.assertEqual((c["source"]["s"], c["source"]["c"], c["first"]["s"]), ("google", "Nábytek na míru", "seznam"))
        self.assertEqual(c["payload"]["events"][0]["params"]["transaction_id"], code)
        mail = self.w.smtp.to("dilna@example.com")[0].get_body(("plain",)).get_content()
        self.assertIn("google / cpc, kampaň Nábytek na míru, poprvé seznam / organic", mail.replace(chr(0xA0), " "))

    def test_repeated_notification_and_page_do_not_double_it(self):
        self.key()
        code, guid, _ = self.buy()
        s = self.w.stripe.last()
        self.w.stripe.event("checkout.session.completed", s)
        self.w.later(3600)
        self.w.api("order", guid=guid)
        self.w.tick()
        self.assertEqual(len(self.w.ga4.events("purchase")), 1)

    def test_browser_confirms_its_own_conversion_only(self):
        self.key()
        code, _, _ = self.buy()
        self.w.measure("seen", {"kind": "order", "code": code, "tags": True}, cookies(visitor="zz99zz99zz99"))
        self.assertEqual(self.conversion(code)["ads"]["state"], "lost")
        self.w.measure("seen", {"kind": "order", "code": code, "tags": False}, cookies())
        self.assertEqual(self.conversion(code)["ads"]["state"], "blocked")
        self.w.measure("seen", {"kind": "order", "code": code, "tags": True}, cookies())
        self.assertEqual(self.conversion(code)["ads"]["state"], "sent")

    def test_outage_is_caught_up_with_original_time(self):
        self.key()
        self.w.ga4.down = True
        code, _, _ = self.buy()
        c = self.conversion(code)
        self.assertEqual((c["ga4"]["state"], c["ga4"]["note"]), ("waiting", "Google má výpadek, odpověď 503."))
        self.w.ga4.down = False
        self.w.later(3600)
        hit, = self.w.ga4.hits
        self.assertAlmostEqual(hit["timestamp_micros"] / 1e6, time.time() - 3600, delta=60)
        self.assertEqual(self.conversion(code)["ga4"]["state"], "sent")

    def test_copy_of_the_site_with_its_database_sends_nothing(self):
        """Zkušební web nebo záloha obnovená vedle: kopie evidence nese frontu i klíč, ale odesílat smí jen originál."""
        self.key()
        self.w.ga4.down = True
        code, _, _ = self.buy()
        self.w.later(600)
        self.w.ga4.down = False
        copy = self.w.mdb_path.with_name("kopie.sqlite")
        with sqlite3.connect(self.w.mdb_path) as a, sqlite3.connect(copy) as b:
            a.backup(b)
        a.close(), b.close()
        self.w.db("UPDATE jobs SET next = 0", path=copy)                           # v kopii je nákup na řadě hned
        self.w.write_measurement(database=copy.as_posix())
        self.w.tick()
        self.assertEqual((self.w.ga4.hits, self.overview()["key"]), ([], False))
        self.w.write_measurement()
        self.w.later(2 * 3600)
        self.assertEqual([e["params"]["transaction_id"] for e in self.w.ga4.events("purchase")], [code])

    def test_long_outage_ends_with_reason(self):
        self.key()
        self.w.ga4.down = True
        code, _, _ = self.buy()
        self.w.later(73 * 3600)
        c = self.conversion(code)
        self.assertEqual(c["ga4"]["state"], "error")
        self.assertIn("72 hodin", c["ga4"]["note"])
        self.w.ga4.down = False
        self.w.later(86400)
        self.assertEqual(self.w.ga4.hits, [])

    def test_after_six_attempts_panel_says_why(self):
        self.key()
        self.w.ga4.down = True
        code, _, _ = self.buy()
        for wait in (60, 300, 1800, 7200):
            self.w.later(wait)
            self.assertEqual(self.conversion(code)["ga4"]["state"], "waiting")
        self.w.later(43200)
        self.assertEqual(self.conversion(code)["ga4"], {"state": "error", "note": "Google má výpadek, odpověď 503."})

    def test_key_removed_with_change_of_measurement_id(self):
        """Klíč patří k datovému proudu. Nákup, který na nový klíč čeká, na to v panelu upozorní."""
        self.key()
        self.w.ga4.down = True
        code, _, _ = self.buy()
        self.w.ga4.down = False
        with self.published("G-EXAMPLE123", "G-JINE123456"):
            self.w.later(600)
            self.assertEqual((self.w.ga4.hits, self.overview()["key"]), ([], False))
            self.assertEqual(self.conversion(code)["ga4"], {"state": "waiting", "note": "Chybí klíč pro odeslání ze serveru."})

    def test_owner_sees_source_in_order(self):
        first = {"s": "seznam", "m": "organic", "p": "/hotove-kusy"}
        code, _, _ = self.buy(first=first)
        rows = self.w.admin("order", code=code).data["visit"]
        self.assertEqual(rows[:2], [["Zdroj návštěvy", "google / cpc, kampaň Nábytek na míru", None], ["Vstupní stránka", "/", self.w.url + "/"]])
        self.assertRegex(rows[2][1], r"^seznam / organic, \d+\.\s\d+\.\s\d{4}$")
        self.w.reset()
        code, _, _ = self.buy(purposes="0")
        self.assertEqual(self.w.admin("order", code=code).data["visit"], [["Zdroj návštěvy", "neznámý, zákazník měření nepovolil", None]])

    def test_source_of_late_consent_is_not_called_direct(self):
        code, _, _ = self.buy(last=None)                                        # povolil až uprostřed návštěvy, zdroj nikdo nezná
        self.assertEqual(self.w.admin("order", code=code).data["visit"],
                         [["Zdroj návštěvy", "neznámý, zákazník měření povolil až během návštěvy", None]])
        c = self.conversion(code)
        self.assertEqual((c["source"], c["unknown"]), (None, "late"))

    def test_without_evidence_browser_reports_purchase(self):
        self.w.settings_path("measurement").unlink()
        code, guid, r = self.buy(measurement={"item_list_id": "k-mani"})
        self.assertEqual((r.data["measurement"]["value"], r.data["measurement"]["items"][0]["item_list_id"]), (2390, "k-mani"))
        m = self.w.api("order", guid=guid).data["measurement"]
        self.assertEqual((m["event_id"], m["server_side"]), ("purchase." + code, {"ga4": False}))
        e = m["ecommerce"]
        self.assertEqual((e["transaction_id"], e["currency"], e["value"], e["shipping"], e["tax"], e["items"][0]["item_id"]),
                         (code, "CZK", 2390, 89, 0, PIECE))
        self.assertEqual(self.w.ga4.hits, [])

    def test_order_from_outage_of_evidence_is_reported_by_browser(self):
        self.w.settings_path("measurement").unlink()
        code, guid, _ = self.buy()
        self.w.write_measurement()                                              # evidence už zase běží, tuhle objednávku ale nemá
        self.key()
        m = self.w.api("order", guid=guid).data["measurement"]
        self.assertEqual((m["server_side"], m["ecommerce"]["transaction_id"]), ({"ga4": False}, code))

    def test_broken_evidence_does_not_stop_order(self):
        for broken, says in ((None, "mimo složku webu"), ("<?php return [", "ParseError")):
            if broken is None:
                self.w.write_measurement(database=(self.w.www / "uvnitr-webu.sqlite").as_posix())
            else:
                self.w.settings_path("measurement").write_text(broken, encoding="utf-8")
            code, guid, _ = self.buy()
            self.assertEqual(self.w.admin("order", code=code).data["visit"], [])
            self.assertEqual(self.w.api("order", guid=guid).data["state"], "paid")
            self.assertTrue(self.w.errors())
            for line in self.w.errors():
                self.assertRegex(line, "Prodej [0-9a-f]{16}, měření: .*" + says)
            self.w.reset()

    def test_consent_withdrawn_before_payment(self):
        self.key()
        code, _, _ = self.buy(pay=False)
        self.consent("none", [], before=ALL, client=CLIENT, sent=cookies())
        self.w.stripe.pay(self.w.stripe.last())
        self.w.tick()
        self.assertEqual(self.w.ga4.hits, [])
        c = self.conversion(code)
        self.assertEqual((c["ga4"]["state"], c["ga4"]["note"]), ("consent", "Zákazník souhlas mezitím odvolal."))

    def test_only_ads_refused(self):
        self.key()
        self.buy(purposes="analytics")
        hit, = self.w.ga4.hits
        self.assertEqual(hit["consent"], {"ad_user_data": "DENIED", "ad_personalization": "DENIED"})

    def test_without_consent_nothing_is_kept_about_visitor(self):
        self.key()
        for purposes in ("0", "marketing"):
            code, guid, _ = self.buy(purposes=purposes)
            c = self.conversion(code)
            self.assertEqual((c["ga4"], c["source"], c["first"]), ({"state": "consent"}, None, None))
            row, = self.w.mdb("SELECT client, session, first, last FROM conversions WHERE code = ?", code)
            self.assertEqual(set(row.values()), {None})
            self.assertFalse(self.w.api("order", guid=guid).data["measurement"]["server_side"]["ga4"])
            self.w.reset()
            self.key()
        self.assertEqual(self.w.ga4.hits, [])

    def test_without_key_browser_reports_purchase(self):
        code, guid, _ = self.buy()
        self.assertFalse(self.w.api("order", guid=guid).data["measurement"]["server_side"]["ga4"])
        self.assertEqual(self.conversion(code)["ga4"]["state"], "lost")
        self.w.measure("seen", {"kind": "order", "code": code, "tags": True}, cookies())
        c = self.conversion(code)
        self.assertEqual((c["ga4"]["state"], c["ga4"]["via"]), ("sent", "browser"))
        self.key()                                   # klíč vložený až potom už odeslaný nákup nezopakuje
        self.w.later(3600)
        self.assertEqual(self.w.ga4.hits, [])
        self.assertFalse(self.w.api("order", guid=guid).data["measurement"]["server_side"]["ga4"])

    def test_browser_without_ga_cookie_reports_purchase(self):
        self.key()                                   # blokátor reklam: souhlas je, _ga ne
        code, guid, _ = self.buy(ga=False)
        self.assertEqual(self.w.ga4.hits, [])
        self.assertFalse(self.w.api("order", guid=guid).data["measurement"]["server_side"]["ga4"])
        self.w.measure("seen", {"kind": "order", "code": code, "tags": False}, cookies(ga=False))
        self.assertEqual(self.conversion(code)["ga4"]["state"], "blocked")

    def test_internal_visitor_is_marked_and_not_counted(self):
        self.key()
        code, _, _ = self.buy(internal=True)
        self.assertEqual(self.w.ga4.events("purchase")[0]["params"]["traffic_type"], "internal")
        o = self.overview()
        self.assertEqual((o["totals"], o["sources"], o["conversions"][0]["trial"]), ({}, [], "internal"))

    def test_unpaid_order_is_not_a_conversion(self):
        self.key()
        self.buy(pay=False)
        self.assertEqual((self.w.ga4.hits, self.overview()["conversions"]), ([], []))


class RefundTest(ServerCase):
    def refund(self, amount):
        self.assertEqual(self.w.stripe.refund(self.w.stripe.last(), amount), 200)
        self.w.tick()

    def test_whole_order(self):
        self.key()
        code, _, _ = self.buy()
        self.refund(247900)
        e, = self.w.ga4.events("refund")
        self.assertEqual((e["params"]["transaction_id"], e["params"]["value"], e["params"]["items"][0]["item_id"]), (code, 2390, PIECE))
        self.assertNotIn("session_id", e["params"])
        self.assertEqual(self.conversion(code)["refund"], 2390)

    def test_two_parts_and_shipping(self):
        self.key()
        code, _, _ = self.buy()
        for amount in (100000, 239000, 247900):       # tisícovka, zbytek ceny, doprava
            self.refund(amount)
        got = [(e["params"]["event_id"], e["params"]["value"], "items" in e["params"]) for e in self.w.ga4.events("refund")]
        self.assertEqual(got, [("refund.%s.100000" % code, 1000, False), ("refund.%s.239000" % code, 1390, False)])
        self.assertEqual(self.conversion(code)["refund"], 2390)

    def test_uncertain_refund_is_not_repeated(self):
        self.key()
        code, _, _ = self.buy()
        self.w.ga4.down = "hang"
        self.refund(247900)
        self.w.ga4.down = False
        self.w.later(7200)
        self.assertEqual(self.w.ga4.events("refund"), [])
        job, = self.w.mdb("SELECT status, error FROM jobs WHERE kind = 'refund'")
        self.assertEqual(job["status"], "failed")
        self.assertIn("možná má", job["error"])

    def test_process_killed_while_sending(self):
        """Nákup GA4 pozná podle čísla objednávky a nezdvojí ho, vratku by odečetla dvakrát."""
        self.key()
        self.w.ga4.down = True
        self.buy()
        self.refund(247900)
        self.w.ga4.down = False
        self.w.mdb("UPDATE jobs SET status = 'running', next = 0")
        self.w.tick()
        self.assertEqual([e["name"] for e in self.w.ga4.events()], ["purchase"])
        self.assertEqual([(j["kind"], j["status"]) for j in self.w.mdb("SELECT * FROM jobs ORDER BY id")], [("purchase", "done"), ("refund", "failed")])

    def test_refund_waits_for_purchase(self):
        self.key()
        self.w.ga4.down = True
        self.buy()
        self.refund(247900)
        self.w.ga4.down = False
        self.w.later(60)
        self.assertEqual([e["name"] for e in self.w.ga4.events()], ["purchase", "refund"])

    def test_refund_of_purchase_ga4_does_not_know(self):
        self.key()
        self.buy(purposes="marketing")
        self.refund(247900)
        self.assertEqual(self.w.ga4.hits, [])
        self.w.reset()
        self.key()
        self.w.ga4.down = True
        self.buy()
        self.refund(247900)
        self.w.ga4.down = False
        self.w.mdb("UPDATE jobs SET status = 'failed' WHERE kind = 'purchase'")                 # nákup to mezitím vzdal
        self.w.later(60)
        self.assertEqual((self.w.ga4.hits, self.w.mdb("SELECT status, sent FROM jobs WHERE kind = 'refund'")), ([], [{"status": "done", "sent": None}]))


class WithdrawalTest(ServerCase):
    """Co o návštěvníkovi zůstane po odvolání souhlasu a po lhůtách."""

    def withdraw(self, purposes=()):
        r, _ = self.consent("none", purposes, before=ALL, client=CLIENT, sent=cookies())
        self.assertEqual(r.status, 200, r)

    def person(self, code):
        row, = self.w.mdb("SELECT visitor, client, session, first, last FROM conversions WHERE code = ?", code)
        return row

    def refund(self):
        self.assertEqual(self.w.stripe.refund(self.w.stripe.last(), 247900), 200)
        self.w.tick()

    def test_sent_purchase_stays_and_nothing_more_is_told(self):
        self.key()
        code, _, _ = self.buy()
        self.withdraw()
        self.assertEqual(set(self.person(code).values()), {None})
        self.refund()
        self.assertEqual([len(self.w.ga4.events(e)) for e in ("purchase", "refund")], [1, 0])
        c = self.conversion(code)
        self.assertEqual((c["ga4"]["state"], c["source"], c["payload"]), ("sent", None, None))

    def test_consent_renewed_for_new_wording_can_be_withdrawn(self):
        """Číslo souhlasu zůstává, jinak by pozdější odvolání minulo starší objednávku."""
        self.key()
        self.consent("all", ALL)
        code, _, _ = self.buy()
        with self.published('"revision":1', '"revision":2'):
            for how, purposes in (("all", ALL), ("none", [])):
                self.assertEqual(self.consent(how, purposes, before=ALL, revision=2, client=CLIENT)[0].status, 200)
            self.refund()
            c = self.overview()["consent"]
        self.assertEqual(self.proofs(), [(1, "analytics marketing"), (2, "analytics marketing"), (2, "")])
        self.assertEqual((c["granted"], c["denied"], c["revoked"]), (2, 0, 1))
        self.assertEqual(set(self.person(code).values()), {None})
        self.assertEqual([len(self.w.ga4.events(e)) for e in ("purchase", "refund")], [1, 0])

    def test_withdrawal_from_old_page_reaches_order(self):
        self.key()
        self.consent("all", ALL)
        code, _, _ = self.buy(pay=False)
        with self.published('"revision":1', '"revision":2'):
            self.withdraw()
        self.assertEqual(set(self.person(code).values()), {None})
        self.w.stripe.pay(self.w.stripe.last())
        self.w.tick()
        self.assertEqual(self.w.ga4.hits, [])

    def test_waiting_purchase_is_cancelled(self):
        self.key()
        self.w.ga4.down = True
        code, _, _ = self.buy()
        self.withdraw()
        self.w.ga4.down = False
        self.w.later(7200)
        self.assertEqual(self.w.ga4.hits, [])
        self.assertEqual(self.conversion(code)["ga4"], {"state": "consent", "note": "Zákazník souhlas mezitím odvolal."})

    def test_only_ads_withdrawn_drops_numbers_of_clicks(self):
        self.key()
        code, _, _ = self.buy(pay=False)
        self.assertIn("gclid", self.person(code)["last"])
        self.withdraw(["analytics"])
        self.w.stripe.pay(self.w.stripe.last())
        self.w.tick()
        hit, = self.w.ga4.hits
        self.assertEqual(hit["consent"]["ad_user_data"], "DENIED")
        c = self.conversion(code)
        self.assertEqual((c["source"]["s"], "gclid" in c["source"], "gclid" in c["first"]), ("google", False, False))

    def test_numbers_of_clicks_need_consent_with_ads(self):
        code, _, _ = self.buy(purposes="analytics")
        self.assertNotIn("gclid", json.dumps(self.person(code)))

    def test_visitor_is_forgotten_in_time(self):
        self.key()
        code, _, _ = self.buy()
        self.w.later(73 * 3600)
        p = self.person(code)
        self.assertEqual((p["session"], p["client"], p["visitor"]), (None, CLIENT, VISITOR))
        self.w.later(88 * 86400)
        p = self.person(code)
        self.assertEqual((p["client"], p["visitor"], "gclid" in p["last"], "google" in p["last"]), (None, None, False, True))
        self.refund()                                # po 90 dnech už GA4 zákazníka nepozná, vratka zůstane jen v evidenci prodeje
        self.assertEqual(self.w.ga4.events("refund"), [])

    def test_old_consent_does_not_apply(self):
        self.key()
        self.consent("all", ALL)
        self.buy(pay=False)
        self.w.mdb("UPDATE consents SET time = time - 380 * 86400")
        self.w.stripe.pay(self.w.stripe.last())
        self.w.tick()
        self.assertEqual(self.w.ga4.hits, [])

    def test_repeated_decision_counts_once(self):
        now = int(time.time())
        for _ in range(2):
            self.consent("all", ALL, time=now)
        for _ in range(2):                           # stránka odvolání opakuje, dokud jí ho server nepotvrdí
            self.withdraw()
        c = self.overview()["consent"]
        self.assertEqual((c["granted"], c["revoked"], c["forget"], len(self.proofs())), (1, 1, [CLIENT], 2))

    def test_what_happens_after_measurement_is_turned_off(self):
        """Lhůty běží, správce vidí konverze i čísla k výmazu a odvolat jde i ze stránky, která zůstala otevřená."""
        self.key()
        self.consent("all", ALL)
        code, _, _ = self.buy()
        with self.published('data-mereni="page"', 'data-mereni="vypnuto"'):
            self.withdraw()
            self.assertEqual(set(self.person(code).values()), {None})
            o = self.overview()
            self.assertEqual((o["key"], [c["id"] for c in o["conversions"]], o["consent"]["forget"]), (False, [code], [CLIENT]))
            self.assertEqual(self.w.measurement("key", {"secret": KEY}).status, 404)
            self.assertEqual(self.w.measurement("forgotten", {"clients": [CLIENT]}).status, 200)
            self.assertEqual(self.overview()["consent"]["forget"], [])
            self.w.later(426 * 86400)
            self.assertEqual(self.w.mdb("SELECT id FROM conversions"), [])

    def test_number_to_forget_is_kept_for_fourteen_months(self):
        self.consent("all", ALL)
        self.withdraw()
        self.w.later(424 * 86400)
        self.assertEqual(self.overview()["consent"]["forget"], [CLIENT])
        self.w.later(2 * 86400)
        self.assertEqual((self.overview()["consent"]["forget"], len(self.proofs())), ([], 2))    # doklad zůstává


class TestPaymentTest(ServerCase):
    options = {}

    def test_test_payment_stays_home(self):
        self.key()
        code, guid, _ = self.buy()
        self.assertEqual(self.w.ga4.hits, [])
        o = self.overview()
        self.assertEqual((o["totals"], o["conversions"][0]["trial"]), ({}, "test"))


class LeadTest(ServerCase):
    FORM = """<?php
require __DIR__ . '/mereni/lib/boot.php';
header('Content-Type: application/json');
$lead = \\Cms\\Measurement\\lead($_GET['title'] ?? '', isset($_GET['value']) ? (float) $_GET['value'] : null, $_GET['id'] ?? null);
if (isset($_GET['fail'])) \\Cms\\Measurement\\drop($lead['id']);
echo json_encode(['data' => $lead, 'errors' => null, 'metadata' => ['requestId' => 'x']]);
"""

    def lead(self, sent="", **params):
        (self.w.www / "poptavka.php").write_text(self.FORM, encoding="utf-8")
        st, _, raw = self.w.http("GET", "/poptavka.php?" + urllib.parse.urlencode(params), headers={"Cookie": sent})
        self.assertEqual(st, 200, raw)
        return json.loads(raw)["data"]

    def test_lead_gets_number_and_source(self):
        r = self.lead(cookies(), title="Vestavěná skříň", value="45000")
        self.assertRegex(r["id"], r"^P-\d{6}-[2-9A-HJ-NP-Z]{4}$")
        self.assertEqual(r["source"], "google / cpc, kampaň Nábytek na míru")
        c = self.conversion(r["id"])
        self.assertEqual((c["kind"], c["title"], c["value"], c["currency"], c["ga4"]["state"], c["ads"]["state"]),
                         ("lead", "Vestavěná skříň", 45000, "CZK", "lost", "lost"))
        self.w.measure("seen", {"kind": "lead", "code": r["id"], "tags": True}, cookies())
        c = self.conversion(r["id"])
        self.assertEqual((c["ga4"]["state"], c["ga4"]["via"], c["ads"]["state"]), ("sent", "browser", "sent"))

    def test_lead_without_consent_and_value(self):
        r = self.lead(title="Dveře")
        self.assertEqual(r["source"], "")
        c = self.conversion(r["id"])
        self.assertEqual((c["value"], c["source"], c["ga4"]["state"], c["ads"]["state"]), (None, None, "consent", "consent"))

    def test_lead_with_number_of_the_web(self):
        for _ in range(2):                                                        # opakované volání nic nepřidá
            self.assertEqual(self.lead(cookies(), title="Dveře", id="PZ-3f9a1c0be7d2")["id"], "PZ-3f9a1c0be7d2")
        self.assertEqual(self.conversion("PZ-3f9a1c0be7d2")["title"], "Dveře")
        self.assertEqual(self.lead(cookies(), title="Dveře", id="20261223")["id"], "20261223")       # formulář jede dál
        self.assertIn("začíná písmenem", self.w.errors()[-1])
        self.assertNotIn("20261223", [c["id"] for c in self.overview()["conversions"]])
        self.w.seen = (self.w.dir / "php.log").stat().st_size

    def test_lead_that_was_not_handed_over_does_not_count(self):
        r = self.lead(cookies(), title="Dveře", fail="1")
        self.assertRegex(r["id"], r"^P-")
        self.assertEqual(self.overview()["conversions"], [])

    def test_form_works_without_evidence(self):
        (self.w.dir / "server.mereni.php").unlink()
        self.assertEqual(self.lead(cookies(), title="Dveře"), {"id": None, "source": ""})

    def test_broken_evidence_does_not_stop_form(self):
        self.w.write_measurement(database=(self.w.www / "uvnitr-webu.sqlite").as_posix())
        self.assertEqual(self.lead(cookies(), title="Dveře"), {"id": None, "source": ""})
        self.assertEqual(len(self.w.errors()), 1)
        self.assertIn("mimo složku webu", self.w.errors()[0])
        self.w.write_measurement()
        self.w.seen = (self.w.dir / "php.log").stat().st_size


class InquiryTest(ServerCase):
    """Poptávka z modulu [inquiries]: číslo pro prohlížeč, zdroj návštěvy pro majitele webu a co s ní udělá smazání."""
    options = {"module": "inquiries"}

    def ask(self, sent="", **fields):
        """Odešle formulář s cookies návštěvníka, vrací číslo poptávky pro prohlížeč."""
        st, r = self.w.inquiry(cookies=sent, **fields)
        self.assertEqual((st, r["ok"]), (200, True), r)
        self.w.tick()
        return r.get("lead_id")

    def visit(self, inquiry=1):
        return self.w.admin("inquiry", id=inquiry).data["visit"]

    def mail(self):
        return self.w.smtp.to("dilna@example.com")[-1].get_body(("plain",)).get_content().replace(chr(0xA0), " ")

    def test_browser_gets_number_and_owner_gets_source(self):
        first = {"s": "seznam", "m": "organic", "p": "/hotove-kusy"}
        lead = self.ask(cookies(first=first), zajem="kus", kus="Ořechová polička")
        self.assertRegex(lead, r"^P-\d{6}-[2-9A-HJ-NP-Z]{4}$")
        c = self.conversion(lead)
        self.assertEqual((c["kind"], c["title"], c["record"], c["trial"], c["source"]["c"], c["ga4"]["state"]),
                         ("lead", "Ořechová polička", "1", None, "Nábytek na míru", "lost"))
        self.assertIn("google / cpc, kampaň Nábytek na míru, poprvé seznam / organic", self.mail())
        rows = self.visit()
        self.assertEqual(rows[:2], [["Zdroj návštěvy", "google / cpc, kampaň Nábytek na míru", None], ["Vstupní stránka", "/", self.w.url + "/"]])
        self.assertEqual((rows[2][0], rows[2][1].split(",")[0], len(rows)), ("První návštěva", "seznam / organic", 3))
        self.w.measure("seen", {"kind": "lead", "code": lead, "tags": True}, cookies())
        c = self.conversion(lead)
        self.assertEqual((c["ga4"]["state"], c["ga4"]["via"], c["ads"]["state"]), ("sent", "browser", "sent"))

    def test_same_inquiry_has_one_number(self):
        lead = self.ask(cookies())
        self.assertEqual(self.ask(cookies()), lead)                             # dvojí klepnutí, opakované odeslání
        self.assertEqual([c["id"] for c in self.overview()["conversions"]], [lead])
        self.w.later(601)
        self.assertNotEqual(self.ask(cookies()), lead)
        self.assertEqual([c["record"] for c in self.overview()["conversions"]], ["2", "1"])
        self.assertEqual(self.visit(1)[0], ["Zdroj návštěvy", "google / cpc, kampaň Nábytek na míru", None])

    def test_title_is_what_the_inquiry_is_about(self):
        lead = self.ask(zajem="skrin", zprava="Do ložnice")
        self.assertEqual(self.conversion(lead)["title"], "Vestavěná skříň")
        lead = self.ask(zajem=None, zprava="Nevím přesně")
        self.assertEqual(self.conversion(lead)["title"], "Poptávka")

    def test_robot_has_no_number(self):
        self.assertEqual(self.w.inquiry(pole_x="x", vyplneni="0"), (200, {"ok": True, "silent": True}))
        self.assertEqual(self.overview()["conversions"], [])
        self.assertTrue(self.ask(pole_x="Jana Nováková"))                       # past vyplnil prohlížeč člověku

    def test_who_did_not_allow_measurement(self):
        self.ask()
        self.assertEqual(self.visit(), [["Zdroj návštěvy", "neznámý, zákazník měření nepovolil", None]])
        self.assertNotIn("Odkud zákazník přišel", self.mail())
        self.ask(cookies(), zprava="Druhá")
        self.consent("none", [], before=ALL, sent=cookies())
        self.assertEqual(self.visit(2), [["Zdroj návštěvy", "neznámý, zákazník souhlas s měřením odvolal", None]])

    def test_deleted_inquiry_is_not_counted(self):
        self.ask(cookies())
        lead = self.ask(cookies(), zprava="Druhá")
        self.assertEqual(self.w.admin("delete", {}, id=1).status, 200)
        self.assertEqual([c["id"] for c in self.overview()["conversions"]], [lead])

    def test_old_inquiry_leaves_number_without_words_of_customer(self):
        self.ask(cookies(), kus="Skříň pro paní Novákovou z Lhoty")
        self.w.later(370 * 86400)
        self.assertEqual(self.w.db("SELECT id FROM inquiries"), [])
        row, = self.w.mdb("SELECT title, record FROM conversions")
        self.assertEqual(row, {"title": "Poptávka", "record": None})

    def test_inquiry_that_left_only_by_mail(self):
        self.w.write_config(database=(self.w.dir / "neni" / "x.sqlite").as_posix())
        lead = self.ask(cookies())
        self.assertIsNone(self.conversion(lead)["record"])                      # v editoru není co otevřít
        self.w.write_config()
        self.assertIn("poptávka se neuložila, posílá se e-mailem", self.w.errors()[0])
        self.w.seen = (self.w.dir / "php.log").stat().st_size

    def test_without_measurement_nothing_changes(self):
        settings, web = self.w.settings_path("measurement"), self.w.www / "poptavky" / "web.php"
        settings.unlink()
        self.assertIsNone(self.ask(cookies()))                                  # stránky měří, server evidenci nemá
        self.assertEqual(self.visit(), [])
        self.w.write_measurement(database=(self.w.www / "uvnitr-webu.sqlite").as_posix())
        self.assertIsNone(self.ask(cookies(), zprava="Druhá"))                  # rozbitá evidence poptávku nezastaví
        for line in self.w.errors():
            self.assertRegex(line, "Poptavky [0-9a-f]{16}, měření: .*mimo složku webu")
        self.assertTrue(self.w.errors())
        self.w.seen = (self.w.dir / "php.log").stat().st_size
        self.w.write_measurement()
        php_file = web.read_text(encoding="utf-8")
        try:                                                                    # web bez [measurement]
            web.write_text(re.sub(r"\n +'measurement' => '\w+',", "", php_file), encoding="utf-8", newline="")
            self.assertNotEqual(web.read_text(encoding="utf-8"), php_file)
            self.assertIsNone(self.ask(cookies(), zprava="Třetí"))
        finally:
            web.write_text(php_file, encoding="utf-8", newline="")
        self.assertEqual((len(self.w.smtp.to("dilna@example.com")), self.overview()["conversions"]), (3, []))

    def test_build_connects_modules(self):
        c = AD.read_config(EXAMPLE)
        self.assertEqual(I.load(EXAMPLE, c).web_config()["measurement"], "mereni")
        self.assertNotIn("measurement", I.load(EXAMPLE, {k: v for k, v in c.items() if k != "measurement"}).web_config())


class AdminTest(ServerCase):
    def test_only_with_token(self):
        for token in ("", "x", KEY):
            r = self.w.measurement("overview", token=token)
            self.assertEqual((r.status, r.error), (403, "invalid-token"))

    def test_key_is_never_returned_and_belongs_to_measurement_id(self):
        self.assertFalse(self.overview()["key"])
        r = self.w.measurement("key", {"secret": "přezdívka klíče"})
        self.assertEqual((r.status, r.error), (422, "invalid-key"))
        self.key()
        o = self.overview()
        self.assertTrue(o["key"])
        self.assertNotIn(KEY, json.dumps(o))

    def test_trial_event(self):
        r = self.w.measurement("test", {})
        self.assertEqual((r.status, r.error), (422, "missing-key"))
        self.key()
        self.assertEqual(self.w.measurement("test", {}).status, 200)
        hit, = self.w.ga4.hits
        self.assertEqual((hit["events"][0]["name"], hit["events"][0]["params"]["debug_mode"], hit["events"][0]["params"]["traffic_type"]),
                         ("server_test", True, "internal"))
        self.w.ga4.down = True
        r = self.w.measurement("test", {})
        self.assertEqual((r.status, r.error, r.message), (502, "remote-error", "Google má výpadek, odpověď 503."))
        self.assertIn("odpověď 503.", self.w.errors()[-1])                      # správce ho má i v logu
        self.w.seen = (self.w.dir / "php.log").stat().st_size

    def test_overview_counts_days_and_sources(self):
        self.key()
        self.buy()
        self.w.later(3 * 86400)
        o = self.overview(days=7)
        self.assertEqual((o["days"], len(o["by_day"]), o["totals"]), (7, 7, {"sent": 1}))
        self.assertEqual([d["n"] for d in o["by_day"]], [{}, {}, {}, {"sent": 1}, {}, {}, {}])
        self.assertEqual(o["sources"], [{"s": "google", "m": "cpc", "count": 1}])
        self.assertEqual(self.overview(days=2)["totals"], {})


class SiteTest(unittest.TestCase):
    """Co build vloží do stránek a co by neprošlo do publikace."""

    @classmethod
    def setUpClass(cls):
        cls.config = AD.read_config(EXAMPLE)

    def site(self, **change):
        """Měření ukázky se změněným nastavením, None = klíč pryč."""
        d = json.loads((EXAMPLE / self.config["measurement"]["settings"]).read_text(encoding="utf-8"))
        d = {k: v for k, v in dict(d, **change).items() if v is not None}
        return ME.load(EXAMPLE, self.config, {self.config["measurement"]["settings"]: json.dumps(d)})

    def page(self):
        return (EXAMPLE / "www" / "index.html").read_text(encoding="utf-8")

    def test_words_of_consent_follow_purposes(self):
        both, one = self.site(), self.site(google_ads=None)
        page = both.inject(self.page(), "home")
        self.assertNotIn('data-mereni-for="marketing" hidden', page)
        only = one.inject(page, "home")
        self.assertEqual(only.count('data-mereni-for="marketing" hidden'), page.count('data-mereni-for="marketing"'))
        self.assertEqual(both.inject(only, "home"), page)                       # tam a zpátky beze zbytku
        self.assertEqual((both.check(page), one.check(only)), ([], []))
        off = self.site(container=None, ga4=None, google_ads=None).inject(page, "home")
        self.assertEqual(len(re.findall(r'data-mereni="consent-open" data-mereni-for="analytics" hidden', off)), 1)      # web, který neměří, lištu nenabízí
        self.assertNotRegex(off, r'data-mereni-for="[a-z]+"(?! hidden)')
        self.assertEqual(both.inject(off, "home"), page)

    def test_page_without_question_or_terms_of_google_is_refused(self):
        m, page = self.site(), self.page()
        for bad, word in ((page.replace('data-mereni-purpose="marketing"', ""), "marketing"),
                          (page.replace(ME.GOOGLE_TERMS, "https://example.com/"), ME.GOOGLE_TERMS),
                          (page.replace('data-mereni="consent-open"', ""), "consent-open"),
                          (page.replace("</body>", '<script src="https://www.googletagmanager.com/gtm.js?id=GTM-XXXX"></script></body>'), "druhé vložení")):
            self.assertNotEqual(bad, page)
            self.assertTrue([x for x in m.check(bad) if word in x], word)

    def test_official_code_of_tag_manager_is_replaced_or_refused(self):
        """Kód, který dává ke zkopírování Google, má kolem sebe stejné komentáře jako blok měření."""
        m, page = self.site(), self.page()
        code = """<!-- Google Tag Manager -->
<script>(function(w,d,s,l,i){w[l]=w[l]||[];w[l].push({'gtm.start':
new Date().getTime(),event:'gtm.js'});var f=d.getElementsByTagName(s)[0],
j=d.createElement(s),dl=l!='dataLayer'?'&l='+l:'';j.async=true;j.src=
'https://www.googletagmanager.com/gtm.js?id='+i+dl;f.parentNode.insertBefore(j,f);
})(window,document,'script','dataLayer','GTM-STARY12');</script>
<!-- End Google Tag Manager -->
"""
        own = ME.BLOCK_RE.search(page).group()
        off = self.site(container=None, ga4=None, google_ads=None)
        bare = off.inject(page, "home")
        frame = """<!-- Google Tag Manager (noscript) -->
<noscript><iframe src="https://www.googletagmanager.com/ns.html?id=GTM-STARY12"></iframe></noscript>
<!-- End Google Tag Manager (noscript) -->
"""
        web = bare.replace("</head>", code + "</head>").replace("</body>", frame + "</body>")
        self.assertEqual((off.inject(web, "home"), web.count("GTM-STARY12")), (web, 2))      # dokud správce nevyplní ID, měří web po staru
        new = m.inject(web, "home")                                             # potom blok starý kód nahradí
        self.assertEqual((m.check(new), "GTM-STARY12" in new, new.count('data-mereni="page"')), ([], False, 1))
        for bad in (page.replace(own, own + code), page.replace(own, code + own), page.replace("</head>", code + "</head>")):
            built = m.inject(bad, "home")
            self.assertEqual((built.count('data-mereni="page"'), m.inject(built, "home")), (1, built))
            self.assertEqual(["druhé vložení" in x for x in m.check(built)], [True])
        tracker = code.replace("https://www.googletagmanager.com/gtm.js?id=", "https://www.clarity.ms/tag/")
        self.assertIn("www.clarity.ms", " ".join(m.check(page.replace("</head>", tracker + "</head>"))))

    def test_policy_from_times_without_measurement_is_refused(self):
        m = self.site()
        page = (EXAMPLE / "www" / "ochrana-osobnich-udaju.html").read_text(encoding="utf-8")
        old = page.replace("</main>", "<p>Web nepoužívá <strong>cookies</strong> ani měřicí kódy.</p></main>")
        self.assertEqual((m.check(page), len(m.check(old))), ([], 1))
        self.assertIn("nepoužívá cookies ani měřicí kódy", m.check(old)[0])
        for text in ("Cookies nepoužíváme.", "Web nepoužívá&nbsp;cookies.", "Nepoužíváme analytické ani marketingové cookies.", "Google Analytics nepoužíváme."):
            self.assertIn("ale web měří", m.check(page.replace("</main>", "<p>%s</p></main>" % text))[0], text)
        for text in ("Bez vašeho souhlasu nepoužíváme analytické cookies.", "Dokud měření nepovolíte, cookies nepoužíváme.", "Údaje nepoužíváme k profilování.",
                     "Uložíme volbu, tzv. souhlas. Údaje nepoužíváme jinak."):
            self.assertEqual(m.check(page.replace("</main>", "<p>%s</p></main>" % text)), [], text)
        self.assertEqual(m.check(page.replace("</main>", "<p hidden>Cookies nepoužíváme.</p></main>")), [])
        visits = self.site(google_ads=None)                                     # web bez reklam: o reklamních cookies má pravdu
        for text in ("Web nepoužívá marketingové cookies.", "Marketingové cookies (např. Google Ads): web je zatím nepoužívá.", "Cookies třetích stran web nepoužívá."):
            say = lambda p: p.replace("</main>", "<p>%s</p></main>" % text)      # noqa: B023,E731
            self.assertIn("nepoužívá", m.check(say(page))[0], text)
            self.assertEqual(visits.check(say(visits.inject(page, "legal"))), [], text)
        article = self.page().replace("</main>", "<p>Kdo nepoužívá cookies, lištu nepotřebuje.</p></main>")
        self.assertEqual(m.check(article), [])                                  # článek o cookies není slib webu

    def test_policy_has_to_say_what_the_web_really_does(self):
        page = (EXAMPLE / "www" / "ochrana-osobnich-udaju.html").read_text(encoding="utf-8")
        m, open_ = self.site(), self.site(consent={"mode": "advanced"})
        said = open_.inject(page, "legal")
        self.assertIn("vaši IP adresu", " ".join(ME.sentences(said)))
        self.assertNotIn("vaši IP adresu a typ", " ".join(ME.sentences(page)))
        self.assertEqual((m.check(page), open_.check(said)), ([], []))
        for bad, word in ((said.replace('data-mereni-for="advanced"', ""), 'data-mereni-for="advanced"'),
                          (said.replace("</main>", "<p>Bez povolení nic neodejde.</p></main>"), "Bez povolení nic neodejde"),
                          (said.replace("Google Ads", "Reklamy"), "o Google Ads neříká nic")):
            self.assertEqual([word in x for x in open_.check(bad)], [True], word)
        quiet = {"index": self.page(), "ochrana-osobnich-udaju": page.replace("Google Analytics", "Nástroj")}
        self.assertEqual([x["page"] for x in m.usage(quiet)["problems"]], ["ochrana-osobnich-udaju"])

    def test_what_loads_before_the_question_is_reported(self):
        m, page = self.site(), self.page()
        for code, host in (('<script src="https://connect.facebook.net/en_US/fbevents.js"></script>', "connect.facebook.net"),
                           ('<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=X">', "fonts.googleapis.com"),
                           ('<link href="//cdn.example.net/x.css" rel="preload stylesheet">', "cdn.example.net"),
                           ("<script>(function(d){var s=d.createElement('script');s.src='https://www.clarity.ms/tag/x'})(document)</script>", "www.clarity.ms")):
            self.assertIn(host, " ".join(m.check(page.replace("</head>", code + "</head>"))), code)
        for code in ('<iframe data-src="https://www.youtube.com/embed/x"></iframe>', '<link rel="canonical" href="https://jinde.example.net/">',
                     '<link rel="alternate" href="https://jinde.example.net/">', '<p>Clarity (clarity.ms) nepoužíváme.</p>',
                     '<script src="https://www.example.com/x.js"></script>'):
            self.assertEqual(m.check(page.replace("</body>", code + "</body>")), [], code)

    def test_long_text_is_shortened_and_code_is_not(self):
        """Dlouhý název nesmí zastavit uložení kusu ani build. Kód zkrátit nejde, dva kusy by splynuly."""
        m = self.site()
        x = m.item("A-1", "Stůl " * 30, category=["Hotové kusy", "z dubového masivu " * 9], brand="z" * 120)
        self.assertEqual((len(x["item_name"]), len(x["item_category2"]), len(x["item_brand"])), (99, 100, 100))
        self.assertIn("data-mereni-item", m.card(x, "k-mani", "Hotové kusy " * 12, 0))
        with self.assertRaisesRegex(ME.MeasurementError, "item_id"):
            m.card(m.item("A" * 101, "Skříň"), "k-mani", "Hotové kusy", 0)

    def test_item_has_up_to_five_categories(self):
        m = self.site()
        x = m.item("A-1", "Stůl", 100000, 21, category=["Nábytek", "Stoly", "Jídelní", "Dub", "Masiv", "Navíc"])
        self.assertEqual([v for k, v in x.items() if k.startswith("item_category")], ["Nábytek", "Stoly", "Jídelní", "Dub", "Masiv"])
        self.assertIn("item_category5", m.card(x, "k-mani", "Hotové kusy", 0))
        self.assertIn("item_category5", m.event_block("view_item", m.ecommerce([x])))

    def test_settings_need_analytics(self):
        for bad in ({"ga4": None}, {"ga4": None, "google_ads": None}, {"container": None}, {"container": None, "google_ads": None}):
            with self.assertRaises(ME.MeasurementError):
                self.site(**bad)
        self.assertEqual([self.site(container=None, ga4=None, google_ads=None).on, self.site(google_ads=None).purposes()], [False, ["analytics"]])

    def test_own_event_has_to_fit_ga4(self):
        event = {"when": "Kdy", "why": "Proč", "params": {"required": ["pricing_area"]}}
        own = {"params": {"pricing_area": {"type": "string", "label": "Oblast ceníku"}}, "events": {"view_pricing": event}}
        self.assertIn("view_pricing", ME.plan(own)["events"])
        many = {"p%d" % i: {"type": "string", "label": "x"} for i in range(17)}
        for bad in ({"events": {"purchase": event}}, {"events": {"ga_event": event}}, {"events": {"view_pricing": event}},
                    {"params": many, "events": {"x": dict(event, params={"required": list(many)})}},
                    {"params": own["params"], "events": {"a" * 39: dict(event, key_event=True)}},
                    # jméno, kterým by web přepsal zobrazení stránky, návštěvu nebo parametry od motoru
                    {"params": own["params"], "events": {"page_view": event}}, {"params": own["params"], "events": {"session_start": event}},
                    {"params": {"session_id": own["params"]["pricing_area"]}}, {"params": {"user_id": own["params"]["pricing_area"]}},
                    {"params": {"page_type": own["params"]["pricing_area"]}}, {"params": {"traffic_type": own["params"]["pricing_area"]}}):
            with self.assertRaises(ME.MeasurementError):
                ME.plan(bad)

    def test_site_adds_its_params_to_event_of_engine(self):
        phone = {"has_phone": {"type": "string", "label": "Uvedl telefon"}}
        p = ME.plan({"params": phone, "extend": {"generate_lead": ["has_phone"]}})
        e = {"event": "generate_lead", "event_params": {"form_name": "Poptávka", "has_phone": "yes"}}
        self.assertEqual((ME.problems(p, e), len(ME.problems(ME.plan(), e))), ([], 1))
        many = {"p%d" % i: {"type": "string", "label": "x"} for i in range(17)}
        for bad in ({"extend": {"generate_lead": ["has_phone"]}}, {"params": phone, "extend": {"purchase": ["has_phone"]}},
                    {"params": phone, "extend": {"nic": ["has_phone"]}}, {"params": many, "extend": {"generate_lead": list(many)}},
                    {"extend": {"generate_lead": ["lead_type"]}}, {"params": phone, "extend": {"generate_lead": "has_phone"}}):
            with self.assertRaises(ME.MeasurementError):
                ME.plan(bad)

    @unittest.skipIf(shutil.which("node") is None, "bez Node")
    def test_debugging_on_the_web_judges_events_like_the_build(self):
        p = ME.plan()
        item = {"item_id": "A-1", "item_name": "Hrnek", "price": 100, "quantity": 2}
        cases = [{"event": "view_item", "ecommerce": {"currency": "CZK", "value": 200, "items": [item]}},
                 {"event": "view_item", "ecommerce": {"value": 150, "items": [item, {"item_id": "A-2"}]}},
                 {"event": "view_item", "ecommerce": {"items": [dict(item, item_availability="nic", barva="x", price="100")]}},
                 {"event": "view_item", "ecommerce": {"currency": "Kč", "value": 1, "items": [item]}, "event_params": {"form_name": "x"}},
                 {"event": "view_item", "ecommerce": {"currency": "CZK", "value": 150, "items": [item]}}, {"event": "view_item"}, {"event": "nic"}, {"event": "refund", "ecommerce": {"transaction_id": "1", "currency": "CZK", "value": 5, "items": [item]}},
                 {"event": "generate_lead", "event_params": {"form_name": "123", "value": 10}},
                 {"event": "generate_lead", "event_params": {"form_name": "Poptávka", "lead_type": "x" * 101}},
                 {"event": "contact_click", "event_params": {"contact_method": "phone", "placement": "footer"}}]
        js = ("const fs=require('fs');globalThis.window={mereni:{log:[]}};globalThis.document={};"
              "(0,eval)(fs.readFileSync(process.argv[1],'utf8'));const x=JSON.parse(fs.readFileSync(0,'utf8'));"
              "process.stdout.write(JSON.stringify(x.cases.map(e=>window.mereni.check(x.plan,e))))")
        r = subprocess.run(["node", "-e", js, str(ME.PLAN_FILE.parent / "ladeni.js")], input=json.dumps({"plan": p, "cases": cases}).encode("utf-8"),
                           capture_output=True, timeout=30)
        self.assertEqual((r.returncode, r.stderr), (0, b""))
        self.assertEqual(json.loads(r.stdout.decode("utf-8")), [ME.problems(p, e) for e in cases])

    def test_container_is_complete_and_known_by_its_mark(self):
        m = self.site()
        doc = TM.container(m)
        self.assertEqual(TM.lint(doc), [])
        self.assertNotIn("ignore_referrer", str(doc))                           # platí i s hodnotou false: všechny návštěvy by byly přímé
        mark = "khoder-cms:" + TM.fingerprint(m)
        self.assertEqual(json.dumps(doc).count(mark), 1)
        self.assertEqual(TM.fingerprint(self.site(ga4="G-JINE123456")), TM.fingerprint(m))     # ID čte z datové vrstvy
        self.assertNotEqual(TM.fingerprint(self.site(google_ads=None)), TM.fingerprint(m))     # značky navíc nebo míň ne
        js = 'data = {"resource": {"version":"7", "x": "%s", "macros":[{"function":"__c","vtp_value":"G-CIZIID1234"}]}}'
        self.assertEqual(TM.published(m, js % mark), {"state": "ok", "version": "7", "others": ["G-CIZIID1234"]})
        self.assertEqual(TM.published(m, js % "khoder-cms:1-00000000")["state"], "old")
        self.assertEqual(TM.published(m, js % "neco")["state"], "foreign")
        google = next(t for t in doc["containerVersion"]["tag"] if t["name"] == "Google tag")
        table = next(x["list"] for x in google["parameter"] if x["key"] == "configSettingsTable")
        self.assertEqual({x["map"][0]["value"]: x["map"][1]["value"] for x in table}, {"cookie_expires": "34128000", "cookie_update": "false"})

    def test_foreign_conversions_in_container_are_named(self):
        """Tvar značek je opsaný z veřejných kontejnerů skutečných webů, 23. 12. 2026."""
        m = self.site()
        tag = lambda account, label: '{"function":"__awct","metadata":["map"],"vtp_conversionId":%s,"vtp_enableConversionLinker":true,"vtp_conversionLabel":%s,"tag_id":7}' % (       # noqa: E731,E501
            json.dumps(account), json.dumps(label))
        ours = [tag("123456789", "ukazkaNakup1"), tag("123456789", "ukazkaPoptavka1")]
        macros = '[{"function":"__e"},{"function":"__c","vtp_value":"987654321"},{"function":"__v","vtp_name":"x"}]'

        def others(tags, mark="khoder-cms:" + TM.fingerprint(m), macros=macros):
            return TM.published(m, 'var data = {"resource": {"version":"7","macros":%s,"tags":[%s],"predicates":["%s"]}};' % (macros, ",".join(tags), mark))["others"]
        self.assertEqual(others(ours), [])
        self.assertEqual(others(ours + [tag("123456789", "zrusenyKlik1")]), ["AW-123456789/zrusenyKlik1"])           # zrušená konverze po importu zůstane
        self.assertEqual(others(ours + ours[:1]), ["AW-123456789/ukazkaNakup1"])                                         # týž štítek ve dvou značkách
        self.assertEqual(others(ours, mark="nic"), ["AW-123456789/ukazkaNakup1", "AW-123456789/ukazkaPoptavka1"])      # kontejner z doby před webem
        self.assertEqual(others(ours + [tag(["macro", 1], "cizi1")]), ["AW-987654321/cizi1"])
        self.assertEqual(others(ours + [tag(["macro", 2], "cizi1")]), ["Google Ads s ID z proměnné"])
        self.assertEqual(others(ours + [tag(["macro", 99], "cizi1")]), [])                                             # neznámý tvar nic netvrdí

    def test_steps_in_ads_follow_settings(self):
        actions = lambda **c: {x[0]: x[1] for s in TM.ads_steps(self.site(**c)) if s["key"] == "ads_actions" for x in s["items"]}      # noqa: E731
        self.assertIn("nebo žádná", actions()["Poptávka"])                      # prázdnou hodnotu pošle Tag Manager jako nulu
        self.assertIn("u každé konverze liší", actions(lead_value=1500)["Poptávka"])
        self.assertIn("sekundární", actions()["Dosavadní konverze téhož"])
        self.assertEqual(list(actions(google_ads={"id": "AW-123456789", "labels": {"contact_click": "ukazkaKlik1"}})), ["Klik na kontakt"])
        self.assertIn("https://www.example.com/?mereni=interni", str(TM.ga4_steps(self.site(), [])))

    def test_consent_starts_tags_that_missed_the_page_view(self):
        """Značku, kterou zastavil chybějící souhlas, Tag Manager podruhé spustí jen s volbou „jednou za událost“."""
        for mode, later in (("basic", ["consent_analytics", "consent_marketing"]), ("advanced", [])):
            v = TM.container(self.site(consent={"mode": mode}))["containerVersion"]
            names = {x["triggerId"]: x["customEventFilter"][0]["parameter"][1]["value"] for x in v["trigger"]}
            tags = [x for x in v["tag"] if x["type"] == "googtag"]
            self.assertEqual([names[i] for x in tags for i in x["firingTriggerId"] if i in names], later)
            self.assertEqual({x["tagFiringOption"] for x in tags}, {"ONCE_PER_EVENT"})

    def test_settings_of_accounts_are_read_from_public_library(self):
        """Tvar je opsaný z veřejných knihoven gtag/js skutečných účtů, 23. 12. 2026."""
        m = self.site()
        key = lambda *names: '{"function":"__ccd_conversion_marking","priority":5,"vtp_conversionRules":["list",%s],"tag_id":1}' % ",".join(     # noqa: E731
            json.dumps(["map", "matchingRules", json.dumps({"type": 5, "args": [{"stringValue": n}, {"contextValue": {"keyParts": ["eventName"]}}]})]) for n in names)
        lib = lambda *parts: 'var data = {"resource": {"tags":[%s]}};' % ",".join(parts)                                                         # noqa: E731
        ga, ads = ('{"function":"__gct","vtp_trackingId":"G-EXAMPLE123","vtp_sessionDuration":0,"tag_id":11}',
                   '{"function":"__dest_aw","vtp_destinationId":"AW-123456789","tag_id":5}')
        detect = '{"function":"__ogt_1p_data_v2","vtp_isAutoEnabled":%s,"vtp_autoPhoneEnabled":false,"vtp_isEnabled":true,"vtp_autoEmailEnabled":true,"tag_id":9}'
        accept = '{"function":"__ccd_add_1p_data","vtp_acceptAutomatic":true,"vtp_acceptCode":true,"vtp_acceptUserData":true,"tag_id":13}'
        history, forms = '{"function":"__ccd_em_page_view","vtp_historyEvents":true,"tag_id":27}', '{"function":"__ccd_em_form","tag_id":15}'

        def checks(ga4, google_ads):
            return TM.google_checks(m, {"ga4": ga4, "google_ads": google_ads})
        good = checks(lib(ga, key("purchase", "generate_lead"), detect % "true"), lib(ads, accept, detect % "false"))
        self.assertEqual((set(good["checks"].values()), good["unknown"]), ({True}, []))       # bez ccd_add_1p_data GA4 údaje nesbírá
        bad = checks(lib(ga, key("form_submit"), history, forms, accept, detect % "true"), lib(ads, forms, accept, detect % "true"))["checks"]
        self.assertEqual({k for k, v in bad.items() if v}, {"ads_enhanced"})
        # každý klíč kroku v panelu má své ověření a naopak
        steps = TM.ga4_steps(m, list(m.plan["events"])) + TM.ads_steps(m)
        self.assertEqual({x[2] for s in steps for x in s["items"] if len(x) > 2}, set(bad))
        # překlep v ID, neznámý tvar, bez odpovědi
        typo = lib('{"function":"__gct","once_per_event":true,"vtp_trackingId":["macro",1],"tag_id":1}')
        self.assertEqual(checks(typo, "něco jiného"), {"checks": {}, "unknown": ["ga4"]})
        self.assertEqual(checks(None, lib(ads, '{"function":"__ccd_add_1p_data",')), {"checks": {}, "unknown": []})


@unittest.skipIf(shutil.which("git") is None, "bez gitu")
class EditorTest(ServerCase):
    """Panel Měření: stránky a nastavení z repa, konverze z webu, uložení jako každá jiná změna v editoru."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        import editor as E
        cls.addClassCleanup(mock.patch.object(E, "log").start() and mock.patch.stopall)
        cls.url = cls.w.editor()

    def setUp(self):
        super().setUp()
        MG._live.clear()
        self.before = self.settings()

    def tearDown(self):
        self.undo()
        super().tearDown()

    def undo(self):
        for e in self.w.app.web.editor.journal.unpublished()[::-1]:
            self.assertEqual(editor_call(self.url, "/api/undo", {"id": e["id"]})[0], 200)

    def call(self, path, data=None):
        return editor_call(self.url, "/api/measurement" + path, data)

    def settings(self):
        return json.loads((self.w.web / "content" / "mereni.json").read_text(encoding="utf-8"))

    def page(self, name="index"):
        return (self.w.web / "www" / (name + ".html")).read_text(encoding="utf-8")

    def form(self, **change):
        """Data, která panel pošle: dnešní nastavení a změny."""
        d = self.call("")[1]
        s = d["settings"]
        form = {"container": s.get("container"), "ga4": s.get("ga4"), "google_ads": s.get("google_ads"), "lead_value": s.get("lead_value"),
                "mode": s["consent"]["mode"]}
        return {"v": d["v"], "settings": dict(form, **change)}

    def save(self, form):
        """Potvrdí i zamčené stránky, vrací (souhrn, výsledek)."""
        st, ask = self.call("/settings", form)
        self.assertEqual((st, "confirm" in ask), (200, True), ask)
        st, done = self.call("/settings", dict(form, confirm=ask["confirm"], owners=True))
        self.assertEqual((st, done.get("ok")), (200, True), done)
        site = self.w.app.web.editor.site                                       # publikaci zastaví stránka, kterou by build přepsal
        self.assertEqual([x for slug in site.registry() for x in site.check(slug, self.page(slug)) if "neodpovídá datům" in x], [])
        return ask, done

    def test_panel_reads_web_and_evidence(self):
        st, page = editor_call(self.url, "/_mereni")
        self.assertEqual((st, TOKEN in page), (200, False))
        st, d = self.call("")
        self.assertEqual((st, d["on"], d["purposes"], d["pages"]["problems"]), (200, True, ALL, []))
        self.assertEqual(d["pages"]["total"], len(list((self.w.web / "www").rglob("*.html"))))
        self.assertEqual({x["key"] for x in d["ga4"]} & {"event_dimensions", "key_events"}, {"event_dimensions", "key_events"})
        self.assertEqual((self.call("/server")[1]["key"], self.call("", {"op": "key", "secret": KEY})[1]["server"]), (False, {"key": True}))
        code, _, _ = self.buy()
        self.assertEqual([c["id"] for c in self.call("/server")[1]["conversions"]], [code])
        self.assertEqual(self.call("", {"op": "test"})[0], 200)
        self.assertEqual([e["params"]["debug_mode"] for e in self.w.ga4.events("server_test")], [True])
        self.assertEqual(self.call("", {"op": "overview"})[0], 404)

    def test_saved_settings_reach_every_page(self):
        ask, done = self.save(self.form(container="GTM-NOVY123", lead_value=1500))
        self.assertEqual([(c["key"], c["old"], c["new"]) for c in ask["changes"]],
                         [("container", "GTM-EXAMPLE", "GTM-NOVY123"), ("lead_value", "", "1\u00a0500\u00a0Kč")])
        self.assertEqual((ask["pages"], len(done["pages_changed"])), (15, 15))
        self.assertEqual(self.settings(), dict(self.before, container="GTM-NOVY123", lead_value=1500))
        self.assertIn("GTM-NOVY123", self.page())
        self.assertNotIn("GTM-EXAMPLE", self.page())
        self.assertTrue(self.call("/settings", self.form())[1]["unchanged"])
        st, _ = editor_call(self.url, "/api/undo", {"id": done["entry"]})
        self.assertEqual((st, self.settings(), "GTM-EXAMPLE" in self.page()), (200, self.before, True))

    def test_new_purpose_asks_everyone_again(self):
        labels = list(self.before["google_ads"]["labels"])
        ask, _ = self.save(self.form(google_ads=None))
        self.assertEqual([c["key"] for c in ask["changes"]], ["google_ads"] + labels)     # účel zmizel, souhlasy platí dál
        self.assertTrue(ask["container"])
        self.assertIn('data-mereni-for="marketing" hidden', self.page())
        ask, _ = self.save(self.form(google_ads=self.before["google_ads"]))
        self.assertEqual([c["key"] for c in ask["changes"]], ["google_ads"] + labels + ["revision"])
        self.assertEqual(self.settings()["consent"]["revision"], 2)
        ask, _ = self.save(dict(self.form(), again=True))
        self.assertEqual([(c["key"], c["new"]) for c in ask["changes"]], [("revision", "3")])

    def test_after_a_break_everyone_is_asked_again(self):
        """Vypnuté nastavení si nepamatuje, na co se web ptal: kdo povolil jen měření, tomu by reklama zůstala zakázaná."""
        self.save(self.form(google_ads=None))
        self.save(self.form(container="", ga4="", google_ads=None))
        self.assertNotIn('data-mereni="page"', self.page())
        self.save(self.form(container="GTM-EXAMPLE", ga4="G-EXAMPLE123", google_ads=self.before["google_ads"]))
        self.assertEqual(self.settings()["consent"]["revision"], 2)
        self.assertEqual(self.call("")[1]["pages"]["problems"], [])

    @contextlib.contextmanager
    def policy(self, old, new):
        """Zásady webu, do kterých někdo sáhl mimo panel. Na konci bloku se vrátí i s tím, co se v něm uložilo."""
        path = self.w.web / "www" / "ochrana-osobnich-udaju.html"
        text = path.read_text(encoding="utf-8")
        self.assertIn(old, text)
        path.write_text(text.replace(old, new), encoding="utf-8", newline="\n")
        try:
            yield
        finally:
            self.undo()
            path.write_text(text, encoding="utf-8", newline="\n")

    def test_older_mistake_on_page_does_not_stop_change(self):
        """Zastaví jen to, co by změna pokazila. Zúžit měření musí jít i na webu, kde něco nesedí."""
        with self.policy("</main>", "<p>Cookies nepoužíváme.</p></main>"):
            self.assertIn("ale web měří", self.call("")[1]["pages"]["problems"][0]["text"])
            self.save(self.form(lead_value=1500))

    def test_policy_without_word_about_the_mode_stops_change(self):
        with self.policy('<p data-mereni-for="advanced" hidden>', "<p hidden>"):
            st, d = self.call("/settings", self.form(mode="advanced"))
            self.assertEqual((st, d["code"], len(d["details"])), (422, "verify", 1), d)
            self.assertTrue(d["details"][0].startswith("Ochrana osobních údajů: "), d)
        self.save(self.form(mode="advanced"))
        self.assertEqual(self.call("")[1]["pages"]["problems"], [])

    def test_forgotten_visitors_are_those_the_admin_saw(self):
        for visitor, client in (("aaaaaaaaaaaa", "1111111111.1765993920"), ("bbbbbbbbbbbb", "2222222222.1765993920")):
            self.consent("all", ALL, visitor=visitor)
            self.consent("none", [], before=ALL, visitor=visitor, client=client)
        self.assertEqual(self.call("/server")[1]["consent"]["forget"], ["1111111111.1765993920", "2222222222.1765993920"])
        self.assertEqual(self.call("", {"op": "forgotten", "clients": ["1111111111.1765993920"]})[0], 200)
        self.assertEqual(self.call("/server")[1]["consent"]["forget"], ["2222222222.1765993920"])

    def test_corrected_label_is_a_change(self):
        ads = json.loads(json.dumps(self.before["google_ads"]))
        old, ads["labels"]["purchase"] = ads["labels"]["purchase"], "OpravenyStitek1"
        ask, _ = self.save(self.form(google_ads=ads))
        self.assertEqual([(c["key"], c["old"], c["new"]) for c in ask["changes"]], [("purchase", old, "OpravenyStitek1")])
        self.assertTrue(ask["container"])                                       # štítek je v kontejneru, publikuje se znovu
        self.assertEqual(self.settings()["google_ads"], ads)

    def test_what_is_refused(self):
        form = self.form(container="GTM-NOVY123")
        self.assertEqual(self.call("/settings", dict(form, v="stare"))[1]["code"], "stale")
        for bad in (dict(container="UA-1-1"), dict(container=""), dict(ga4="GTM-ABC"), dict(ga4=""), dict(google_ads={"id": "123", "labels": {}}),
                    dict(lead_value=-5), dict(mode="nic")):
            st, d = self.call("/settings", self.form(**bad))
            self.assertEqual((st, d["code"]), (422, "invalid"), bad)
        token = self.call("/settings", form)[1]["confirm"]
        self.assertEqual(self.call("/settings", dict(form, confirm=token))[1]["code"], "owners")
        self.assertEqual(self.settings(), self.before)

    def test_only_admin_changes_measurement(self):
        import apply as A
        with mock.patch.object(A, "LOCAL", dict(A.LOCAL, role="editor")):
            self.assertEqual(self.call("")[0], 200)
            self.assertEqual(self.call("/settings", self.form(container="GTM-NOVY123"))[0], 403)
            self.assertEqual(self.call("", {"op": "key", "secret": KEY})[0], 403)

    def test_state_of_published_container(self):
        m = ME.load(self.w.web, AD.read_config(self.w.web))
        ours = '"version":"4" "khoder-cms:%s"' % TM.fingerprint(m)
        library = '{"function":"__gct","vtp_trackingId":["macro",1]}'
        for js, state in ((ours, "ok"), ('"version":"4" "khoder-cms:1-00000000"', "old"), ('"version":"4"', "foreign"), (None, "missing")):
            with mock.patch.object(MG, "fetch", side_effect=lambda url: js if "/gtm.js?id=GTM-EXAMPLE" in url else library if "id=G-" in url else "") as fetch:
                for path in ("/container?fresh=1", "/container"):                # podruhé z paměti
                    got = self.call(path)[1]
                    self.assertEqual((got["state"], got["checks"], got["unknown"]), (state, {}, ["ga4"]))
                self.assertEqual(sorted(c.args[0].rsplit("=", 1)[1] for c in fetch.call_args_list), ["AW-123456789", "G-EXAMPLE123", "GTM-EXAMPLE"])

        def outage(url):                                                         # knihovny neodpověděly, kontejner ano
            if "gtag/js" in url:
                raise urllib.error.URLError("x")
            return ours
        MG._live.clear()
        with mock.patch.object(MG, "fetch", side_effect=outage):
            got = self.call("/container?fresh=1")[1]
            self.assertEqual((got["state"], got["checks"], got["unknown"]), ("ok", {}, []))
        with mock.patch.object(MG, "fetch", side_effect=urllib.error.URLError("x")):
            self.assertEqual(self.call("/container?fresh=1")[1], {"state": "unreachable"})


if __name__ == "__main__":
    unittest.main()
