# -*- coding: utf-8 -*-
"""Poptávky (inquiries.py a PHP část inquiries/) nad kopií ukázkového webu: formulář, filtr spamu, evidence, e-mail
z fronty, správa a přehled v editoru. PHP běží doopravdy, falešný je jen poštovní server (shop_world.py). Bez PHP 8.3+
se zkouší jen Python; proměnná CMS_TEST_PHP (cesta k PHP) z chybějícího PHP dělá chybu.

  python -m unittest discover -s tests -t tests -p "test_inquiries.py"
"""
import calendar
import datetime
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

CMS = Path(__file__).resolve().parents[1]
EXAMPLE = CMS / "example"
sys.path.insert(0, str(CMS))
sys.path.insert(0, str(CMS / "tests"))
import adapter as AD        # noqa: E402
import deploy as D          # noqa: E402
import inquiries as I       # noqa: E402
from shop_world import TOKEN, World, free_port, php        # noqa: E402

AD.load(EXAMPLE)
PHP = php()
NBSP = chr(0xA0)
OWNER, JANA = "dilna@example.com", "jana@example.com"
PIECE, PIECE_NAME = "orechova-policka", "Ořechová polička"


def text(m, kind="plain"):
    """Text e-mailu; pevné mezery jako obyčejné, ať se s ním dobře porovnává."""
    return m.get_body((kind,)).get_content().replace(NBSP, " ")


@unittest.skipIf(PHP is None, "bez PHP 8.3+ s pdo_sqlite, curl, mbstring, dom a simplexml")
class InquiryCase(unittest.TestCase):
    """Jeden svět na třídu, prázdná evidence na zkoušku. PHP nesmí nic napsat do logu, leda to zkouška čeká."""

    @classmethod
    def setUpClass(cls):
        cls.w = World(module="inquiries")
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

    def passes(self, **fields):
        """Skutečná poptávka: návštěvník dostane poděkování, uloží se a dorazí o ní e-mail. Vrací (záznam, e-mail)."""
        before = len(self.w.smtp.messages)
        st, r = self.w.inquiry(**fields)
        self.assertEqual((st, r), (200, {"ok": True}))
        self.w.tick()
        self.assertEqual(len(self.w.smtp.messages), before + 1, "e-mail neodešel")
        self.w.db("DELETE FROM attempts")                                      # další poptávka bude z jiné adresy
        return self.w.db("SELECT * FROM inquiries ORDER BY id DESC LIMIT 1")[0], self.w.smtp.messages[-1][1]

    def held(self, reason, status=400, **fields):
        self.assertEqual(self.w.inquiry(**fields), (status, {"ok": False, "reason": reason}))

    def count(self, table="inquiries"):
        """Kolik je v evidenci záznamů, 0 i když ještě nevznikla."""
        have = self.w.db_path.is_file() and self.w.db("SELECT 1 AS x FROM sqlite_master WHERE name = ?", table)
        return self.w.db("SELECT COUNT(*) AS n FROM " + table)[0]["n"] if have else 0

    def jobs(self):
        return [(j["status"], j["attempts"]) for j in self.w.db("SELECT * FROM jobs ORDER BY id")]


