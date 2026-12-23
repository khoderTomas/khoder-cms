# -*- coding: utf-8 -*-
"""Prodej (shop.py a PHP část shop/) nad kopií ukázkového webu: objednávka, platba, oznámení brány, zásilka,
e-maily, odstoupení, správa objednávek i přehled v editoru. PHP běží doopravdy, falešný je jen Stripe,
Zásilkovna a poštovní server (shop_world.py). Bez PHP 8.3+ se zkouší jen Python; proměnná CMS_TEST_PHP
(cesta k PHP) z chybějícího PHP dělá chybu.

  python -m unittest discover -s tests -t tests -p "test_shop.py"
"""
import json
import os
import re
import shutil
import ssl
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from unittest import mock

CMS = Path(__file__).resolve().parents[1]
EXAMPLE = CMS / "example"
sys.path.insert(0, str(CMS))
sys.path.insert(0, str(CMS / "tests"))
import adapter as AD        # noqa: E402
import collection as CO     # noqa: E402
import shop as S            # noqa: E402
from fail import Fail       # noqa: E402
from shop_world import BRANCH_EXTERNAL, PDF, TOKEN, Fake, FakeSmtp, World, php        # noqa: E402

AD.load(EXAMPLE)
PHP = php()
PIECE, HEAVY, ASK = "orechova-policka", "dubova-skrin-s-posuvnymi-dvermi", "kuchynsky-ostruvek-z-jasanu"
NBSP = chr(0xA0)
# objednávka má tvar GET /api/orders/{code} ze Shoptet API: názvy se nemění, čtou je i jiné nástroje
ORDER_KEYS = {"code", "guid", "creationTime", "changeTime", "email", "phone", "addressesEqual", "vatPayer", "vatMode",
              "billingMethod", "paymentMethod", "shipping", "shippingDetails", "adminUrl", "status", "price", "paid",
              "billingAddress", "deliveryAddress", "onlinePaymentLink", "paymentMethods", "shippings", "items", "notes",
              "paymentTransactions"}


def text(m, kind="plain"):
    """Text e-mailu; pevné mezery jako obyčejné, ať se s ním dobře porovnává."""
    return m.get_body((kind,)).get_content().replace(NBSP, " ")


def files(m):
    return {a.get_filename(): a.get_content() for a in m.iter_attachments()}


@unittest.skipIf(PHP is None, "bez PHP 8.3+ s pdo_sqlite, curl, mbstring, dom a simplexml")
class ShopCase(unittest.TestCase):
    """Jeden svět na třídu, prázdná evidence na zkoušku. PHP nesmí nic napsat do logu, leda to zkouška čeká."""
    options = {}

    @classmethod
    def setUpClass(cls):
        cls.w = World(**cls.options)
        cls.addClassCleanup(cls.w.close)

    def setUp(self):
        self.w.reset()

    def tearDown(self):
        self.w.tick()
        self.assertEqual(self.w.errors(), [])

    def logged(self, *patterns):
        """Chyby v logu, které zkouška čeká, ve stejném pořadí."""
        self.w.tick()
        got = self.w.errors()
        self.assertEqual(len(got), len(patterns), got)
        for line, want in zip(got, patterns):
            self.assertRegex(line, want)
        self.w.seen = (self.w.dir / "php.log").stat().st_size

    def refused(self, answer, status, reason, **fields):
        self.assertEqual((answer.status, answer.error, answer.fields), (status, reason, fields), answer)
        return answer.data

    def product(self, code=PIECE):
        r = self.w.api("product", code=code)
        self.assertEqual(r.status, 200, r)
        return r.data

    def seen_by_customer(self, guid):
        return self.w.api("order", guid=guid).data

    def detail(self, code):
        r = self.w.admin("order", code=code)
        self.assertEqual(r.status, 200, r)
        return r.data

    def history(self, code):
        return [h["text"].replace(NBSP, " ") for h in reversed(self.detail(code)["orderHistory"])]

    def mails(self, addr):
        self.w.tick()
        return self.w.smtp.to(addr)


JANA, SELLER = "jana@example.com", "dilna@example.com"


class PurchaseTest(ShopCase):
    """Zkušební režim brány: nákup od stránky kusu po potvrzení."""

    def test_purchase_from_product_page_to_confirmation(self):
        w = self.w
        p = self.product()
        self.assertEqual((p["state"], p["claimedUntil"], p["pickers"]), ("free", None, {"zasilkovna": "0123456789abcdef"}))
        self.assertEqual(p["product"]["variants"], [{
            "code": PIECE, "stock": "1.000", "unit": "ks", "weight": "3.200", "width": "26.0", "height": "24.0",
            "depth": "66.0", "price": "2390.00", "includingVat": True, "vatRate": "0.00", "currencyCode": "CZK"}])
        self.assertEqual([(m["guid"], m["price"]) for m in p["shippingMethods"]],
                         [("zasilkovna-vydejni-misto", "89.00"), ("zasilkovna-na-adresu", "129.00"), ("osobni-odber", "0.00"),
                          ("dovoz-dilnou", "1900.00")])

        r = w.order(notes={"customerRemark": "Zvoňte\r\nu Nováků"})
        self.assertEqual((r.status, r.error), (201, None), r)
        o = r.data["order"]
        self.assertRegex(o["code"], r"^20\d\d0001$")
        s = w.stripe.last()
        self.assertEqual(o["onlinePaymentLink"], s["url"])
        q = s["_params"]
        self.assertEqual((s["amount_total"], s["client_reference_id"], q["customer_email"], q["mode"], q["locale"]),
                         (247900, o["code"], JANA, "payment", "cs"))
        self.assertEqual((q["line_items[0][price_data][product_data][name]"], q["line_items[1][price_data][unit_amount]"]),
                         ("Ořechová polička", "8900"))
        self.assertEqual(q["success_url"], "%s/objednavka-prijata?order=%s" % (w.url, o["guid"]))
        self.assertEqual(q["cancel_url"], "%s/objednavka?order=%s" % (w.url, o["guid"]))
        self.assertEqual(list(w.stripe.keys), ["order-" + o["guid"]])          # opakování nezaloží druhou platbu

        self.assertEqual(self.product()["state"], "claimed")
        c = self.seen_by_customer(o["guid"])
        self.assertEqual((c["state"], c["order"]["paid"], c["order"]["onlinePaymentLink"]), ("waiting", False, s["url"]))
        self.assertEqual(self.mails(JANA), [])                                 # před zaplacením nic neodchází

        self.assertEqual(w.stripe.pay(s), 200)
        c = self.seen_by_customer(o["guid"])
        self.assertEqual((c["state"], c["test"], c["order"]["status"]["name"]), ("paid", True, "Vyřizuje se"))
        self.assertEqual(self.product()["state"], "sold")
        raw = json.dumps(c, ensure_ascii=False)                                # guid stojí v adrese, za ní osobní údaje nejsou
        for private in ("Nováková", JANA, "601234", "Zvoňte", "billingAddress"):
            self.assertNotIn(private, raw)

        m, = self.mails(JANA)
        self.assertEqual((m["Subject"], m["From"], m["Reply-To"]),
                         ("Potvrzení objednávky " + o["code"], "Truhlářství Habr <obchod@example.com>", "dilna@example.com"))
        t = text(m)
        for want in ("Ořechová polička: 2 390 Kč", "Zásilkovna na výdejní místo: 89 Kč", "Zaplaceno celkem: 2 479 Kč",
                     "Z-BOX Praha, Moravská 12, 120 00 Praha", "+420 601 234 567", "do 14 dnů od převzetí",
                     "%s/odstoupeni-od-smlouvy?contract=%s" % (w.url, o["code"]), "IČO", "zkušebním režimu"):
            self.assertIn(want, t)
        self.assertIn("reklamac", files(m)["obchodni-podminky.txt"].lower())
        self.assertIn("Ořechová polička", text(m, "html"))
        m, = self.mails(SELLER)
        self.assertIn("Zkušební objednávka", m["Subject"])
        self.assertIn("https://editor.example.com/_objednavky?code=" + o["code"], text(m))
        self.assertEqual(w.packeta.packets, {})                                # zkušební platba zásilku nezaloží

    def test_pickup_point_in_a_store(self):
        """Mapa vrací jméno obchodu zvlášť od názvu místa, zákazník potřebuje obojí."""
        store = {"branchId": "2317", "name": "Golčův Jeníkov, Jiráskova 183", "place": "Rybářské potřeby", "street": "Jiráskova 183",
                 "city": "Golčův Jeníkov", "zipCode": "582 82", "countryCode": "CZ", "carrierId": None}
        code = self.w.paid_order(shippingDetails=store)
        where = "Rybářské potřeby, Golčův Jeníkov, Jiráskova 183, 582 82 Golčův Jeníkov"
        self.assertIn(where + ".", text(self.mails(JANA)[0]))
        d = self.detail(code)
        self.assertEqual(d["place"].replace(NBSP, " "), where)
        self.assertEqual(self.seen_by_customer(d["order"]["guid"])["order"]["shippingDetails"],
                         {"name": store["name"], "place": store["place"]})

    def test_document_has_shoptet_shape(self):
        code = self.w.paid_order(billingAddress=dict(World.ADDRESS, company="Novák s.r.o.", companyId="27082440",
                                                     vatId="cz 27082440"))
        d = self.detail(code)
        o = d["order"]
        self.assertEqual(set(o), ORDER_KEYS)
        self.assertEqual((o["status"], o["paid"], o["billingMethod"], o["paymentMethod"], o["shipping"]),
                         ({"id": -2, "name": "Vyřizuje se"}, True, {"id": 4, "name": "Kartou"},
                          {"guid": "stripe", "name": "Platba online"},
                          {"guid": "zasilkovna-vydejni-misto", "name": "Zásilkovna na výdejní místo"}))
        self.assertEqual(o["price"], {"vat": "0.00", "toPay": "2479.00", "currencyCode": "CZK", "withoutVat": "2479.00",
                                      "withVat": "2479.00"})
        self.assertEqual(o["billingAddress"], {
            "company": "Novák s.r.o.", "fullName": "Jana Nováková", "street": "Moravská", "houseNumber": "12", "city": "Praha",
            "zip": "12000", "countryCode": "CZ", "companyId": "27082440", "vatId": "CZ27082440"})
        self.assertEqual((o["addressesEqual"], o["deliveryAddress"]), (True, None))
        self.assertEqual(o["shippingDetails"], {
            "branchId": "95", "name": "Z-BOX Praha, Moravská 12", "place": "Z-BOX", "street": "Moravská 12", "city": "Praha",
            "zipCode": "12000", "countryCode": "CZ", "carrierId": None, "shippingCompanyCode": "zasilkovna"})
        self.assertEqual([(i["itemType"], i["code"], i["amount"], i["amountUnit"], i["itemPrice"]["withVat"]) for i in o["items"]],
                         [("product", PIECE, "1.000", "ks", "2390.00"), ("shipping", "zasilkovna-vydejni-misto", "1.000", None, "89.00"),
                          ("billing", "stripe", "1.000", None, "0.00")])
        self.assertRegex(o["creationTime"], r"^20\d\d-\d\d-\d\dT\d\d:\d\d:\d\d[+-]\d{4}$")
        t, = o["paymentTransactions"]
        self.assertEqual((t["transactionId"], t["price"], t["status"]), ("pi_test_1", "2479.00", "OK"))
        self.assertEqual((d["payment"]["gateway"], d["payment"]["url"]),
                         ("Stripe", "https://dashboard.stripe.com/test/payments/pi_test_1"))

    def test_form_errors_come_together_and_nothing_is_created(self):
        w = self.w
        empty = w.order(email="", phone="", billingAddress={}, shippingDetails=None)
        self.refused(empty, 422, "invalid-request-data", email="missing", phone="missing", shippingDetails="missing", **{
            "billingAddress." + k: "missing" for k in ("fullName", "streetWithNr", "city", "zip")})
        bad = w.order(email="jana@", phone="12", billingAddress=dict(World.ADDRESS, fullName="Jana", streetWithNr="Moravská",
                                                                     zip="120", companyId="12345678", vatId="1"))
        self.refused(bad, 422, "invalid-request-data", email="invalid", phone="invalid", **{
            "billingAddress.fullName": "invalid", "billingAddress.streetWithNr": "invalid", "billingAddress.zip": "invalid",
            "billingAddress.company": "missing", "billingAddress.companyId": "invalid", "billingAddress.vatId": "invalid"})
        r = w.order(shippingGuid="zasilkovna-na-adresu", to_pay="2519.00", addressesEqual=False, deliveryAddress={"fullName": "Petr"})
        self.refused(r, 422, "invalid-request-data", **{
            "deliveryAddress.fullName": "invalid", "deliveryAddress.streetWithNr": "missing", "deliveryAddress.city": "missing",
            "deliveryAddress.zip": "missing"})
        self.refused(w.order(termsAgreed=False), 422, "invalid-request-data", termsAgreed="missing")
        self.refused(w.api("orders", "text"), 422, "invalid-request-data")
        self.assertEqual((w.stripe.requests, w.db("SELECT * FROM orders"), self.product()["state"]), ([], [], "free"))

    def test_accepted_ways_of_writing(self):
        for i, (change, want) in enumerate((
                ({"phone": "00420 601/234-567"}, {"phone": "+420601234567"}),
                ({"phone": "+421 905 123 456"}, {"phone": "+421905123456"}),
                ({"billingAddress": dict(World.ADDRESS, streetWithNr="17. listopadu 1096/12a", zip="12000", company="A & B",
                                         companyId="6947")}, None),
                ({"billingAddress": dict(World.ADDRESS, streetWithNr="Náměstí Míru, 5", company="A & B", companyId="006947")},
                 {"street": "Náměstí Míru", "houseNumber": "5", "companyId": "00006947"}))):
            with self.subTest(change=change):
                r = self.w.order(replaces=guid if i else "", **change)
                if want is None:                    # IČO má šest až osm číslic
                    self.refused(r, 422, "invalid-request-data", **{"billingAddress.companyId": "invalid"})
                    continue
                self.assertEqual(r.status, 201, r)
                guid = r.data["order"]["guid"]
                o = self.detail(r.data["order"]["code"])["order"]
                self.assertEqual({k: o.get(k, o["billingAddress"].get(k)) for k in want}, want)

    def test_price_change_is_shown_not_charged(self):
        r = self.w.order(to_pay="2379.00")
        self.assertEqual(self.refused(r, 409, "price-changed"), {"price": "2390.00", "shippingPrice": "89.00"})
        self.refused(self.w.order(price={"toPay": 2479}), 409, "price-changed")            # číslo místo textu částka není
        self.assertEqual(self.w.stripe.requests, [])

    def test_only_what_the_site_offers(self):
        w = self.w
        for code in (ASK, "renovovana-komoda-po-babicce", "neexistuje", "../objednavka", ""):
            self.assertEqual(self.product(code)["state"], "unavailable")
            self.refused(w.order(code), 409, "product-not-for-sale")
        self.assertEqual([m["guid"] for m in self.product(HEAVY)["shippingMethods"]], ["osobni-odber", "dovoz-dilnou"])
        self.refused(w.order(HEAVY, "48989.00"), 422, "shipping-not-available")              # bez hmotnosti dopravce ne
        self.refused(w.order(shippingGuid="neni"), 422, "shipping-not-available")

    def test_pickup_point_is_checked_before_payment(self):
        w = self.w
        w.packeta.valid = False
        self.refused(w.order(), 422, "pickup-point-not-available")
        self.assertEqual(w.packeta.checked, [{"apiKey": "0123456789abcdef", "point": {"id": "95"},
                                              "options": {"weight": 3.2, "length": 66, "width": 26, "depth": 24}}])
        self.refused(w.order(shippingDetails=BRANCH_EXTERNAL), 422, "pickup-point-not-available")
        self.assertEqual(w.packeta.checked[1]["point"], {"carrierId": "106", "carrierPickupPointId": "B-1234"})
        w.write_config(zasilkovna=dict(w.config["zasilkovna"], validateApi="http://127.0.0.1:9/nikdo"))
        self.assertEqual(w.order().status, 201)                                # kontrola neběží: objednávku nezdrží

    def test_customer_who_returns_and_changes_order(self):
        w = self.w
        first = w.order().data["order"]
        r = w.order(email="petr@example.com")
        until = self.refused(r, 409, "product-claimed")["claimedUntil"]
        self.assertEqual(until, self.product()["claimedUntil"])
        r = w.order(replaces=first["guid"], shippingGuid="osobni-odber", to_pay="2390.00", shippingDetails=None)
        self.assertEqual(r.status, 201, r)
        self.assertEqual([s["status"] for s in w.stripe.sessions.values()], ["expired", "open"])
        self.assertEqual(self.seen_by_customer(first["guid"])["state"], "canceled")
        self.assertEqual(self.history(first["code"])[-1], "Zákazník se vrátil a objednávku změnil.")
        self.assertEqual(w.stripe.last()["amount_total"], 239000)
        # druhou mezitím zaplatil v jiné záložce
        second = r.data["order"]["guid"]
        w.stripe.pay(w.stripe.last(), notify=False)
        self.assertEqual(self.refused(w.order(replaces=second), 409, "order-already-paid"), {"guid": second})
        self.assertEqual(self.seen_by_customer(second)["state"], "paid")
        self.refused(w.order(email="petr@example.com"), 409, "product-sold")

    def test_unpaid_order_returns_piece_to_sale(self):
        w = self.w
        o = w.order().data["order"]
        self.assertEqual(w.stripe.expire(w.stripe.last()), 200)
        self.assertEqual((self.product()["state"], self.seen_by_customer(o["guid"])["state"]), ("free", "canceled"))
        self.assertEqual(self.history(o["code"]), ["Zákazník odeslal objednávku.", "Objednávka zůstala nezaplacená, kus je zpátky v prodeji."])
        self.assertEqual(self.mails(JANA) + self.mails(SELLER), [])

    def test_no_notification_from_gateway(self):
        w = self.w
        o = w.order().data["order"]                 # zaplatil, ale oznámení nedorazilo: stránka se brány zeptá sama
        w.stripe.pay(w.stripe.last(), notify=False)
        self.assertEqual(self.seen_by_customer(o["guid"])["state"], "paid")
        self.assertEqual(len(self.mails(JANA)), 1)
        self.w.reset()
        o = w.order().data["order"]                 # zaplatil a stránku zavřel: zjistí to úklid
        w.stripe.pay(w.stripe.last(), notify=False)
        w.later(45 * 60)
        self.assertEqual(self.detail(o["code"])["order"]["status"]["id"], -2)
        self.w.reset()
        o = w.order().data["order"]                 # nezaplatil a oznámení o propadnutí nedorazilo
        w.later(45 * 60)
        self.assertEqual((self.detail(o["code"])["order"]["status"]["id"], self.product()["state"]), (-4, "free"))

    def test_gateway_down(self):
        w = self.w
        w.stripe.down = True
        self.refused(w.order(), 502, "payment-gateway-unavailable")
        self.assertEqual(self.product()["state"], "free")
        code = w.db("SELECT code FROM orders")[0]["code"]
        self.assertEqual(self.history(code)[-1], "Platbu se nepodařilo založit: Stripe vrátil 500: výpadek")
        w.stripe.down = False
        # druhý web na témže účtu brány má stejnou číselnou řadu, jeho zaplacená platba sem nepatří
        self.assertEqual(w.stripe.event("checkout.session.completed", {
            "id": "cs_test_jiny_web", "client_reference_id": code, "status": "complete", "payment_status": "paid",
            "amount_total": 247900, "currency": "czk", "payment_intent": "pi_test_jiny_web"}), 200)
        self.assertEqual(w.db("SELECT statusId, paid FROM orders"), [{"statusId": -4, "paid": 0}])
        self.assertEqual((self.product()["state"], self.mails(JANA), self.mails(SELLER)), ("free", [], []))
        self.assertEqual(w.order().status, 201)
        w.stripe.down = True                        # rezervace propadla, ale brána nepotvrdí, že je platba zavřená
        w.db("UPDATE claims SET until = 1")
        self.refused(w.order(email="petr@example.com"), 409, "product-claimed")
        self.assertEqual(w.db("SELECT COUNT(*) n FROM claims"), [{"n": 1}])

    def test_order_page_in_subfolder(self):
        w = self.w
        web = w.www / "prodej" / "web.php"
        was = web.read_text(encoding="utf-8")
        self.addCleanup(web.write_text, was, encoding="utf-8", newline="")
        self.addCleanup(shutil.rmtree, w.www / "obchod", True)
        (w.www / "obchod").mkdir()
        shutil.copy(w.www / "objednavka.html", w.www / "obchod")
        now = was.replace("'order' => 'objednavka.html'", "'order' => 'obchod/objednavka.html'")
        self.assertNotEqual(now, was)
        web.write_text(now, encoding="utf-8", newline="")
        o = w.order().data["order"]
        self.assertEqual(w.stripe.last()["_params"]["cancel_url"], "%s/obchod/objednavka?order=%s" % (w.url, o["guid"]))

    def test_notification_is_verified_and_counted_once(self):
        w = self.w
        o = w.order().data["order"]
        s = w.stripe.last()
        s.update(status="complete", payment_status="paid", payment_intent="pi_test_1")
        done = "checkout.session.completed"
        w.stripe.sessions = {}                      # brána stav nepotvrdí, platí jen to, co nese oznámení
        self.assertEqual(w.stripe.event(done, s, secret="cizi-podpis"), 400)
        self.assertEqual(w.stripe.event(done, s, at=time.time() - 3600), 400)               # zachycené a poslané později
        for h in ({}, {"Stripe-Signature": "nesmysl"}, {"Stripe-Signature": "t=1,v1="}):
            self.assertEqual(w.http("POST", "/prodej/oznameni.php?gateway=stripe", b"{}", h)[0], 400)
        self.assertEqual(w.db("SELECT paid FROM orders"), [{"paid": 0}])
        self.assertEqual(w.stripe.event("customer.created", {"id": "cus_1"}), 200)          # cizí události brána nemá opakovat
        self.assertEqual(w.stripe.event(done, dict(s, id="cs_test_jiny", client_reference_id="jiny-obchod")), 200)
        self.assertEqual(w.db("SELECT paid FROM orders"), [{"paid": 0}])
        for eid in ("evt_a", "evt_a", "evt_b"):
            self.assertEqual(w.stripe.event(done, s, eid=eid), 200)
        self.assertEqual(w.stripe.event("checkout.session.expired", dict(s, status="expired", payment_status="unpaid")), 200)
        self.assertEqual(self.detail(o["code"])["order"]["paid"], True)        # pozdní propadnutí zaplacenou nezruší
        self.assertEqual((len(self.mails(JANA)), len(self.mails(SELLER))), (1, 1))
        self.assertEqual(self.history(o["code"]).count("Zaplaceno 2 479 Kč ve zkušebním režimu."), 1)

    def test_bank_transfer_arrives_later(self):
        w = self.w
        for kind, want, state in (("succeeded", "paid", "sold"), ("failed", "canceled", "free")):
            with self.subTest(kind=kind):
                w.reset()
                o = w.order().data["order"]
                s = w.stripe.last()
                s.update(status="complete", payment_intent="pi_test_1")
                self.assertEqual(w.stripe.event("checkout.session.completed", s), 200)
                w.later(3 * 86400)                  # kus drží, dokud brána neřekne výsledek
                self.assertEqual((self.seen_by_customer(o["guid"])["state"], self.product()["state"]), ("waiting", "claimed"))
                self.assertIsNone(self.seen_by_customer(o["guid"])["order"]["onlinePaymentLink"])
                if kind == "succeeded":
                    s["payment_status"] = "paid"
                self.assertEqual(w.stripe.event("checkout.session.async_payment_" + kind, s), 200)
                self.assertEqual((self.seen_by_customer(o["guid"])["state"], self.product()["state"]), (want, state))

    def test_paid_after_piece_went_to_someone_else(self):
        w = self.w
        first = w.order().data["order"]
        a = w.stripe.last()
        w.stripe.expire(a)
        second = w.paid_order(email="petr@example.com")
        self.assertEqual(w.stripe.pay(a), 200)
        d = self.detail(first["code"])
        self.assertEqual((d["next"]["step"], d["order"]["paid"], d["next"]["options"]["release"]), ("problem", True, False))
        self.assertIn("Vraťte zákazníkovi platbu", d["next"]["reason"])
        self.assertEqual(self.mails(JANA), [])                                 # potvrdit objednávku, kterou nejde splnit, nejde
        self.assertIn("Pozor".upper(), text(self.mails(SELLER)[-1]))
        self.assertEqual(self.detail(second)["next"]["step"], "send")
        self.assertEqual(w.stripe.refund(a, 247900), 200)
        d = self.detail(first["code"])
        self.assertEqual((d["order"]["status"]["id"], d["next"]["step"], d["refunded"]), (-4, None, "2479.00"))

    def test_wrong_amount_waits_for_seller(self):
        w = self.w
        code = w.order().data["order"]["code"]
        s = w.stripe.last()
        s.update(status="complete", payment_status="paid", payment_intent="pi_test_1", amount_total=100)
        w.stripe.event("checkout.session.completed", s)
        d = self.detail(code)
        self.assertIn("Zaplacená částka 1 Kč nesedí", d["next"]["reason"].replace(NBSP, " "))
        self.assertEqual(self.mails(JANA), [])
        r = w.admin("problem", {}, code=code)
        self.assertEqual((r.status, r.data["next"]["step"]), (200, "send"))
        self.assertEqual(len(self.mails(JANA)), 1)                             # objednávka platí, potvrzení mu patří
        self.refused(w.admin("problem", {}, code=code), 409, "record-already-changed")

    def test_two_customers_at_once(self):
        a, b = self.w, self.w.twin()
        self.addCleanup(b.proc.wait)
        self.addCleanup(b.proc.kill)
        for _ in range(4):
            a.tick()
            b.tick()
            a.db("DELETE FROM orders")
            a.db("DELETE FROM attempts")
            start, out = threading.Barrier(2), []

            def buy(w, who):
                start.wait()
                out.append(w.order(email=who + "@example.com"))
            both = [threading.Thread(target=buy, args=x) for x in ((a, "jana"), (b, "petr"))]
            for t in both:
                t.start()
            for t in both:
                t.join()
            self.assertEqual(sorted(r.status for r in out), [201, 409], out)
            self.assertEqual([r.error for r in out if r.status == 409], ["product-claimed"])
            self.assertEqual(a.db("SELECT COUNT(*) n FROM claims"), [{"n": 1}])

    def test_limits_and_foreign_pages(self):
        w = self.w
        guid = ""
        for _ in range(6):
            r = w.order(replaces=guid)
            self.assertEqual(r.status, 201, r)
            guid = r.data["order"]["guid"]
        self.refused(w.order(replaces=guid), 429, "too-many-requests")
        self.assertNotIn("127.0.0.1", str(w.db("SELECT * FROM attempts")))     # adresa návštěvníka se neukládá
        w.later(3600)
        self.assertEqual(w.order(replaces=guid).status, 201)
        r = w.api("orders", {}, headers={"Sec-Fetch-Site": "cross-site"})
        self.refused(r, 403, "cross-site-request")
        self.refused(w.api("neni"), 404, "invalid-url")
        self.refused(w.api("order", guid="neni"), 404, "order-not-found")

    def test_personal_data_are_deleted_in_time(self):
        w = self.w
        w.order()
        w.stripe.expire(w.stripe.last())
        paid = w.paid_order()
        w.api("withdrawals", {"fullName": "Jana Nováková", "contract": paid, "email": JANA})
        w.later(31 * 86400)                         # nezaplacená za 30 dní, zaplacená a odstoupení až po čtyřech letech
        self.assertEqual([o["code"] for o in w.db("SELECT code FROM orders")], [paid])
        w.later(4 * 366 * 86400)
        for table in ("orders", "orderItems", "payments", "history", "claims", "withdrawals", "jobs", "attempts"):
            self.assertEqual(w.db("SELECT * FROM " + table), [], table)