class FormTest(InquiryCase):
    """Skutečné poptávky projdou, spam ne."""

    def test_inquiry_is_saved_and_mailed(self):
        row, m = self.passes(telefon="601 234 567", zprava="Dobrý den,\r\nchtěla bych knihovnu <b>do rohu</b>.")
        self.assertEqual({k: row[k] for k in ("fullName", "email", "phone", "message", "subject", "pagePath", "pageTitle", "statusId",
                                              "suspicious")},
                         {"fullName": "Jana Nováková", "email": JANA, "phone": "601 234 567", "subject": "", "statusId": 1,
                          "message": "Dobrý den,\nchtěla bych knihovnu <b>do rohu</b>.", "pagePath": "/kontakt",
                          "pageTitle": "Kontakt a poptávka", "suspicious": 0})
        self.assertEqual(json.loads(row["fields"]),
                         [{"key": "zajem", "type": "choice", "label": "Zájem", "value": "Jiný nábytek na míru"}])
        self.assertEqual((m["Subject"], m["To"], m["Reply-To"], m["From"]),
                         ("Poptávka z webu: Jiný nábytek na míru, Jana Nováková", OWNER, JANA, "Truhlářství Habr <obchod@example.com>"))
        body = text(m)
        for want in ("Jana Nováková", "601 234 567", "chtěla bych knihovnu <b>do rohu</b>.", "https://editor.example.com/_poptavky?id=%d" % row["id"],
                     self.w.url + "/kontakt"):
            self.assertIn(want, body)
        self.assertIn("&lt;b&gt;do rohu&lt;/b&gt;", text(m, "html"))
        self.assertEqual(self.w.smtp.to(JANA), [])                             # zákazníkovi web nic neposílá

    def test_piece_from_its_page(self):
        row, m = self.passes(zajem="kus", kus=PIECE_NAME, page_path="/kusy/" + PIECE)
        self.assertEqual(row["subject"], PIECE_NAME)
        self.assertEqual(m["Subject"], "Poptávka z webu: %s, Jana Nováková" % PIECE_NAME)
        self.assertIn("%s/kusy/%s" % (self.w.url, PIECE), text(m))

    def test_short_name_slovak_and_empty_message(self):
        _, m = self.passes(jmeno="Zuzana", zprava="")
        self.assertIn("(bez textu)", text(m))
        self.passes(jmeno="Ľubica Šťastná", email="lubica+web@example.sk", zprava="Dobrý deň, robíte aj stoly?")
        row, _ = self.passes(jmeno="Anna-Marie O'Neill", zprava="Stůl 180 cm, ideálně do Vánoc 🎄")
        self.assertEqual(row["message"], "Stůl 180 cm, ideálně do Vánoc 🎄")

    def test_links_to_inspiration(self):
        ig = "https://www.instagram.com/p/C%d/"
        self.passes(kus=ig % 1)
        self.passes(kus="www.instagram.com/dilna_")
        mine = " ".join(ig % i for i in range(5))
        self.passes(zprava="Líbí se mi tyhle: %s a https://pin.it/abc https://cz.pinterest.com/pin/1/ a jeden článek "
                           "https://example.org/navod" % mine)
        self.passes(zprava=" ".join("%s/kusy/%s?x=%d" % (self.w.url, PIECE, i) for i in range(4)))        # vlastní web

    def test_long_link_arrives_whole(self):
        link = "https://www.example.org/stul?" + "&".join("p%d=hodnota" % i for i in range(14))
        self.assertGreater(len(link), 180)
        row, m = self.passes(kus=link)
        self.assertEqual(row["subject"], link)
        self.assertIn(link, text(m).replace("\n", ""))
        self.assertRegex(m["Subject"], r"^Poptávka z webu: https://\S{40,51}…, Jana Nováková$")
        self.assertEqual(self.passes(kus="k" * 300)[0]["subject"], "k" * 200)  # delší než max se usekne, poptávka se neztratí

    def test_without_script_and_long_open_page(self):
        w = self.w
        self.assertEqual(w.inquiry(script=False, page_path="/hotove-kusy"), (303, "/hotove-kusy?odeslano=1#poptavka"))
        self.assertEqual(w.inquiry(script=False, page_path="/kontakt", email="jana@example"), (303, "/kontakt?chyba=invalid_email#poptavka"))
        self.assertEqual(w.inquiry(script=False, vyplneni=None, page_path=None, page_title=None, zprava="Bez skriptu"),
                         (303, "/?odeslano=1#poptavka"))
        self.assertEqual(self.count(), 2)
        self.passes(vyplneni="86400", zprava="Stránka byla otevřená od včerejška.")

    def test_foreign_page_is_not_used(self):
        for path in ("https://spam.example/", "//spam.example/x", "/kontakt?x=1", "/a//b", "/kontakt\\..\\x", "javascript:alert(1)"):
            st, to = self.w.inquiry(script=False, page_path=path, zprava=path)
            self.assertEqual((st, to), (303, "/?odeslano=1#poptavka"), path)
            self.w.db("DELETE FROM attempts")
        self.assertEqual({r["pagePath"] for r in self.w.db("SELECT pagePath FROM inquiries")}, {""})

    def test_browser_fills_trap_for_human(self):
        row, m = self.passes(pole_x="Jana Nováková")
        self.assertEqual(row["suspicious"], 1)
        self.assertTrue(m["Subject"].startswith("[zachyceno filtrem] Poptávka z webu"), m["Subject"])
        self.assertIn("skryté pole", text(m))

    def test_robot_in_trap_gets_no_hint(self):
        w = self.w
        silent = (200, {"ok": True, "silent": True})
        self.assertEqual(w.inquiry(pole_x="http://spam.example", headers={"X-Requested-With": None}), silent)
        self.assertEqual(w.inquiry(pole_x="x", vyplneni="0"), silent)
        self.assertEqual(w.inquiry(pole_x="x", jmeno="Best SEO 24/7"), silent)
        w.tick()
        self.assertEqual((self.count(), w.smtp.messages), (0, []))

    def test_spam_is_held(self):
        self.held("too_fast", vyplneni="2")
        self.held("spam_script", zprava="Привет, купите")
        self.held("spam_name_url", jmeno="Best SEO https://spam.example")
        self.held("spam_name_url", kus='<a href="https://spam.example">x</a>')
        self.held("spam_links", zprava=" ".join("https://spam%d.example" % i for i in range(4)))
        self.held("spam_links", kus="https://a.example https://b.example", zprava="https://c.example https://d.example")
        self.held("spam_links", zprava="https://instagram.com.spam.example https://b.example https://c.example https://d.example")
        self.held("disposable_email", email="x@mailinator.com")
        self.held("header_injection", jmeno="Jana\nBcc: x@spam.example")
        self.held("header_injection", kus="Stůl\r\nBcc: x@spam.example")
        self.held("header_injection", page_title="Kontakt\nBcc: x@spam.example")
        self.held("message_too_long", zprava="a" * 5001)
        self.held("invalid_name", jmeno=" J ")
        self.held("invalid_phone", telefon="zavolejte mi")
        self.held("blocked_origin", 403, headers={"Origin": "https://spam.example"})
        self.held("blocked_origin", 403, headers={"Origin": None})
        self.assertEqual(self.count(), 0)

    def test_hosts_that_may_send(self):
        w = self.w
        w.write_config(hosts=["Shop.example.net"])
        for headers in ({"Origin": "https://www.shop.example.net"}, {"Origin": None, "Referer": w.url + "/kontakt"},
                        {"Origin": "null", "Referer": w.url + "/kontakt"}):
            st, r = w.inquiry(headers=headers, zprava=str(headers))
            self.assertEqual((st, r), (200, {"ok": True}), headers)

    def test_same_inquiry_twice(self):
        w = self.w
        for _ in range(3):
            self.assertEqual(w.inquiry(), (200, {"ok": True}))
        w.tick()
        self.assertEqual((self.count(), len(w.smtp.messages)), (1, 1))
        self.assertEqual(w.inquiry(zprava="Ještě mě napadlo, že to spěchá.")[0], 200)
        w.later(601)
        self.assertEqual(w.inquiry()[0], 200)
        self.assertEqual(self.count(), 3)

    def test_limit_per_address(self):
        w = self.w
        for _ in range(6):
            self.held("invalid_email", email="jana@example")                   # překlep se do limitu nepočítá
        for i in range(5):
            self.assertEqual(w.inquiry(zprava="Poptávka %d" % i)[0], 200)
        self.held("rate_limited", 429, zprava="Šestá")
        self.assertEqual(w.inquiry(zprava="Poptávka 0"), (200, {"ok": True}))  # opakovaná se neukládá, limit na ni neplatí
        w.later(3601)
        self.assertEqual(w.inquiry(zprava="Šestá")[0], 200)
        raw = b"".join(f.read_bytes() for f in w.db_path.parent.iterdir())
        self.assertNotIn(b"127.0.0.1", raw)                                    # adresa návštěvníka se neukládá

    def test_only_post(self):
        self.assertEqual(self.w.http("GET", "/poptavky/api.php")[0], 405)