class ShipmentTest(ShopCase):
    """Ostrý režim brány: po zaplacení se zakládá zásilka."""
    options = {"live": True}

    def test_shipment_label_and_message_to_customer(self):
        w = self.w
        code = w.paid_order()
        w.tick()
        self.assertEqual(w.packeta.packets, {"1000000001": {
            "number": code, "name": "Jana", "surname": "Nováková", "email": JANA, "phone": "+420601234567", "addressId": "95",
            "value": "2390", "currency": "CZK", "weight": "3.2", "size": {"length": "660", "width": "260", "height": "240"},
            "eshop": "habr"}})
        d = self.detail(code)
        self.assertEqual((d["test"], d["next"]["step"], d["shipment"]["trackingNumber"], d["next"]["options"]["label"]),
                         (False, "shipment-created", "Z 100 0000 001", True))
        s, = d["shipments"]
        self.assertEqual((s["status"], s["orderCode"], s["packages"]),
                         ("created", code, [{"weight": "3.200", "width": 26, "height": 24, "depth": 66,
                                             "trackingNumber": "Z 100 0000 001", "trackingUrl": "https://tracking.packeta.com/cs/?id=1000000001"}]))
        self.assertEqual(w.admin("label", code=code), PDF)
        self.assertIn("Vytiskněte štítek", text(self.mails(SELLER)[0]))
        self.assertNotIn("zkušebním", text(self.mails(JANA)[0]))
        r = w.admin("status", {"statusId": 2}, code=code)
        self.assertEqual((r.status, r.data["order"]["status"]["name"], r.data["next"]["step"]), (200, "Odeslána", None))
        m = self.mails(JANA)[-1]
        self.assertIn("je na cestě", m["Subject"])
        self.assertIn("Sledovat zásilku Z 100 0000 001: https://tracking.packeta.com/cs/?id=1000000001", text(m))
        self.assertEqual(self.detail(code)["order"]["notes"]["trackingNumber"], "Z 100 0000 001")

    def test_home_delivery_and_foreign_pickup_point(self):
        w = self.w
        w.paid_order(shippingGuid="zasilkovna-na-adresu", to_pay="2519.00", shippingDetails=None, addressesEqual=False,
                     deliveryAddress={"fullName": "Petr z Lípy", "company": "Dílna & syn", "streetWithNr": "Dlouhá 5/7",
                                      "city": "Brno", "zip": "602 00"})
        w.tick()
        a = w.packeta.packets["1000000001"]
        self.assertEqual({k: a.get(k) for k in ("addressId", "name", "surname", "company", "street", "houseNumber", "city", "zip")},
                         {"addressId": "106", "name": "Petr z", "surname": "Lípy", "company": "Dílna & syn", "street": "Dlouhá",
                          "houseNumber": "5/7", "city": "Brno", "zip": "60200"})
        w.reset()
        w.paid_order(shippingDetails=BRANCH_EXTERNAL)
        w.tick()
        a = w.packeta.packets["1000000001"]
        self.assertEqual((a["addressId"], a["carrierPickupPoint"], "street" in a), ("106", "B-1234", False))

    def test_carrier_refuses_and_seller_corrects_phone(self):
        w = self.w
        w.packeta.mode = "fault"
        code = w.paid_order()
        w.tick()
        d = self.detail(code)
        self.assertEqual((d["next"]["step"], d["next"]["options"]["create"]), ("shipment-failed", True))
        self.assertEqual(d["next"]["reason"], "Zásilkovna hlásí chybu v údaji telefon: Telefon není platný.")
        self.assertIn("Zásilku se nepodařilo založit", text(self.mails(SELLER)[0]))
        w.packeta.mode = None
        w.later(86400)
        self.assertEqual(w.packeta.packets, {})                                # odmítnutou zásilku sám neopakuje
        head = {"email": JANA, "phone": "602 000 000", "billingAddress": World.ADDRESS, "addressesEqual": True}
        self.assertEqual(w.admin("head", head, code=code).status, 200)
        r = w.admin("shipment", {"action": "create"}, code=code)
        self.assertEqual((r.status, r.data["next"]["step"]), (200, "shipment-created"))
        self.assertEqual(w.packeta.packets["1000000001"]["phone"], "+420602000000")
        self.assertEqual(self.history(code)[-2:], ["Upravené údaje zákazníka: telefon.", "Zásilka Z 100 0000 001 je založená."])

    def test_carrier_goes_silent_and_shipment_is_not_doubled(self):
        w = self.w
        w.packeta.mode = "drop"                     # zásilku založil, odpověď nedorazila
        code = w.paid_order()
        w.tick()
        w.packeta.mode = None
        d = self.detail(code)
        self.assertEqual((d["next"]["step"], d["shipment"]["status"]), ("shipment-unsure", "requested"))
        w.later(2 * 86400)
        self.assertEqual(len(w.packeta.packets), 1)
        self.refused(w.admin("shipment", {"action": "link", "trackingNumber": "Z 12"}, code=code), 422, "invalid-tracking-number")
        r = w.admin("shipment", {"action": "link", "trackingNumber": "z1000000001"}, code=code)
        self.assertEqual((r.status, r.data["shipment"]["status"], r.data["shipment"]["trackingNumber"]),
                         (200, "created", "Z 100 0000 001"))
        w.tick()
        self.assertEqual(len(w.packeta.packets), 1)
        self.assertEqual(w.admin("label", code=code), PDF)

    def test_interrupted_job(self):
        w = self.w
        w.packeta.mode = "fault"
        code = w.paid_order()
        w.tick()
        w.packeta.mode = None
        w.db("UPDATE jobs SET status = 'running', next = 1")                   # proces skončil uprostřed práce
        w.db("UPDATE shipments SET status = 'requested', error = NULL")
        w.tick()
        self.assertEqual((self.detail(code)["next"]["step"], w.packeta.packets), ("shipment-unsure", {}))
        self.assertEqual(len(self.mails(JANA)), 2)                             # e-mail se radši zopakuje

    def test_cancel_and_create_again(self):
        w = self.w
        code = w.paid_order()
        w.tick()
        r = w.admin("shipment", {"action": "cancel"}, code=code)
        self.assertEqual((r.status, r.data["next"]["step"], r.data["shipment"], w.packeta.cancelled), (200, "send", None, ["1000000001"]))
        self.refused(w.admin("label", code=code), 409, "shipment-not-created")
        self.refused(w.admin("shipment", {"action": "cancel"}, code=code), 409, "record-already-changed")
        r = w.admin("shipment", {"action": "create"}, code=code)
        self.assertEqual((r.data["shipment"]["trackingNumber"], [s["status"] for s in r.data["shipments"]]),
                         ("Z 100 0000 002", ["canceled", "created"]))
        self.refused(w.admin("shipment", {"action": "create"}, code=code), 409, "record-already-changed")

    def test_wrong_carrier_password_shows_reason_to_seller_only(self):
        w = self.w
        w.write_config(zasilkovna=dict(w.config["zasilkovna"], apiPassword="spatne"))
        code = w.paid_order()
        w.tick()
        self.assertIn("nesedí API heslo", self.detail(code)["next"]["reason"])
        self.assertNotIn("spatne", json.dumps(self.detail(code)))

    def test_refund(self):
        w = self.w
        code = w.paid_order()
        s = w.stripe.last()
        w.stripe.refund(s, 50000)
        d = self.detail(code)
        self.assertEqual((d["refunded"], d["order"]["status"]["id"], d["next"]["options"]["release"]), ("500.00", -2, False))
        w.stripe.refund(s, 247900)
        d = self.detail(code)
        self.assertEqual((d["refunded"], d["order"]["status"]["id"], d["order"]["paid"], d["next"]["options"]["release"]),
                         ("2479.00", -4, True, True))
        self.assertEqual(self.history(code)[-2:], ["Zákazníkovi se vrátilo 500 Kč.", "Zákazníkovi se vrátilo 2 479 Kč."])
        self.assertEqual(self.product()["state"], "sold")                      # do prodeje kus vrátí až prodejce
        self.assertEqual(w.admin("release", {}, code=code).status, 200)
        self.assertEqual(self.product()["state"], "free")

    def test_withdrawal_stops_shipment_and_refund_closes_it(self):
        w = self.w
        w.packeta.mode = "fault"
        code = w.paid_order()
        w.tick()
        w.packeta.mode = None
        self.assertEqual(w.api("withdrawals", {"fullName": "Jana Nováková", "contract": code, "email": JANA}).status, 201)
        d = self.detail(code)
        self.assertEqual((d["next"]["step"], d["next"]["options"]["create"]), ("withdrawal", True))
        w.admin("shipment", {"action": "create"}, code=code)
        self.assertEqual(w.packeta.packets, {})                                # zboží, které zákazník nechce, neposílat
        w.stripe.refund(w.stripe.last(), 239000)                               # doprava se u dražší volby celá nevrací
        d = self.detail(code)
        self.assertEqual((d["order"]["status"]["id"], d["next"]["step"]), (-4, None))
        self.assertIsNotNone(d["withdrawals"][0]["closedTime"])

    def test_pickup_and_own_delivery(self):
        w = self.w
        code = w.paid_order(HEAVY, "48900.00", shippingGuid="osobni-odber", shippingDetails=None)
        self.assertIn("Připravíme ji k vyzvednutí na adrese Ukázková 12, 100 00 Praha", text(self.mails(JANA)[0]))
        d = self.detail(code)
        self.assertEqual((d["next"]["step"], [s["name"] for s in d["next"]["options"]["statuses"]]),
                         ("prepare", ["Připravena k vyzvednutí", "Vyřízena"]))
        self.refused(w.admin("status", {"statusId": 2}, code=code), 409, "record-already-changed")
        self.assertEqual(w.admin("status", {"statusId": 1}, code=code).data["next"]["step"], "hand-over")
        self.assertIn("připravená k vyzvednutí", self.mails(JANA)[-1]["Subject"])
        self.assertIsNone(w.admin("status", {"statusId": -3}, code=code).data["next"]["step"])
        w.admin("status", {"statusId": 1}, code=code)                          # vrácení o krok zpátky zákazníkovi nepíše
        self.assertEqual(len(self.mails(JANA)), 2)
        w.reset()
        code = w.paid_order(HEAVY, "50800.00", shippingGuid="dovoz-dilnou", shippingDetails=None)
        self.assertIn("Přivezeme ji na adresu Moravská 12, 120 00 Praha", text(self.mails(JANA)[0]))
        d = self.detail(code)
        self.assertEqual((d["next"]["step"], d["next"]["options"]["statuses"]), ("deliver", [{"id": -3, "name": "Vyřízena"}]))
        self.assertEqual(w.packeta.packets, {})


class MailTest(ShopCase):
    def failed(self, code):
        return self.detail(code)["next"]

    def test_mail_is_retried_and_then_waits_for_seller(self):
        w = self.w
        w.smtp.refuse[JANA] = "450 zkuste to za chvíli"
        code = w.paid_order()
        self.assertEqual(self.mails(JANA), [])
        self.assertEqual(len(self.mails(SELLER)), 1)                           # jeden e-mail nezdrží druhý
        w.smtp.refuse.clear()
        w.later(61)
        self.assertEqual(len(self.mails(JANA)), 1)
        w.reset()
        w.smtp.refuse[JANA] = "450 zkuste to za chvíli"
        code = w.paid_order()
        for wait in (60, 300, 1800, 7200):
            self.assertNotEqual(self.failed(code)["step"], "mail")
            w.later(wait + 1)
        w.later(43201)
        n = self.failed(code)
        self.assertEqual(n["step"], "mail")
        self.assertIn("Potvrzení objednávky se nepodařilo odeslat. Poštovní server odmítl adresu " + JANA, n["reason"])
        w.later(10 * 86400)
        self.assertEqual(w.db("SELECT attempts FROM jobs WHERE kind = 'mail-confirmation'"), [{"attempts": 6}])

    def test_wrong_address_is_corrected_and_mail_sent_again(self):
        w = self.w
        w.smtp.refuse[JANA] = "550 takova adresa tu neni"
        code = w.paid_order()
        w.tick()
        self.assertEqual(self.failed(code)["step"], "mail")                    # trvalé odmítnutí se neopakuje
        head = {"email": "jana.novakova@example.com", "phone": "601 234 567", "billingAddress": World.ADDRESS, "addressesEqual": True}
        w.admin("head", head, code=code)
        r = w.admin("email", {"kind": "mail-confirmation"}, code=code)
        self.assertEqual(r.status, 200)
        self.assertEqual(len(self.mails("jana.novakova@example.com")), 1)
        self.assertEqual(self.failed(code)["step"], "send")
        self.refused(w.admin("email", {"kind": "mail-ready"}, code=code), 409, "record-already-changed")

    def test_mail_solved_another_way(self):
        w = self.w
        w.smtp.refuse[JANA] = "550 ne"
        code = w.paid_order()
        w.tick()
        r = w.admin("email", {"kind": "mail-confirmation", "resolved": True}, code=code)
        self.assertEqual((r.data["next"]["step"], r.data["emails"][0]["status"]), ("send", "resolved"))

    def test_broken_mail_settings(self):
        w = self.w
        w.write_config(mail=dict(w.config["mail"], password="tajne-a-spatne"))
        code = w.paid_order()
        w.tick()
        e = w.db("SELECT error FROM jobs WHERE kind = 'mail-confirmation'")[0]["error"]
        self.assertIn("odmítl AUTH PLAIN: 535", e)
        self.assertNotIn("tajne", e)
        w.write_config(mail=None)
        w.later(61)
        self.assertIn("Chybí nastavení pošty", " ".join(w.admin("orders").data["notices"]))
        w.write_config()                            # po opravě nastavení odejde samo
        w.later(301)
        self.assertEqual((len(self.mails(JANA)), len(self.mails(SELLER))), (1, 1))

    def test_seller_mailbox_problem_is_a_notice(self):
        w = self.w
        w.smtp.refuse[SELLER] = "550 schranka neexistuje"
        code = w.paid_order()
        w.tick()
        self.assertEqual(self.failed(code)["step"], "send")                    # zákazník o ničem neví, objednávka běží dál
        self.assertIn("k vám nechodí", " ".join(w.admin("orders").data["notices"]))


    def test_mail_goes_only_over_verified_encryption(self):
        if not shutil.which("openssl"):
            self.skipTest("bez openssl")
        w, host = self.w, "127.0.0.2"               # na vlastním počítači (127.0.0.1) se šifrovat nemusí
        cert, key = w.dir / "cert.pem", w.dir / "key.pem"
        subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "2", "-subj", "/CN=" + host,
                        "-addext", "subjectAltName=IP:" + host, "-keyout", str(key), "-out", str(cert)], check=True, capture_output=True)
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(cert, key)
        for name, port, kw in (("STARTTLS", 0, {}), ("AUTH LOGIN", 0, {"auth": "LOGIN"}), ("TLS od začátku", 465, {"first": True})):
            with self.subTest(name):
                w.reset()
                try:
                    smtp = FakeSmtp(host, port, context, **kw)
                except OSError:
                    self.skipTest("port %d nejde otevřít" % port)
                self.addCleanup(smtp.close)
                mail = dict(w.config["mail"], host=host, port=smtp.port)
                w.write_config(mail=mail)           # certifikát nikdo nezná: heslo ani dopis neodejde
                w.paid_order()
                w.tick()
                self.assertEqual((smtp.messages, [x for x in smtp.lines if x.startswith("AUTH")]), ([], []))
                self.assertIsNotNone(w.db("SELECT error FROM jobs WHERE kind = 'mail-confirmation'")[0]["error"])
                w.write_config(mail=mail, caFile=cert.as_posix())
                w.later(61)
                self.assertEqual(len(smtp.to(JANA)), 1)
                self.assertEqual(sum(x.startswith("AUTH") for x in smtp.lines), len(smtp.messages))