class MailTest(InquiryCase):
    """Pošta nesmí poptávku zdržet ani ztratit."""

    def test_saved_before_mail(self):
        w = self.w
        dead = dict(w.config["mail"], port=free_port())
        w.write_config(mail=dead)
        self.assertEqual(w.inquiry(), (200, {"ok": True}))
        w.tick()
        self.assertEqual((self.count(), self.jobs(), w.smtp.messages), (1, [("waiting", 1)], []))
        self.assertTrue(w.db("SELECT error FROM jobs")[0]["error"])
        w.write_config()
        w.tick()
        self.assertEqual(w.smtp.messages, [])                                  # druhý pokus až za minutu
        w.later(60)
        self.assertEqual((self.jobs(), len(w.smtp.to(OWNER))), ([("done", 2)], 1))

    def test_six_attempts_then_again_by_hand(self):
        w = self.w
        w.smtp.refuse[OWNER] = "451 zkuste to pozdeji"
        w.inquiry()
        for wait in (60, 300, 1800, 7200):
            w.later(wait)
            self.assertEqual(self.jobs()[0][0], "waiting")
        self.assertIsNone(w.admin("inquiries").data["mail"])                   # ještě se zkouší samo
        self.assertEqual(w.admin("inquiries").data["todo"][0]["mail"], "waiting")
        w.later(43200)
        self.assertEqual(self.jobs(), [("failed", 6)])
        d = w.admin("inquiries").data
        self.assertEqual((d["mail"]["failed"], d["todo"][0]["mail"]), (1, "failed"))
        self.assertIn("451", d["mail"]["error"])
        iid = d["todo"][0]["id"]
        self.assertEqual(w.admin("inquiry", id=iid).data["history"][0]["text"], "Upozornění se nepodařilo odeslat ani na šestý pokus.")

        r = w.admin("email", {})                                               # pošta pořád nejde
        self.assertEqual((r.status, "451" in r.data["error"]), (200, True))
        w.smtp.refuse.clear()
        self.assertEqual(w.admin("email", {}, id=iid).data, {"error": None})
        w.tick()
        d = w.admin("inquiry", id=iid).data
        self.assertEqual((len(w.smtp.to(OWNER)), d["mail"], d["emails"]),
                         (1, None, [{"kind": "notice", "name": "Upozornění na poptávku", "status": "done", "error": None}]))
        self.assertEqual((d["history"][0]["text"], d["history"][0]["author"]), ("Upozornění odesláno znovu.", "Karel Habr"))
        self.assertIsNone(w.admin("inquiries").data["mail"])

    def test_all_undelivered_again(self):
        w = self.w
        w.write_config(mail=None)                                              # nastavení bez pošty
        for i in range(3):
            w.inquiry(zprava="Poptávka %d" % i)
        w.tick()
        self.assertEqual(self.jobs(), [("failed", 1)] * 3)                     # čekat nemá na co, ať je to v editoru hned vidět
        self.assertEqual(w.admin("inquiries").data["mail"]["failed"], 3)
        w.write_config()
        self.assertEqual(w.admin("email", {}).data, {"error": None})
        w.tick()
        self.assertEqual((self.jobs(), len(w.smtp.to(OWNER))), ([("done", 1)] * 3, 3))
        self.assertEqual(w.admin("email", {}).data, {"error": None})           # není co posílat
        self.assertEqual(len(w.smtp.to(OWNER)), 3)

    def test_unwritable_database(self):
        w = self.w
        w.write_config(database=(w.dir / "neni" / "poptavky.sqlite").as_posix())
        self.assertEqual(w.inquiry(), (200, {"ok": True}))
        m, = w.smtp.to(OWNER)
        self.assertIn("nepodařilo uložit do editoru", text(m))
        self.assertNotIn("_poptavky?id=", text(m))
        w.smtp.refuse[OWNER] = "550 schranka neexistuje"
        self.held("save_failed", 500)
        w.smtp.refuse.clear()
        for i in range(9):
            w.inquiry(zprava="Poptávka %d" % i)
        self.held("save_failed", 500, zprava="Jedenáctá za hodinu")            # strop e-mailů platí i bez evidence
        self.assertEqual(len(w.smtp.to(OWNER)), 10)
        w.write_config()
        past = "poptávka se neuložila, posílá se e-mailem"
        self.logged(past, past, "neuložila ani neodešla.*550", *[past] * 10, "neuložila ani neodešla. Strop e-mailů")

    def test_mail_cap(self):
        w = self.w
        for i in range(12):
            w.inquiry(zprava="Poptávka %d" % i)
            w.tick()
            w.db("DELETE FROM attempts WHERE kind = 'inquiry'")
        self.assertEqual((self.count(), len(w.smtp.to(OWNER))), (12, 10))
        self.assertEqual(self.jobs()[-2:], [("waiting", 0)] * 2)
        w.later(3601)
        self.assertEqual(len(w.smtp.to(OWNER)), 12)

    def test_two_owners_one_refused(self):
        w = self.w
        w.write_config(to=[OWNER, "karel@example.com"])
        w.smtp.refuse["karel@example.com"] = "550 schranka neexistuje"
        row, m = self.passes()
        self.assertEqual((m["To"], len(w.smtp.to(OWNER))), ("%s, karel@example.com" % OWNER, 1))
        h = w.admin("inquiry", id=row["id"]).data["history"]
        self.assertIn("nedostali všichni", h[0]["text"])
        self.assertIn("karel@example.com", h[0]["text"])

    def test_deleted_inquiry_is_not_mailed(self):
        w = self.w
        w.smtp.refuse[OWNER] = "451 pozdeji"
        w.inquiry()
        w.tick()
        self.assertEqual(w.admin("delete", {}, id=1).status, 200)
        w.smtp.refuse.clear()
        w.http("GET", "/poptavky/uklid.php")
        self.assertEqual((self.count(), self.count("jobs"), self.count("history"), w.smtp.messages), (0, 0, 0, []))
        w.inquiry()
        self.assertEqual(w.db("SELECT id FROM inquiries"), [{"id": 2}])        # číslo smazané se nevrací, je ve starém e-mailu