class WithdrawalTest(ShopCase):
    def send(self, **change):
        return self.w.api("withdrawals", dict({"fullName": "Jana Nováková", "contract": "Objednávka 1", "email": JANA}, **change))

    def test_confirmation_with_content_and_time(self):
        w = self.w
        code = w.paid_order()
        r = self.send(contract="Objednávka č. %s" % code)
        self.assertEqual(r.status, 201, r)
        self.assertEqual(set(r.data["withdrawal"]), {"creationTime", "fullName", "contract", "email"})
        self.assertEqual(self.send(contract="Objednávka č. %s" % code).status, 201)          # dvojklik
        self.assertEqual(len(w.db("SELECT * FROM withdrawals")), 1)
        m = self.mails(JANA)[-1]
        self.assertEqual(m["Subject"], "Potvrzení o odstoupení od smlouvy")
        t = text(m)
        sent = time.strptime(r.data["withdrawal"]["creationTime"][:19], "%Y-%m-%dT%H:%M:%S")
        self.assertIn("Odesláno: %d. %d. %d %02d:%02d" % (sent.tm_mday, sent.tm_mon, sent.tm_year, sent.tm_hour, sent.tm_min), t)
        for want in ("Oznamuji, že odstupuji od smlouvy: Objednávka č. " + code, "Jméno a příjmení: Jana Nováková", "do 14 dnů"):
            self.assertIn(want, t)
        self.assertIn("Patří k objednávce %s: Ořechová polička" % code, text(self.mails(SELLER)[-1]))
        d = self.detail(code)
        self.assertEqual((d["next"]["step"], d["next"]["options"]["release"]), ("withdrawal", True))
        r = w.admin("withdrawal", {"id": d["next"]["withdrawalId"]}, code=code)
        self.assertEqual((r.status, r.data["next"]["step"]), (200, "send"))

    def test_belongs_to_order_only_with_name_or_email(self):
        w = self.w
        code = w.paid_order()
        for change, mine in (({"email": "jina@example.com"}, True), ({"fullName": "Petr Dvořák", "email": JANA.upper()}, True),
                             ({"fullName": "Petr Dvořák", "email": "petr@example.com"}, False)):
            self.assertEqual(self.send(contract=code, **change).status, 201)
            self.assertEqual(w.db("SELECT orderId FROM withdrawals ORDER BY id DESC")[0]["orderId"] is not None, mine, change)
        w.db("DELETE FROM withdrawals WHERE orderId IS NOT NULL")
        d = w.admin("orders").data
        self.assertEqual([x["fullName"] for x in d["withdrawals"]], ["Petr Dvořák"])         # bez objednávky, ale nezapadne
        self.assertEqual(w.admin("count").data, {"count": 2})
        self.assertIn("nesedí s žádnou zaplacenou objednávkou", text(self.mails(SELLER)[-1]))
        self.assertEqual(w.admin("withdrawal", {"id": d["withdrawals"][0]["id"]}).status, 200)
        self.assertEqual(w.admin("count").data, {"count": 1})
        self.refused(w.admin("withdrawal", {"id": 999}), 404, "withdrawal-not-found")

    def test_form_without_javascript(self):
        w = self.w

        def post(**data):
            return w.http("POST", "/prodej/api.php?a=withdrawals", urllib.parse.urlencode(data).encode("utf-8"),
                          {"Content-Type": "application/x-www-form-urlencoded", "Sec-Fetch-Site": "same-origin"})
        st, _, to = post(fullName="Jana Nováková", contract="Polička z prosince", email=JANA, website="")
        self.assertEqual((st, to), (303, b"/odstoupeni-od-smlouvy#prijato"))
        self.assertEqual(len(self.mails(JANA)), 1)
        for bad in ({"fullName": "Jana"}, {"fullName": "Jana Nováková", "contract": "x", "email": JANA, "website": "http://spam"}):
            st, _, to = post(**bad)
            self.assertEqual((st, to), (303, b"/odstoupeni-od-smlouvy#nepodarilo"))
        self.assertEqual(len(w.db("SELECT * FROM withdrawals")), 1)

    def test_errors_and_limit(self):
        self.refused(self.w.api("withdrawals", {}), 422, "invalid-request-data", fullName="missing", contract="missing", email="missing")
        self.refused(self.send(email="jana"), 422, "invalid-request-data", email="invalid")
        for i in range(10):
            self.assertEqual(self.send(contract="Smlouva %d" % i).status, 201)
        self.refused(self.send(contract="Smlouva 11"), 429, "too-many-requests")

    def test_confirmation_that_did_not_arrive(self):
        w = self.w
        code = w.paid_order()
        w.smtp.refuse[JANA] = "550 plna schranka"
        self.send(contract=code)
        w.tick()
        self.assertIn("odmítl adresu", self.detail(code)["next"]["reason"])
        self.assertIn("Potvrzení mu ale nedošlo", text(self.mails(SELLER)[-1]))