class CleaningTest(InquiryCase):
    def test_old_inquiries_go_after_keep_months(self):
        w = self.w
        w.write_config(timezone="UTC")
        today = datetime.datetime.now(datetime.timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
        edge = today.replace(year=today.year - 1, day=min(today.day, calendar.monthrange(today.year - 1, today.month)[1]))
        for i, at in enumerate((edge.timestamp() - 1, edge.timestamp(), today.timestamp())):
            w.inquiry(zprava="Poptávka %d" % i)
            w.tick()
            w.db("UPDATE inquiries SET creationTime = ? WHERE id = ?", int(at), i + 1)
        w.db("DELETE FROM timers")
        w.tick()
        self.assertEqual([r["id"] for r in w.db("SELECT id FROM inquiries ORDER BY id")], [2, 3])
        self.assertEqual([r["inquiryId"] for r in w.db("SELECT DISTINCT inquiryId FROM history ORDER BY 1")], [2, 3])

    def test_edge_exists_in_every_month(self):
        """31. den se v kratším měsíci počítá jako jeho poslední den."""
        code = r"""foreach (['start', 'boot'] as $f) { require $argv[1] . "/$f.php"; } date_default_timezone_set('UTC');
            $m = new ReflectionMethod('Cms\\Inquiries\\Jobs', 'monthsAgo');
            for ($i = 1; $i < 40; $i++) { echo date('Y-m-d H:i:s', $m->invoke(null, $i)), "\n"; }"""
        out = subprocess.run([PHP, "-r", code, (self.w.www / "poptavky" / "lib").as_posix()], capture_output=True, text=True)
        today = datetime.datetime.now(datetime.timezone.utc).date()
        want = []
        for i in range(1, 40):
            y, m = divmod(today.year * 12 + today.month - 1 - i, 12)
            want.append("%04d-%02d-%02d 00:00:00" % (y, m + 1, min(today.day, calendar.monthrange(y, m + 1)[1])))
        self.assertEqual((out.stdout.split("\n")[:-1], out.stderr), (want, ""))

    def test_log_without_personal_data(self):
        w = self.w
        log = w.dir / "poptavky.log"
        w.write_config(log=log.as_posix())
        w.inquiry(telefon="601 234 567")
        w.inquiry()
        w.inquiry(zprava="https://a.example https://b.example https://c.example https://d.example")
        w.inquiry(headers={"Origin": "https://spam.example"})
        w.tick()
        raw = log.read_text(encoding="utf-8")
        lines = [json.loads(x) for x in raw.splitlines()]
        self.assertEqual([(x["outcome"], x["page"], x["note"]) for x in lines],
                         [("saved", "/kontakt", ""), ("saved", "/kontakt", ""), ("spam_links", "/kontakt", ""),
                          ("blocked_origin", "/kontakt", "spam.example")])
        for private in ("Nováková", JANA, "601"):
            self.assertNotIn(private, raw.replace(lines[0]["ts"], ""))

    def test_site_without_settings_on_server(self):
        w = self.w
        w.config_path.unlink()
        self.held("save_failed", 500)
        r = w.admin("inquiries")
        self.assertEqual((r.status, r.error), (503, "inquiries-not-configured"))
        self.assertIn("Chybí nastavení poptávek", r.message)
        w.write_config()
        self.logged("Chybí nastavení poptávek .*server.poptavky.php", "neuložila ani neodešla", "Chybí nastavení poptávek")


class SiteTest(unittest.TestCase):
    """inquiries.py bez PHP: nastavení a soubory PHP části."""

    def config(self, **change):
        c = AD.read_config(EXAMPLE)
        c["inquiries"] = {k: v for k, v in dict(c["inquiries"], **change).items() if v is not None}
        return c

    def test_site_without_inquiries(self):
        c = AD.read_config(EXAMPLE)
        del c["inquiries"]
        self.assertIsNone(I.load(EXAMPLE, c))
        self.assertIsNone(I.client(AD.Site(EXAMPLE, c), TOKEN))
        self.assertIsNone(I.client(AD.Site(EXAMPLE), None))

    def test_settings_errors(self):
        email = {"key": "email", "type": "email", "required": True}
        for change, want in (({"schranka": 1}, "neznámé klíče schranka"), ({"path": "../jinam"}, "path"), ({"anchor": "#x"}, "anchor"),
                             ({"keep_months": "12"}, "keep_months"), ({"keep_months": True}, "keep_months"), ({"links": ["https://x.cz"]}, "links"),
                             ({"subject": "zprava"}, "není pole typu text"), ({"subject": "neni"}, "není pole typu text"),
                             ({"collection": "neni"}, "není kolekce"), ({"subject": None}, "potřebuje subject"), ({"fields": []}, "chybí fields"),
                             ({"fields": [email, {"key": "pole_x"}]}, "neplatný key"), ({"fields": [email, dict(email)]}, "dvakrát"),
                             ({"fields": [email, dict(email, key="e2")]}, "jen jedno"), ({"fields": [dict(email, hint="x")]}, "neznámé klíče hint"),
                             ({"fields": [email, {"key": "a", "type": "datum"}]}, "neznámý typ"), ({"fields": [email, {"key": "a", "type": "choice"}]}, "options"),
                             ({"fields": [email, {"key": "a", "options": [["x", "X"]]}]}, "options"), ({"fields": [email, {"key": "a", "max": 0}]}, "max"),
                             ({"fields": [{"key": "email", "type": "email"}]}, "povinný e-mail nebo telefon")):
            if "fields" in change:
                change = dict(change, subject=None, collection=None)
            with self.subTest(change=change), self.assertRaisesRegex(I.InquiriesError, want):
                I.load(EXAMPLE, self.config(**change))
        c = self.config()
        del c["deploy"]["site"]
        with self.assertRaisesRegex(I.InquiriesError, "site"):
            I.load(EXAMPLE, c)

    def test_defaults(self):
        p = I.load(EXAMPLE, self.config(**{k: None for k in I.KEYS - {"fields"}}))
        w = p.web_config()
        self.assertEqual((p.path, w["anchor"], w["subject"], w["noSubject"], w["keepMonths"], w["links"]), ("poptavky", "", None, "Neuvedeno", 0, []))
        self.assertEqual([(f["key"], f["max"]) for f in w["fields"]],
                         [("zajem", 100), ("kus", 200), ("jmeno", 100), ("email", 200), ("telefon", 40), ("zprava", 5000)])

    def test_php_files_follow_engine(self):
        tmp = Path(tempfile.mkdtemp(prefix="cms-poptavky-"))
        self.addCleanup(shutil.rmtree, tmp, True)
        p = I.Inquiries(tmp, self.config())
        changed = p.sync()
        for rel in ("www/poptavky/api.php", "www/poptavky/sprava.php", "www/poptavky/uklid.php", "www/poptavky/lib/Form.php", "www/poptavky/lib/Smtp.php"):
            self.assertIn(rel, changed)
        self.assertEqual(p.stale(), [])
        extra, missing = tmp / "www/poptavky/lib/Stare.php", tmp / "www/poptavky/lib/Form.php"
        extra.write_text("<?php\n", encoding="utf-8")
        missing.unlink()
        self.assertEqual(p.stale(), ["www/poptavky/lib/Form.php", "www/poptavky/lib/Stare.php"])
        p.sync()
        self.assertFalse(extra.exists())
        self.assertEqual((p.stale(), I.load(EXAMPLE).stale()), ([], []))

    def test_deploy_lets_php_part_through(self):
        """Na web smí jen skripty z [deploy] php, ukázka v něm má celou PHP část poptávek."""
        php_files = [f for f in I.load(EXAMPLE).files() if f.endswith(".php")]
        self.assertGreater(len(php_files), 10)
        allowed = AD.read_config(EXAMPLE)["deploy"]["php"]
        for f in php_files:
            self.assertTrue(D._matches(f[len("www/"):], allowed), f)


if __name__ == "__main__":
    unittest.main()