class AdminTest(ShopCase):
    def test_only_with_token(self):
        w = self.w
        for token in ("", "spatny", TOKEN[:-1]):
            r = w.admin("orders", token=token)
            self.assertEqual((r.status, r.error, r.data), (403, "invalid-token", None))
        w.write_config(token="kratky")
        self.assertEqual(w.admin("orders", token="kratky").status, 403)        # krátký token by šel uhodnout
        w.write_config(token=None)
        self.assertEqual(w.admin("orders", token="").status, 403)

    def test_overview_search_and_pages(self):
        w = self.w
        w.order(email="nikdo@example.com")
        w.stripe.expire(w.stripe.last())
        first = w.paid_order(HEAVY, "48900.00", shippingGuid="osobni-odber", shippingDetails=None,
                             billingAddress=dict(World.ADDRESS, fullName="Šimon Říha", company="Říha a syn", companyId="25596641"))
        second = w.paid_order(notes={"customerRemark": "Prosím <b>zabalit</b>"})
        d = w.admin("orders", list="paid").data
        self.assertEqual((d["test"], d["counts"], d["withdrawals"]), (True, {"paid": 2, "unpaid": 1}, []))
        self.assertEqual([o["code"] for o in d["orders"]], [second, first])    # nejnovější nahoře
        self.assertEqual([o["code"] for o in d["todo"]], [first, second])      # k vyřízení nejstarší nahoře
        self.assertEqual(d["paginator"], {"totalCount": 2, "page": 1, "pageCount": 1, "itemsPerPage": 30})
        self.assertEqual({(p["code"], p["orderCode"]) for p in d["soldProducts"]}, {(HEAVY, first), (PIECE, second)})
        self.assertEqual(d["orders"][0]["remark"], "Prosím <b>zabalit</b>")
        self.assertEqual([o["email"] for o in w.admin("orders", list="unpaid").data["orders"]], ["nikdo@example.com"])
        self.assertEqual(w.admin("count").data, {"count": 2})
        for q, want in ((first, [first]), ("říha", [first]), ("Říha a", [first]), ("ořechová", [second, None]), ("601 234", [second, first, None]),
                        ("nikdo@", [None]), ("100%", []), ("_", [])):
            got = [o["code"] if o["paid"] else None for o in w.admin("orders", q=q).data["orders"]]
            self.assertEqual(sorted(got, key=str), sorted(want, key=str), q)
        self.assertEqual(w.admin("orders", page=9).data["orders"], [])

    def test_history_names_who_did_it(self):
        w = self.w
        code = w.paid_order()
        w.admin("status", {"statusId": 2, "suppressEmailSending": True}, code=code, who="Tereza Habrová")
        h = self.detail(code)["orderHistory"][0]
        self.assertEqual((h["text"], h["user"], h["system"]), ("Nový stav: Odeslána.", {"name": "Tereza Habrová"}, False))
        self.assertEqual(len(self.mails(JANA)), 1)                             # jen potvrzení, o odeslání prodejce psát nechtěl
        w.admin("status", {"statusId": -2}, code=code)
        self.assertEqual(self.history(code)[-1], "Vráceno do stavu Vyřizuje se.")

    def test_customer_data_and_note(self):
        w = self.w
        code = w.paid_order()
        good = {"email": JANA, "phone": "601 234 567", "billingAddress": World.ADDRESS, "addressesEqual": True}
        r = w.admin("head", dict(good, phone="1", billingAddress=dict(World.ADDRESS, zip="1")), code=code)
        self.assertEqual((r.status, r.message), (422, "Zkontrolujte prosím telefon, PSČ."))
        before = self.history(code)
        self.assertEqual(w.admin("head", good, code=code).status, 200)
        self.assertEqual(self.history(code), before)                           # beze změny se do historie nepíše
        r = w.admin("head", dict(good, billingAddress=dict(World.ADDRESS, city="Kladno")), code=code)
        self.assertEqual(r.data["order"]["billingAddress"]["city"], "Kladno")
        self.assertEqual(r.data["order"]["shippingDetails"]["branchId"], "95")
        r = w.admin("notes", {"eshopRemark": " Zavolat\r\nv pátek "}, code=code)
        self.assertEqual(r.data["order"]["notes"]["eshopRemark"], "Zavolat\nv pátek")
        self.assertIsNone(w.admin("notes", {"eshopRemark": ""}, code=code).data["order"]["notes"]["eshopRemark"])

    def test_test_order_and_unknown_things(self):
        w = self.w
        code = w.paid_order()
        r = w.admin("shipment", {"action": "create"}, code=code)
        self.assertEqual((r.status, r.error, r.message), (409, "test-order", "Zkušební objednávce se zásilka nezakládá."))
        self.refused(w.admin("shipment", {"action": "neco"}, code=code), 409, "test-order")
        self.refused(w.admin("order", code="20990001"), 404, "order-not-found")
        self.refused(w.admin("neni"), 404, "invalid-url")
        self.refused(w.admin("neni", {}), 404, "invalid-url")
        self.assertEqual(w.admin("release", {}, code=code).status, 200)        # po zkoušce jde kus vrátit do prodeje
        self.assertEqual(self.product()["state"], "free")
        self.refused(w.admin("release", {}, code=code), 409, "record-already-changed")


class SettingsTest(ShopCase):
    def test_missing_settings(self):
        w = self.w
        path = w.config_path.with_suffix(".zaloha")
        w.config_path.rename(path)
        r = w.api("product", code=PIECE)
        self.assertEqual((r.status, r.error, r.message), (503, "shop-not-configured", "shop-not-configured"))
        r = w.admin("orders")
        self.assertIn("Chybí nastavení prodeje", r.message)                    # podrobnost vidí jen správce
        self.assertNotIn("server.prodej.php", r.message)                       # cestu ani on, token ještě nikdo neověřil
        path.rename(w.config_path)
        w.write_config(database=(w.www / "prodej" / "evidence.sqlite").as_posix())
        r = w.admin("orders")
        self.assertEqual((r.status, r.message), (503, "Nastavení database musí být cesta k souboru mimo složku webu."))
        w.write_config(database=(w.dir / "neni" / "x.sqlite").as_posix())
        self.assertIn("Evidence objednávek nejde otevřít", w.admin("orders").message)
        w.write_config(stripe=dict(w.config["stripe"], secretKey=""))
        self.assertEqual(w.admin("orders").message, "V nastavení prodeje chybí stripe.secretKey.")
        self.refused(w.order(), 503, "shop-not-configured")
        # bez evidence neběží ani úklid po odpovědi, proto k ní má log dva řádky
        self.logged("Chybí nastavení prodeje .*server.prodej.php", "Chybí nastavení prodeje", "mimo složku webu", "mimo složku webu",
                    "nejde otevřít", "unable to open", "secretKey", "secretKey")

    @unittest.skipIf(os.name == "nt" or os.geteuid() == 0, "práva souboru nezastaví Windows ani roota")
    def test_unreadable_settings(self):
        self.w.config_path.chmod(0)
        r = self.w.admin("orders")
        self.w.config_path.chmod(0o600)
        self.assertEqual(r.status, 503, r)
        self.assertIn("nebo ho uživatel PHP nepřečte", r.message)
        self.logged("Chybí nastavení prodeje")

    def test_notices(self):
        w = self.w
        w.write_config(stripe=dict(w.config["stripe"], webhookSecret=""), mail=None, zasilkovna={"apiKey": "0123456789abcdef"})
        n = w.admin("orders").data["notices"]
        self.assertEqual(len(n), 3, n)
        w.write_config()
        self.assertEqual(w.admin("orders").data["notices"], [])
        w.order()
        guid = w.db("SELECT guid FROM orders")[0]["guid"]
        w.stripe.pay(w.stripe.last(), notify=False)
        self.seen_by_customer(guid)
        w.later(700)
        self.assertIn("webhook", " ".join(w.admin("orders").data["notices"]))

    def test_live_key_with_wrong_secret(self):
        w = self.w
        w.write_config(stripe=dict(w.config["stripe"], secretKey="klic_test_jiny"))
        self.refused(w.order(), 502, "payment-gateway-unavailable")
        self.assertIn("Invalid API Key", self.history(w.db("SELECT code FROM orders")[0]["code"])[-1])

    def test_settings_and_evidence_are_not_public(self):
        w = self.w
        for path in ("/prodej/web.php", "/prodej/lib/Orders.php", "/prodej/lib/boot.php"):
            st, _, raw = w.http("GET", path)
            self.assertEqual((st, raw), (200, b""), path)                      # PHP se provede a nic nevypíše
        for path in ("/server.prodej.php", "/../server.prodej.php", "/evidence/prodej.sqlite"):
            self.assertIn(w.http("GET", path)[0], (400, 404), path)
        self.assertFalse(str(w.db_path).startswith(str(w.www)))


class VatPayerTest(ShopCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        t = cls.w.web / "cms.toml"
        t.write_text(t.read_text(encoding="utf-8").replace('delivery = "doprava"\n', 'delivery = "doprava"\nvat = 21\n'),
                     encoding="utf-8", newline="")
        cls.w.add([{"id": "lavice", "nazev": "Lavice", "cena": "3200", "hmotnost": "7.5"}])       # i sestaví web
        cls.w.deploy()

    def test_python_and_php_offer_the_same_shipping(self):
        shop = S.load(self.w.web)
        items = {x["id"]: x for x in json.loads((self.w.web / "content/kusy.json").read_text(encoding="utf-8"))["polozky"]}
        methods = shop.shipping_methods(json.loads((self.w.web / "content/doprava.json").read_text(encoding="utf-8")))
        for iid, count in ((PIECE, 4), ("lavice", 3), (HEAVY, 2)):
            want = [(m["guid"], S.amount_text(shop.shipping_price(m))) for m in methods if shop.fits(m, items[iid])]
            self.assertEqual([(m["guid"], m["price"]) for m in self.product(iid)["shippingMethods"]], want, iid)
            self.assertEqual(len(want), count, iid)

    def test_vat_is_part_of_price(self):
        code = self.w.paid_order()
        o = self.detail(code)["order"]
        self.assertEqual((o["vatPayer"], o["price"]), (True, {"vat": "430.24", "toPay": "2479.00", "currencyCode": "CZK",
                                                              "withoutVat": "2048.76", "withVat": "2479.00"}))
        self.assertEqual(o["items"][0]["itemPrice"], {"withVat": "2390.00", "withoutVat": "1975.21", "vat": "414.79", "vatRate": "21.00"})
        t = text(self.mails(JANA)[0])
        self.assertIn("Základ daně: 2 048,76 Kč", t)
        self.assertIn("DPH 21 %: 430,24 Kč", t)


class EditorTest(ShopCase):
    """Přehled objednávek v editoru: server editoru je jediný, kdo zná token, a kusy přesouvá v datech webu."""

    @classmethod
    def setUpClass(cls):
        if not shutil.which("git"):
            raise unittest.SkipTest("bez gitu")
        super().setUpClass()
        import editor as E
        cls.addClassCleanup(mock.patch.object(E, "log").start() and mock.patch.stopall)
        cls.url = cls.w.editor()

    def call(self, path, data=None, url=None):
        url = url or self.url
        req = urllib.request.Request(url + path, headers={"X-KE": "1", "Origin": url},
                                     data=None if data is None else json.dumps(data).encode("utf-8"))
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                raw, st, ct = r.read(), r.status, r.headers.get_content_type()
        except urllib.error.HTTPError as e:
            with e:
                raw, st, ct = e.read(), e.code, e.headers.get_content_type()
        return st, json.loads(raw) if ct == "application/json" else raw if ct == "application/pdf" else raw.decode("utf-8")

    def states(self):
        d = json.loads((self.w.web / "content" / "kusy.json").read_text(encoding="utf-8"))
        return {x["id"]: x["stav"] for x in d["polozky"]}

    def test_order_from_overview_to_sent(self):
        code = self.w.paid_order()
        st, page = self.call("/_objednavky")
        self.assertEqual(st, 200)
        self.assertIn('<h1 class="k-h1">Objednávky</h1>', page)
        self.assertNotIn(TOKEN, page)
        self.assertIn('href="/_objednavky"', self.call("/")[1])
        self.assertEqual(self.call("/api/orders/count"), (200, {"count": 1}))
        st, d = self.call("/api/orders?list=paid")
        self.assertEqual((st, [o["code"] for o in d["orders"]]), (200, [code]))
        self.assertEqual([(p["code"], p["move"]) for p in d["soldProducts"]], [(PIECE, True)])
        self.assertEqual(self.call("/api/orders/detail?code=" + code)[1]["order"]["code"], code)
        st, d = self.call("/api/orders", {"op": "status", "code": code, "statusId": 2, "suppressEmailSending": True})
        self.assertEqual((st, d["ok"], d["order"]["order"]["status"]["id"]), (200, True, 2))
        st, d = self.call("/api/orders", {"op": "status", "code": code, "statusId": 1})
        self.assertEqual((st, d["error"]), (409, "Objednávka se mezitím změnila. Načtěte ji znovu."))
        self.assertEqual(self.call("/api/orders", {"op": "release", "code": code})[0], 400)  # uvolnění jde jen i s přesunem
        self.assertEqual(self.call("/api/orders/detail?code=20990001")[0], 404)

    def test_sold_piece_moves_and_returns(self):
        w = self.w
        code = w.paid_order()
        st, d = self.call("/api/orders/sold", {"products": [PIECE, "neni"]})
        self.assertEqual((st, d["moved"], self.states()[PIECE]), (200, [PIECE], "prodano"))
        page = (w.web / "www" / "kusy" / (PIECE + ".html")).read_text(encoding="utf-8")
        self.assertNotIn('data-prodej="product"', page)                        # stránka kusu už prodej nenabízí
        self.assertGreater(d["count"], 0)                                      # čeká na Publikovat
        self.assertEqual([p["move"] for p in self.call("/api/orders")[1]["soldProducts"]], [False])
        self.assertEqual(self.call("/api/orders/sold", {"products": [PIECE]})[1]["moved"], [])
        st, d = self.call("/api/orders/release", {"orders": [code]})
        self.assertEqual((st, d["moved"], "stuck" in d, self.states()[PIECE]), (200, [PIECE], False, "k-mani"))
        self.assertIn('data-prodej="product"', (w.web / "www" / "kusy" / (PIECE + ".html")).read_text(encoding="utf-8"))
        self.assertEqual(self.product()["state"], "free")

    def test_label_and_remote_error(self):
        w = self.w
        code = w.paid_order()
        self.assertEqual(self.call("/_objednavky/%s.pdf" % code)[0], 409)
        w.write_config(token="jiny-token-prodeje-0123456789abcdef0123")
        st, d = self.call("/api/orders")
        self.assertEqual(st, 502)
        self.assertIn("nesedí s tokenem", d["error"])

    def test_editor_without_token(self):
        w = self.w
        import editor as E
        app = E.App(w.web, check_drift=False)
        srv = app.bind(0)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(app.close)
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        url = "http://127.0.0.1:%d" % app.port
        self.assertIn("ještě není zapnutý", self.call("/_objednavky", url=url)[1])
        self.assertEqual(self.call("/api/orders", url=url)[0], 404)


class SiteTest(unittest.TestCase):
    """shop.py bez PHP: nastavení, bloky na stránkách a soubory PHP části."""

    def setUp(self):
        self.shop = S.load(EXAMPLE)
        self.item = {"id": "stolek", "stav": "k-mani", "nazev": "Stolek", "cena": "1290", "hmotnost": "4", "balik": "60 × 40.5 × 8",
                     "fotky": []}

    def config(self, **change):
        c = AD.read_config(EXAMPLE)
        c["shop"] = {k: v for k, v in dict(c["shop"], **change).items() if v is not None}
        return c

    def test_site_without_shop(self):
        c = AD.read_config(EXAMPLE)
        del c["shop"]
        self.assertIsNone(S.load(EXAMPLE, c))
        self.assertIsNone(S.client(AD.Site(EXAMPLE, c), TOKEN))
        self.assertIsNone(S.client(AD.Site(EXAMPLE), None))

    def test_numbers(self):
        self.assertEqual([S.minor(x) for x in ("2390", "129.5", "0", "", None)], [239000, 12950, 0, None, None])
        self.assertEqual([S.grams(x) for x in ("3.2", "0.005", "0", "")], [3200, 5, None, None])
        self.assertEqual(S.millimetres("62 × 22.5 × 20"), (620, 225, 200))
        self.assertEqual((S.amount_text(12905), S.weight_text(3200), S.weight_text(None)), ("129.05", "3.200", None))
        self.assertEqual((self.shop.money(239000), self.shop.money(12950)), ("2%s390%sKč" % (NBSP, NBSP), "129,50%sKč" % NBSP))
        for bad in (lambda: S.minor("2 390"), lambda: S.minor("1.999"), lambda: S.grams("tři"), lambda: S.millimetres("62 × 22")):
            with self.assertRaises(S.ShopError):
                bad()

    def test_settings_errors(self):
        for change, want in (({"cena": 1}, "neznámé klíče cena"), ({"collection": "neni"}, "není kolekce"), ({"state": "neni"}, "nemá stav"),
                             ({"sold": "k-mani"}, "stav pro prodané"), ({"price": "nazev"}, "pole nazev typu number"),
                             ({"size": "hmotnost"}, "typu size"), ({"currency": "USD"}, "měna"), ({"vat": "21"}, "sazba DPH"),
                             ({"path": "../jinam"}, "path"), ({"pages": {"kosik": "x"}}, "pages"), ({"delivery": "kusy"}, "nazev|zpusob")):
            with self.subTest(change=change), self.assertRaisesRegex(S.ShopError, want):
                S.load(EXAMPLE, self.config(**change))
        c = self.config()
        c["collections"]["doprava"]["fields"][1]["options"].append(["holub", "Holub"])
        with self.assertRaisesRegex(S.ShopError, "neznámý způsob dopravy 'holub'"):
            S.load(EXAMPLE, c)
        self.assertEqual([S.method(x) for x in ("osobni", "adresa", "zasilkovna", "zasilkovna-domu")],
                         [("personal", None), ("address", None), ("branch", "zasilkovna"), ("address", "zasilkovna")])

    def test_product_block(self):
        b = self.shop.product_block(dict(self.item, nazev="Stolek </script><b>"))
        self.assertEqual(b.count("</script>"), 1)                              # data nejdou ze skriptu ven
        d = json.loads(re.search(r">(\{.*\})</script>", b).group(1))
        self.assertEqual((d["name"], d["url"], d["images"]), ("Stolek </script><b>", "/kusy/stolek", []))
        self.assertEqual({k: d["variants"][0][k] for k in ("code", "price", "weight", "width", "height", "depth")},
                         {"code": "stolek", "price": "1290.00", "weight": "4.000", "width": "40.5", "height": "8.0", "depth": "60.0"})
        for change in ({"cena": ""}, {"cena": "0"}, {"stav": "prodano"}, {"smazano": "2026-12-01"}):
            self.assertEqual(self.shop.product_block(dict(self.item, **change)), "", change)
        with self.assertRaisesRegex(S.ShopError, "kus stolek"):
            self.shop.product_block(dict(self.item, cena="zdarma"))

    def test_shipping_methods(self):
        data = json.loads((EXAMPLE / "content" / "doprava.json").read_text(encoding="utf-8"))
        data["polozky"][1]["stav"] = "vypnuto"
        m = self.shop.shipping_methods(data)
        self.assertEqual([x["guid"] for x in m], ["zasilkovna-vydejni-misto", "osobni-odber", "dovoz-dilnou"])
        self.assertEqual((m[0]["shippingCompany"], m[0]["delivery"], m[0]["priceList"]["priceTiers"]), (
            {"code": "zasilkovna", "name": "Zásilkovna"}, "branch",
            [{"countryCode": "CZ", "currencyCode": "CZK", "weightUntil": "5.000", "price": "89.00", "includingVat": True, "vatRate": "0.00"}]))
        self.assertEqual([[self.shop.fits(x, dict(self.item, hmotnost=w)) for x in m] for w in ("5", "5.1", "")],
                         [[True, True, True], [False, True, True], [False, True, True]])

    def test_eshop_block_needs_seller(self):
        seller = {"contactInformation": {"eshopName": "Dílna", "email": "a@example.com", "phone": "+420123456789"},
                  "billingInformation": {"billingName": "Dílna", "company": {"companyId": ""}, "address": {
                      "streetAddress": "Ukázková 12", "city": "Praha", "zip": "10000"}}}
        with self.assertRaisesRegex(S.ShopError, "companyId"):
            self.shop.eshop_block([], seller)
        seller["billingInformation"]["company"]["companyId"] = "00006947"
        d = json.loads(re.search(r">(\{.*\})</script>", self.shop.eshop_block([], seller)).group(1))
        self.assertEqual((d["settings"], d["billingInformation"]["country"]), ({"vatPayer": False}, {"countryCode": "CZ"}))

    def test_php_files_follow_engine(self):
        tmp = Path(tempfile.mkdtemp(prefix="cms-prodej-"))
        self.addCleanup(shutil.rmtree, tmp, True)
        shop = S.Shop(tmp, self.config())
        changed = shop.sync()
        self.assertIn("www/prodej/api.php", changed)
        self.assertIn("www/prodej/lib/Orders.php", changed)
        self.assertEqual(shop.stale(), [])
        old, web = tmp / "www/prodej/lib/Stare.php", tmp / "www/prodej/web.php"
        old.write_text("<?php\n", encoding="utf-8")
        web.write_text("<?php\n", encoding="utf-8")
        self.assertEqual(shop.stale(), ["www/prodej/web.php", "www/prodej/lib/Stare.php"])
        shop.sync()
        self.assertFalse(old.exists())
        self.assertEqual((shop.stale(), S.Shop(EXAMPLE, self.config()).stale()), ([], []))
        nested = S.Shop(tmp, self.config(path="obchod/platba"))
        self.assertIn("'root' => '../..',", nested.web_file())

    def test_client_refuses_plain_http(self):
        with self.assertRaisesRegex(ValueError, "https"):
            S.Client("http://www.example.com/prodej", TOKEN)
        c = S.Client("http://127.0.0.1:9/prodej", TOKEN, timeout=2)
        with self.assertRaises(Fail) as cm:
            c.call("count")
        self.assertEqual(cm.exception.status, 502)
        self.assertNotIn(TOKEN, str(cm.exception))

    def test_client_does_not_follow_redirect(self):
        got = []

        class Web(Fake):
            def handle(self, method, path, query, headers, body):
                got.append((method, path))
                return 301, "text/html", b"", {"Location": "/jinam"}
        web = Web()
        self.addCleanup(web.close)
        c = S.Client(web.url + "/prodej", TOKEN)
        for data in (None, {"statusId": 2}):
            with self.assertRaises(Fail) as cm:
                c.call("status", {"code": "20260001"}, data)
            self.assertIn("vrátil 301", str(cm.exception))
        self.assertEqual(got, [("GET", "/prodej/sprava.php"), ("POST", "/prodej/sprava.php")])       # token dál neodešel


class RequirementTest(unittest.TestCase):
    def test_php_is_there_when_asked_for(self):
        """V CI (CMS_TEST_PHP) se zkoušky PHP části nesmí tiše přeskočit."""
        if os.environ.get("CMS_TEST_PHP"):
            self.assertIsNotNone(PHP, "PHP 8.3+ s pdo_sqlite, curl, mbstring, dom a simplexml chybí")


if __name__ == "__main__":
    unittest.main()
