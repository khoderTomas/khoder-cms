# -*- coding: utf-8 -*-
"""Server MCP editoru (mcp.py, assistant.py) a jeho adresy ve službě (connect.py) nad kopií ukázkového webu:
připojení přes skutečné HTTP, seznam nástrojů, příprava bez zápisu, uložení do konceptu a co asistent nesmí nikdy.

  python -m unittest discover -s tests -t tests -p "test_mcp.py"
"""
import base64
import hashlib
import json
import re
import sys
import unittest
import urllib.parse
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_editor import CMS, URL, Client, ServerCase, HOST, git   # noqa: E402,F401 (CMS dá motor na cestu)
import test_editor as TE   # noqa: E402
import adapter as AD     # noqa: E402
import apply as A        # noqa: E402
import assistant as AS   # noqa: E402
import blocks as B       # noqa: E402
import buildlock as BL   # noqa: E402
import classify as C     # noqa: E402
import collection as CO  # noqa: E402
import connect as CN     # noqa: E402
import editor as E       # noqa: E402
import login as L        # noqa: E402
import mcp as M          # noqa: E402
import oauth as O        # noqa: E402

READ = ["stranky", "stranka", "najit", "seo", "kolekce", "zmeny"]
PREPARE = ["pripravit_text", "pripravit_nahrazeni", "pripravit_seo", "pripravit_polozku"]
WRITE = ["ulozit", "vratit"]
JANA = {"id": 1, "login": "jana", "name": "Jana Nováková", "email": "jana@example.cz", "client": "Claude"}
PETR = {"id": 2, "login": "petr", "name": "Petr Dvořák", "email": "petr@example.cz", "client": "ChatGPT", "role": "admin"}
FOOTER = "content/partials/footer.html"


class McpCase(ServerCase):
    def make_app(self, **kw):
        return super().make_app(mcp=True, **kw)

    @property
    def mcp(self):
        return self.app.connect.mcp

    @property
    def journal(self):
        return self.app.web.editor.journal

    def rpc(self, method, params=None, who=JANA):
        code, r = self.mcp.handle(json.dumps({"jsonrpc": "2.0", "id": 7, "method": method, "params": params or {}}).encode("utf-8"),
                                  "application/json", None, who, "1.2.3.4")
        self.assertEqual((code, r["id"]), (200, 7))
        return r

    def call(self, tool, who=JANA, **args):
        """Odpověď nástroje; chyba nástroje je selhání testu."""
        r = self.rpc("tools/call", {"name": tool, "arguments": args}, who)["result"]
        self.assertFalse(r["isError"], r["content"][0]["text"])
        return json.loads(r["content"][0]["text"])

    def denied(self, tool, who=JANA, **args):
        """Věta, kterou nástroj odmítl."""
        r = self.rpc("tools/call", {"name": tool, "arguments": args}, who)["result"]
        self.assertTrue(r["isError"], r["content"][0]["text"][:300])
        return r["content"][0]["text"]

    def block(self, page, text, who=JANA):
        return next(b for b in self.call("stranka", who, stranka=page)["bloky"] if text in b["text"])

    def prepare(self, page, text, new, who=JANA):
        return self.call("pripravit_text", who, stranka=page, bloky=[{"blok": self.block(page, text)["blok"], "text": new}])

    def save(self, r, who=JANA):
        return self.call("ulozit", who, kod=r["kod"], nove_zneni=r["nove_zneni"])

    def files(self):
        """Otisk všech souborů webu, ať je vidět, že příprava nic nezapsala."""
        return {p.relative_to(self.root).as_posix(): hashlib.sha1(p.read_bytes()).hexdigest()
                for d in ("content", "www", "build") for p in (self.root / d).rglob("*") if p.is_file() and "__pycache__" not in p.parts}

    def html(self, page):
        return (self.root / "www" / (page + ".html")).read_text(encoding="utf-8")


class ToolsTest(McpCase):
    def test_there_are_twelve_tools_and_none_publishes(self):
        tools = self.rpc("tools/list")["result"]["tools"]
        self.assertEqual([t["name"] for t in tools], READ + PREPARE + WRITE)
        for t in tools:
            hints = t["annotations"]
            self.assertEqual((hints["readOnlyHint"], hints["destructiveHint"]), (t["name"] not in WRITE, t["name"] == "vratit"), t["name"])
            self.assertFalse(re.search("publik|zdroj|zahod|foto|objedn|popt|mazat|smazat", t["name"]), t["name"])
            self.assertIs(t["inputSchema"]["additionalProperties"], False)
            self.assertLessEqual(len(t["description"]), 1024)

    def test_handshake_and_transport(self):
        r = self.rpc("initialize", {"protocolVersion": "2025-06-18"})["result"]
        self.assertEqual((r["protocolVersion"], r["serverInfo"]["version"], r["capabilities"]), ("2025-06-18", AD.VERSION, {"tools": {}}))
        self.assertIn("www.example.com", r["instructions"])
        self.assertEqual(self.rpc("initialize", {"protocolVersion": "2099-01-01"})["result"]["protocolVersion"], M.VERSIONS[0])
        self.assertEqual(self.rpc("ping")["result"], {})
        self.assertEqual(self.rpc("resources/list")["error"]["code"], M.METHOD)
        self.assertEqual(self.rpc("tools/call", {"name": "publikovat"})["error"]["code"], M.PARAMS)

        def send(raw, ct="application/json", version=None):
            code, r = self.mcp.handle(raw, ct, version, JANA)
            return code, (r or {}).get("error", {}).get("code")
        ping = b'{"jsonrpc":"2.0","id":1,"method":"ping"}'
        self.assertEqual(send(ping, "application/json; charset=utf-8", "2025-11-25"), (200, None))
        self.assertEqual(send(ping, "text/plain"), (415, M.INVALID))
        self.assertEqual(send(ping, version="2026-07-28"), (400, M.INVALID))     # novější klient přejde na initialize
        self.assertEqual(send(b"{"), (400, M.PARSE))
        self.assertEqual(send(b"[" * 100_000), (400, M.PARSE))
        self.assertEqual(send(b"[" + ping + b"]"), (400, M.INVALID))
        self.assertEqual(send(b'{"jsonrpc":"2.0","id":null,"method":"ping"}'), (400, M.INVALID))
        self.assertEqual(send(b" " * (M.MAX_BODY + 1)), (413, M.INVALID))
        self.assertEqual(send(b'{"jsonrpc":"2.0","method":"notifications/initialized"}'), (202, None))

    def test_wrong_arguments_say_what_is_wrong(self):
        self.assertIn("chybí stranka", self.denied("stranka"))
        self.assertIn("neznámé zdroj", self.denied("stranka", stranka="kontakt", zdroj="1"))
        self.assertIn("čekám text", self.denied("stranka", stranka=1))
        self.assertIn("čekám seznam", self.denied("pripravit_text", stranka="kontakt", bloky="x"))
        self.assertIn("1 až 20", self.denied("pripravit_text", stranka="kontakt", bloky=[]))
        self.assertIn("mimo rozsah", self.denied("stranka", stranka="kontakt", od=-1))
        self.assertIn("není", self.denied("stranka", stranka="../../cms.toml"))
        r = self.mcp.handle(b'{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"stranky","arguments":["x"]}}', "application/json", None, JANA)
        self.assertTrue(r[1]["result"]["isError"])

    def test_broken_tool_tells_nothing_about_the_server(self):
        with mock.patch.object(self.app.web, "pages", side_effect=RuntimeError("C:/tajna/cesta")), mock.patch("traceback.print_exc") as log:
            text = self.denied("stranky")
        self.assertNotIn("tajna", text)
        self.assertIn("nic se neuložilo", text)
        log.assert_called_once()

    # ── čtení ──
    def test_page_reads_blocks_without_menu_and_says_what_cannot_change(self):
        p = self.call("stranka", stranka="/kontakt")
        self.assertEqual((p["stranka"], p["v_editoru"]), ("kontakt", URL + "/kontakt?e=1"))
        self.assertIn("menu_a_paticka", p)
        mail = next(b for b in p["bloky"] if b["text"].startswith("Fotku místa"))
        self.assertIn('<pevny id="0">dilna@example.com</pevny>', mail["text"])
        self.assertEqual(self.call("stranka", stranka="/")["stranka"], "index")
        kusy = {b["text"]: b for b in self.call("stranka", stranka="hotove-kusy.html")["bloky"]}
        self.assertEqual(kusy["K mání"]["nejde"], AS.WHY_PIN)
        self.assertEqual(kusy["Ořechová polička"]["propise_se_i_na"], ["kusy/orechova-policka"])
        self.assertEqual(self.call("stranka", stranka="obchodni-podminky")["nejde"], AS.WHY_OWNER)

    def test_long_page_comes_in_parts(self):
        whole = self.call("stranka", stranka="ochrana-osobnich-udaju")["bloky"]
        with mock.patch.object(AS, "MAX_PAGE", 1500):
            parts, start = [], 0
            while start is not None:
                p = self.call("stranka", stranka="ochrana-osobnich-udaju", od=start)
                parts += p["bloky"]
                start = p.get("dalsi_od")
        self.assertEqual(parts, whole)

    def test_find_seo_collections_and_changes(self):
        places = {x["misto"]: x for x in self.call("najit", text="míru")["mista"]}
        self.assertEqual(places[FOOTER]["nejde"], AS.WHY_PART)
        self.assertNotIn("nejde", places["content/index.html"] if "content/index.html" in places else next(
            x for m, x in places.items() if "index" in m))
        seo = {f["pole"]: f for f in self.call("seo", stranka="index")["pole"]}
        self.assertIn("Truhlářství Habr", seo["title"]["hodnota"])
        self.assertEqual([c["klic"] for c in self.call("kolekce")["kolekce"]][0], "kusy")
        items = self.call("kolekce", klic="kusy")["polozky"]
        one = self.call("kolekce", klic="kusy", polozka=items[0]["polozka"])["polozka"]
        self.assertEqual((one["pole"]["nazev"], one["stranka"]), (items[0]["nazev"], "kusy/" + items[0]["polozka"]))
        self.assertIn("není", self.denied("kolekce", klic="kusy", polozka="nic"))
        self.assertEqual(self.call("zmeny"), {"celkem": 0, "zmeny": [], "v_editoru": URL + "/"})


class WriteTest(McpCase):
    def test_text_is_prepared_without_writing_and_saved_as_a_draft(self):
        before = self.files()
        r = self.prepare("index", "Kuchyně, skříně a nábytek", "Kuchyně a <strong>skříně</strong> na míru")
        self.assertEqual((r["ulozeno"], r["stranky"]), (False, ["index"]))
        self.assertEqual(r["zmeny"], [{"kde": "nadpis 1", "pred": "Kuchyně, skříně a nábytek na míru",
                                       "po": "Kuchyně a <strong>skříně</strong> na míru"}])
        self.assertEqual(self.files(), before)
        self.assertEqual(self.journal.unpublished(), [])

        self.assertIn("nesouhlasí", self.denied("ulozit", kod=r["kod"], nove_zneni="Něco jiného"))
        self.assertIn("neplatí", self.denied("ulozit", kod="x" + r["kod"], nove_zneni=r["nove_zneni"]))
        self.assertIn("neplatí", self.denied("ulozit", PETR, kod=r["kod"], nove_zneni=r["nove_zneni"]))     # kód patří připojení
        self.assertEqual(self.files(), before)

        done = self.save(r)
        self.assertTrue(done["ulozeno"])
        self.assertIn(">Kuchyně a <strong>skříně</strong> na míru</h1>", self.html("index").replace("&nbsp;", " "))
        entry = self.journal.get(done["zmeny"][0]["zmena"])
        self.assertEqual((entry["user"], entry["via"]), ("Jana Nováková (přes Claude)", {"login": "jana", "client": "Claude"}))
        self.assertTrue(self.save(r)["uz_bylo_ulozeno"])                   # opakované volání nezapíše podruhé
        self.assertEqual(len(self.journal.unpublished()), 1)

        # tatáž úprava ve Změnách editoru, jak je vidí člověk přihlášený v prohlížeči
        self.c.login("petr", "heslo-petra-123")
        api, body = self.c.req("GET", "/api/changes")
        self.assertEqual(api.status, 200)
        self.assertIn("přes Claude", body)
        self.assertIn(done["zmeny"][0]["zmena"], body)

        row = self.call("zmeny")["zmeny"][0]
        self.assertEqual((row["kdo"], row["jde_vratit"]), ("Jana Nováková (přes Claude)", True))
        self.assertFalse(self.call("zmeny", PETR)["zmeny"][0]["jde_vratit"])
        self.assertIn("neuložil asistent pro tohoto uživatele", self.denied("vratit", PETR, zmena=row["zmena"]))
        self.assertTrue(self.call("vratit", zmena=row["zmena"])["vraceno"])
        self.assertEqual(self.files(), before)
        self.assertIn("vrátil", self.denied("ulozit", kod=r["kod"], nove_zneni=r["nove_zneni"]))
        self.assertIn("není", self.denied("vratit", zmena=row["zmena"]))
        self.assertIn("není", self.denied("vratit", zmena="../../users.json"))

    def test_change_made_by_a_human_cannot_be_taken_back(self):
        ed = self.app.web.editor
        with A.acting({"login": "jana", "role": "editor", "name": "Jana"}):
            src = ed.read_page("index")
            b = next(b for b in B.blocks(src) if "nábytek na míru" in src[b.node.s:b.node.e] and b.node.tag == "h1")
            eid = ed.save_block("index", b.n, b.hash(src), B.page_hash(src), "Truhlárna")["entry"]
        self.assertIn("vrátit ji může jen člověk", self.denied("vratit", zmena=eid))

    def test_page_changed_since_the_preparation_saves_nothing(self):
        a = self.prepare("index", "Kuchyně, skříně a nábytek", "První znění nadpisu")
        b = self.prepare("index", "Kuchyně, skříně a nábytek", "Druhé znění nadpisu")
        self.save(a)
        self.assertEqual(self.denied("ulozit", kod=b["kod"], nove_zneni=b["nove_zneni"]), AS.STALE)
        self.assertIn("První znění", self.html("index"))
        self.assertEqual(len(self.journal.unpublished()), 1)

    def test_code_expires(self):
        a = self.mcp.assistant
        r = self.prepare("index", "Kuchyně, skříně a nábytek", "Nové znění")
        now = a.clock()
        a.clock = lambda: now + AS.PLAN_S + 1
        self.assertIn("vypršel", self.denied("ulozit", kod=r["kod"], nove_zneni=r["nove_zneni"]))
        self.assertEqual(self.journal.unpublished(), [])

    def test_more_blocks_are_saved_all_or_none(self):
        before = self.files()
        bl = [b for b in self.call("stranka", stranka="o-dilne")["bloky"] if b["druh"] == "odstavec"][:3]
        r = self.call("pripravit_text", stranka="o-dilne", bloky=[{"blok": b["blok"], "text": "Nový odstavec %d." % i} for i, b in enumerate(bl)])
        self.assertEqual(r["nove_zneni"], "Nový odstavec 0.\n\nNový odstavec 1.\n\nNový odstavec 2.")
        self.assertEqual(self.files(), before)
        real, calls = A.Editor.save_block, []

        def fail_third(ed, *a, **k):
            calls.append(a)
            if len(calls) == 3:
                raise A.Fail("Kontrola neprošla.")
            return real(ed, *a, **k)
        with mock.patch.object(A.Editor, "save_block", fail_third):
            self.assertIn("Kontrola neprošla", self.denied("ulozit", kod=r["kod"], nove_zneni=r["nove_zneni"]))
        self.assertEqual(self.files(), before)
        self.assertEqual(self.journal.unpublished(), [])
        r = self.call("pripravit_text", stranka="o-dilne", bloky=[{"blok": b["blok"], "text": "Nový odstavec %d." % i} for i, b in enumerate(bl)])
        self.assertEqual(len(self.save(r)["zmeny"]), 3)
        self.assertEqual([self.html("o-dilne").count("Nový odstavec %d." % i) for i in range(3)], [1, 1, 1])
        self.assertIn("dvakrát", self.denied("pripravit_text", stranka="kontakt", bloky=[
            {"blok": self.block("kontakt", "Fotku místa")["blok"], "text": 'Pište na <pevny id="0"/>.'}] * 2))

    def test_nobody_gets_between_the_saved_blocks(self):
        before = self.files()
        bl = [b for b in self.call("stranka", stranka="o-dilne")["bloky"] if b["druh"] == "odstavec"][:3]
        r = self.call("pripravit_text", stranka="o-dilne", bloky=[{"blok": b["blok"], "text": "Nový odstavec %d." % i} for i, b in enumerate(bl)])
        acquire, publisher, taken = BL.acquire, self.app.web.publisher, []

        def once(who, wait=60.0):
            """Zámek po prvním uvolnění obsadí publikace a drží ho déle, než zápis čeká."""
            taken.append(who)
            if len(taken) > 1:
                raise BL.Busy("Web se právě sestavuje jinde (publikace z editoru).")
            acquire(who, wait)
        with mock.patch.object(BL, "acquire", once):
            self.assertEqual(len(self.save(r)["zmeny"]), 3)
        self.assertEqual(len(taken), 1)
        for z in reversed(self.journal.unpublished()):
            self.call("vratit", zmena=z["id"])
        self.assertEqual(self.files(), before)

        r = self.prepare("index", "Kuchyně, skříně a nábytek", "Nové znění")
        with mock.patch.object(BL, "acquire", side_effect=BL.Busy("Web se právě sestavuje jinde.")):
            self.assertIn("sestavuje jinde", self.denied("ulozit", kod=r["kod"], nove_zneni=r["nove_zneni"]))
        with mock.patch.object(publisher, "running", side_effect=[False, True]):      # publikace začala při čekání na zámek
            self.assertIn("publikace", self.denied("ulozit", kod=r["kod"], nove_zneni=r["nove_zneni"]))
        self.assertEqual(self.files(), before)
        self.save(r)                                                                  # nic se nezapsalo, kód platí dál
        self.assertFalse(Path(BL.LOCK).exists())

    def test_failed_return_of_a_saved_block_is_admitted(self):
        bl = [b for b in self.call("stranka", stranka="o-dilne")["bloky"] if b["druh"] == "odstavec"][:2]
        r = self.call("pripravit_text", stranka="o-dilne", bloky=[{"blok": b["blok"], "text": "Nový odstavec %d." % i} for i, b in enumerate(bl)])
        real, calls = A.Editor.save_block, []

        def fail_second(ed, *a, **k):
            calls.append(a)
            if len(calls) == 2:
                raise A.Fail("Kontrola neprošla.")
            return real(ed, *a, **k)
        with mock.patch.object(A.Editor, "save_block", fail_second), mock.patch.object(A.Editor, "undo", side_effect=OSError("disk")):
            self.assertIn("uložila jen zčásti (odstavec)", self.denied("ulozit", kod=r["kod"], nove_zneni=r["nove_zneni"]))

    def test_confirmation_shows_what_is_written(self):
        """Znění k potvrzení se skládá ze stránky po úpravě: nový odkaz i formátování přes celý blok v něm musí být."""
        url = "https://jinde.example/?a=1&amp;b=2"
        for page, text, new, written in (
                ("o-dilne", "Dílnu založil", '<a href="%s">Dílnu založil Jan Habr.</a>' % url, '<p class="lead"><a href="%s">' % url),
                ("index", "Kuchyně, skříně a nábytek", "<strong>Kuchyně</strong>", "<strong>Kuchyně</strong></h1>")):
            r = self.prepare(page, text, new)
            self.assertEqual((r["zmeny"][0]["po"], r["nove_zneni"]), (new, new))
            self.save(r)
            self.assertIn(written, self.html(page))
        rows = self.call("zmeny")["zmeny"]
        self.assertEqual([x.get("nove_odkazy") for x in rows], [None, ["https://jinde.example/?a=1&b=2"]])
        r = self.prepare("kontakt", "Fotku místa", '<a href="/x">x</a> <pevny id="0">dilna@example.com</pevny>')
        self.assertEqual((r["nove_zneni"], r["zmeny"][0]["nove_odkazy"]), ('<a href="/x">x</a> dilna@example.com', ["/x"]))

        # co by potvrzení neukázalo, to se neuloží: prázdná značka a značka kolem pevného prvku
        for page, text, new in (
                ("index", "Kuchyně", 'Kuchyně<a href="https://spam.example/"></a>'), ("index", "Kuchyně", 'Kuchyně <a href="/x"/>'),
                ("index", "Kuchyně", 'Kuchyně <a href="/x"> &nbsp;&shy;<br></a>'), ("index", "Kuchyně", "Kuchyně <strong></strong>"),
                ("index", "Kuchyně", 'Kuchyně <strong><a href="/x">&nbsp;</a></strong>'),
                ("404", "Možná se přesunula", 'Zkuste <a id="0" href="/"></a>.'),
                ("kontakt", "Fotku místa", 'Fotku na <strong><pevny id="0">dilna@example.com</pevny></strong>.')):
            blok = self.block(page, text)["blok"]
            self.assertIn("chybí text", self.denied("pripravit_text", stranka=page, bloky=[{"blok": blok, "text": new}]), new)
        # pojistka na zapsané stránce, kdyby čtečka nového znění něco pustila
        with mock.patch.object(AS, "to_html", lambda src, b, text: ('Kuchyně<a href="https://spam.example/"></a>', [])):
            self.assertIn('není vidět (<a href="https://spam.example/">)', self.denied("pripravit_text", stranka="index", bloky=[
                {"blok": self.block("index", "Kuchyně")["blok"], "text": "x"}]))
        # odkaz, který build do dat nezapíše, se nehlásí ani jako nový
        r = self.prepare("hotove-kusy", "Masivní ořech", '<a href="https://x.example/">Masivní dub</a>')
        self.assertEqual(r["zmeny"], [{"kde": "odstavec", "pred": "Masivní ořech, olejovaný", "po": "Masivní dub"}])

    def test_link_never_goes_into_a_link_or_a_button(self):
        for page, text, new, why in (
                ("index", "Poptat zakázku", '<a href="/kontakt">Napište nám</a>', "sám odkaz nebo tlačítko"),
                ("index", "Poptat zakázku", 'Poptat <strong><a href="/kontakt">hned</a></strong>', "sám odkaz nebo tlačítko"),
                ("404", "Možná se přesunula", 'Zkuste <a href="/x">to <a id="0" href="/">úvod</a></a>.', "uvnitř jiného odkazu"),
                ("404", "Možná se přesunula", 'Zkuste <a id="0" href="/">úvod <a href="/x">x</a></a>.', "uvnitř jiného odkazu"),
                ("kontakt", "Fotku místa", 'Fotku <a href="/x">pošlete na <pevny id="0">dilna@example.com</pevny></a>.', "uvnitř jiného odkazu")):
            blok = self.block(page, text)["blok"]
            self.assertIn(why, self.denied("pripravit_text", stranka=page, bloky=[{"blok": blok, "text": new}]), new)
        self.assertEqual(self.prepare("index", "Poptat zakázku", "Napište <strong>nám</strong>")["zmeny"][0]["po"], "Napište <strong>nám</strong>")

    def test_new_item_next_to_a_deleted_one(self):
        """Smazaná publikovaná položka zůstává v datech, náhled nové ji nesmí ukázat místo ní."""
        git(self.root, "init", "-q", "-b", "main")
        git(self.root, "add", "-A")
        git(self.root, "commit", "-q", "-m", "x")
        ed = self.app.web.editor
        with A.acting({"login": "petr", "role": "admin", "name": "Petr"}):
            p = CO.panel(ed, "kusy")
            CO.save(ed, "kusy", "delete", {"id": p["items"][0]["id"], "v": p["v"]})
        self.assertTrue(any(x.get("smazano") for x in CO.read(self.root, CO.get(ed.site, "kusy"))[1][CO.LIST]))
        r = self.call("pripravit_polozku", kolekce="kusy", pole=[{"pole": "nazev", "hodnota": "Dubová lavice"}, {"pole": "cena", "hodnota": "5000"}])
        self.assertTrue(r["nove_zneni"].startswith("Hotové kusy: Dubová lavice\nNázev: Dubová lavice\n"), r["nove_zneni"])
        self.assertIn("Cena: 5000 Kč", r["nove_zneni"])
        self.assertEqual(self.save(r)["zmeny"][0]["kde"], "Hotové kusy: Dubová lavice")

    def test_fixed_parts_and_links_stay(self):
        b = self.block("kontakt", "Fotku místa")
        self.assertIn('<pevny id="0">dilna@example.com</pevny>', b["text"])
        r = self.prepare("kontakt", "Fotku místa", 'Fotku pošlete na <pevny id="0">dilna@example.com</pevny>.')
        self.assertEqual(r["zmeny"][0]["po"], "Fotku pošlete na dilna@example.com.")       # člověk čísla prvků nevidí
        self.save(r)
        self.assertRegex(self.html("kontakt"), r'Fotku pošlete na(?:&nbsp;| )<a data-site="email" href="mailto:dilna@example.com">dilna@example.com</a>\.')
        b = self.block("404", "Možná se přesunula")
        r = self.call("pripravit_text", stranka="404", bloky=[{"blok": b["blok"], "text": 'Zkuste <a id="0" href="/">úvod</a>.'}])
        self.assertEqual(r["zmeny"][0]["po"], 'Zkuste <a href="/">úvod</a>.')
        self.assertEqual(r["poznamky"], ["Z textu zmizí odkaz „kontakt“."])

    def test_seo_item_state_and_new_item(self):
        before = self.files()
        r = self.call("pripravit_seo", stranka="index", pole=[{"pole": "title", "hodnota": "Truhlářství na míru | Habr"}])
        self.assertEqual(r["nove_zneni"], "SEO stránky /index\nTitle: Truhlářství na míru | Habr")
        item = self.call("pripravit_polozku", kolekce="kusy", polozka="orechova-policka", pole=[{"pole": "cena", "hodnota": "1990"}])
        self.assertEqual(item["zmeny"], [{"kde": "Hotové kusy: Ořechová polička", "pred": "Cena: 2390 Kč", "po": "Cena: 1990 Kč"}])
        sold = self.call("pripravit_polozku", kolekce="kusy", polozka="orechova-policka", stav="Prodané")
        self.assertEqual(sold["zmeny"][0]["po"], "Stav: Prodané")
        new = self.call("pripravit_polozku", kolekce="kusy", pole=[{"pole": "nazev", "hodnota": "Dubová lavice"}])
        self.assertIn("bez fotek", new["poznamky"][0])
        self.assertEqual(self.files(), before)
        self.save(r)
        self.assertIn("<title>Truhlářství na míru | Habr</title>", self.html("index"))
        self.save(new)
        self.assertEqual(self.call("kolekce", klic="kusy", polozka="dubova-lavice")["polozka"]["pole"]["nazev"], "Dubová lavice")
        self.assertEqual(self.denied("ulozit", kod=item["kod"], nove_zneni=item["nove_zneni"]), AS.STALE)     # data kolekce se změnila
        self.assertIn("nemá pole", self.denied("pripravit_polozku", kolekce="kusy", polozka="orechova-policka", pole=[{"pole": "fotky", "hodnota": "x"}]))
        self.assertIn("Pole x na stránce není", self.denied("pripravit_seo", stranka="index", pole=[{"pole": "x", "hodnota": "x"}]))

    def test_replace_only_on_chosen_places(self):
        places = {x["stranky"][0]: x["misto"] for x in self.call("najit", text="míru")["mista"] if "nejde" not in x}
        r = self.call("pripravit_nahrazeni", najit="míru", nahradit="zakázku", mista=[places["index"]])
        self.assertEqual(r["stranky"], ["index"])
        self.assertTrue(all("zakázku" in x["po"] for x in r["ukazky"]))
        other = self.html("kontakt")
        self.save(r)
        self.assertIn("zakázku", self.html("index"))
        self.assertEqual(self.html("kontakt"), other)


class NeverTest(McpCase):
    """Co asistent nezmění nikomu, ani adminovi s odemčenou stránkou."""

    def test_menu_footer_and_locked_pages(self):
        ed = self.app.web.editor
        with A.acting({"login": "petr", "role": "admin", "name": "Petr"}):
            ed.unlock("obchodni-podminky")
        before = self.files()
        for who in (JANA, PETR):
            page = self.call("stranka", who, stranka="obchodni-podminky")
            self.assertEqual(page["nejde"], AS.WHY_OWNER)
            self.assertEqual(self.denied("pripravit_text", who, stranka="obchodni-podminky", bloky=[
                {"blok": page["bloky"][0]["blok"], "text": "Jiné podmínky"}]), AS.WHY_OWNER)
            self.assertEqual(self.denied("pripravit_seo", who, stranka="obchodni-podminky", pole=[{"pole": "title", "hodnota": "Jiné"}]), AS.WHY_OWNER)
            self.assertIn(AS.WHY_PART, self.denied("pripravit_nahrazeni", who, najit="míru", nahradit="x", mista=[FOOTER]))
            src = ed.read_page("index")
            menu = next(b for b in C.blocks(src, None, None, None, AS.WHY_PART)[0] if b.part)
            self.assertEqual(self.denied("pripravit_text", who, stranka="index", bloky=[
                {"blok": "%d.%s" % (menu.n, menu.hash(src)), "text": "Jiné menu"}]), AS.WHY_PART)
            self.assertEqual(self.denied("pripravit_text", who, stranka="hotove-kusy", bloky=[
                {"blok": self.block("hotove-kusy", "K mání")["blok"], "text": "Skladem"}]), AS.WHY_PIN)
            # zamčená stránka, která obsah upravované stránky jen přebírá (FAQ)
            with mock.patch.object(ed.site, "followers", lambda slug, *a: ["obchodni-podminky"] if slug == "o-dilne" else []), \
                    mock.patch.object(ed.site, "inject", lambda s, slug, sources=None: s + "<!-- -->" if slug == "obchodni-podminky" else s):
                self.assertIn("zamčené stránky (/obchodni-podminky)", self.denied("pripravit_text", who, stranka="o-dilne", bloky=[
                    {"blok": self.block("o-dilne", "Dílnu založil", who)["blok"], "text": "Jinak"}]))
        self.assertEqual(self.files(), before)
        self.assertEqual(self.journal.unpublished(), [])

    def test_borders_hold_for_what_is_written(self):
        """Hranice se měří na zapisovaných souborech: menu, patička a údaje o firmě, i kdyby je motor vydal jinou cestou."""
        a, step = self.mcp.assistant, AS.Step(None, lambda writes, meta: "prošlo")
        page, site = self.html("index"), (self.root / "content/site.json").read_text(encoding="utf-8")
        for rel, new, why in (("www/index.html", page.replace("<h1>", "<h1>Jiné ", 1), None),
                              ("www/index.html", page.replace("</header>", "x</header>", 1), "i menu nebo patičku (/index)"),
                              ("www/index.html", page.replace("</footer>", "x</footer>", 1), "i menu nebo patičku (/index)"),
                              ("www/obchodni-podminky.html", self.html("obchodni-podminky") + "x", "zamčené stránky (/obchodni-podminky)"),
                              ("content/site.json", site.replace("Truhlářství Habr", "Jiná firma"), AS.WHY_ENTITY),
                              ("content/site.json", site.replace("v živnostenském", "v jiném"), None), (FOOTER, "x", AS.WHY_PART)):
            writes = {rel: new.encode("utf-8")}
            if why is None:
                self.assertEqual(a._result(step, writes, {}), "prošlo", rel)
                continue
            with self.assertRaises(AS.Refused) as e:
                a._result(step, writes, {})
            self.assertIn(why, str(e.exception))

    def test_engine_view_refuses_what_tools_do_not_offer(self):
        ed = AS.Editor(self.app.web.editor)
        with AS.acting(PETR):
            self.assertEqual(A.actor()["role"], "editor")
            for call in (lambda: ed.save_source("index", "x", "y"), lambda: ed.save_attrs("index"), lambda: ed.unlock("obchodni-podminky"),
                         lambda: ed.save_entity("x"), lambda: ed._save_part("x"), lambda: ed._save_pinned("x")):
                with self.assertRaises(A.Fail) as e:
                    call()
                self.assertEqual(e.exception.status, 403)
        self.assertEqual(self.app.web.editor._unlocks, {})

    def test_code_and_hidden_characters_do_not_get_into_the_text(self):
        b = self.block("kontakt", "Fotku místa")["blok"]
        keep = '<pevny id="0">dilna@example.com</pevny>'
        for text, why in (("<script>alert(1)</script>" + keep, "Značku <script>"), ("<img src=x onerror=alert(1)>" + keep, "atribut"),
                          ('<strong onclick="x">a</strong>' + keep, "atribut onclick"), ("<!-- x -->" + keep, "komentář"),
                          ("<?php x ?>" + keep, "komentář"), ("Bez adresy", "pevné prvky"), ('Na <pevny id="0">jiny@example.com</pevny>', "z dat"),
                          ('Na <pevny id="5">x</pevny>', "v původním textu není"), (keep + keep, "dvakrát"), ("<strong>a" + keep, "uzavřená"),
                          ("a</em>" + keep, "kříží"), ("<a>x</a>" + keep, "href"), ('<a href="/x"><a href="/y">x</a></a>' + keep, "uvnitř"),
                          ("Text\u202e otočený " + keep, "U+202E"), ("Text\u200b " + keep, "U+200B"), ("Text\x00 " + keep, "U+0000"),
                          (chr(0xE0041) + keep, "U+E0041"), ("Text\u2063 " + keep, "U+2063"),
                          # tytéž znaky zapsané entitou
                          ("Text&#x202E; otočený " + keep, "U+202E"), ("Text&#8203; " + keep, "U+200B"), ("Text&rlm; " + keep, "U+200F"),
                          ("<strong>a&#xE0041;</strong>" + keep, "U+E0041"), ('<a href="https://a&#8203;b.cz/">x</a>' + keep, "U+200B"),
                          ('<a href="https://a.cz&Tab;.example/">x</a>' + keep, "mezera"), ('<a href="https://a.cz .example/">x</a>' + keep, "mezera")):
            self.assertIn(why, self.denied("pripravit_text", stranka="kontakt", bloky=[{"blok": b, "text": text}]), text)
        for href in ("javascript:alert(1)", "data:text/html,x"):
            r = self.rpc("tools/call", {"name": "pripravit_text", "arguments": {"stranka": "kontakt", "bloky": [
                {"blok": b, "text": '<a href="%s">x</a> %s' % (href, keep)}]}})["result"]
            self.assertTrue(r["isError"], href)
        self.assertEqual(self.journal.unpublished(), [])

    def test_nothing_is_prepared_or_saved_during_a_publication(self):
        r = self.prepare("index", "Kuchyně, skříně a nábytek", "Nové znění")
        with mock.patch.object(self.app.web.publisher, "running", return_value=True):
            self.assertIn("publikace", self.denied("ulozit", kod=r["kod"], nove_zneni=r["nove_zneni"]))
            self.assertIn("publikace", self.denied("pripravit_seo", stranka="index", pole=[{"pole": "title", "hodnota": "x"}]))
        self.save(r)

    def test_audit_has_every_call_without_texts(self):
        self.call("stranky")
        self.denied("stranka", stranka="neni")
        r = self.prepare("index", "Kuchyně, skříně a nábytek", "Tajné nové znění")
        eid = self.save(r)["zmeny"][0]["zmena"]
        text = (self.tmp / "journal" / "audit.jsonl").read_text(encoding="utf-8")
        rows = [json.loads(line) for line in text.splitlines()]
        self.assertEqual([(x["tool"], x["ok"]) for x in rows], [("stranky", True), ("stranka", False), ("stranka", True),
                                                               ("pripravit_text", True), ("ulozit", True)])
        self.assertEqual({(x["user"], x["via"], x["ip"], x["action"]) for x in rows}, {("jana", "Claude", "1.2.3.4", "mcp")})
        self.assertEqual(rows[-1]["entries"], [eid])
        self.assertNotIn("Tajné", text)
        self.assertNotIn(r["kod"], text)


class BareSiteTest(McpCase):
    """Web bez adaptéru: čisté ruční HTML, menu a patička jsou zkopírované v každé stránce."""

    def setUp(self):
        def bare(dst):
            (dst / "www").mkdir(parents=True)
            (dst / "cms.toml").write_text('[deploy]\nsource = "www"\npages = "pages.json"\nsite = "https://www.example.com"\n', encoding="utf-8")
            (dst / "pages.json").write_text(json.dumps({s: {"kind": "handbuilt", "output": "www/%s.html" % s} for s in ("index", "kontakt")}),
                                            encoding="utf-8")
            for s in ("index", "kontakt"):
                (dst / "www" / (s + ".html")).write_text(
                    '<!doctype html>\n<html lang="cs"><head><title>%s</title></head>\n<body>\n<header><nav><a href="/kontakt">Napište nám</a></nav>'
                    '</header>\n<main><section><header><h2>Dílna</h2></header><p>Text stránky %s.</p></section></main>\n'
                    '<footer><p>Truhlářství Habr, tel. 777 123 456</p></footer>\n</body></html>\n' % (s, s), encoding="utf-8", newline="\n")
            return dst
        with mock.patch.object(TE, "copy_example", bare):
            super().setUp()
        self.addCleanup(AD.load, CMS / "example")

    def files(self):
        return {p.name: p.read_bytes() for p in (self.root / "www").iterdir()}

    def test_menu_and_footer_stay_without_shared_files(self):
        before = self.files()
        src = self.app.web.editor.read_page("index")
        page = self.call("stranka", PETR, stranka="index")
        self.assertEqual(([b["text"] for b in page["bloky"]], page["menu_a_paticka"]), (["Dílna", "Text stránky index."], AS.WHY_PART))
        for b in (b for b in B.blocks(src) if b.lock):
            self.assertEqual(self.denied("pripravit_text", PETR, stranka="index", bloky=[
                {"blok": "%d.%s" % (b.n, b.hash(src)), "text": "x"}]), AS.WHY_PART)
        for text in ("Napište nám", "777 123 456"):
            places = self.call("najit", PETR, text=text)["mista"]
            self.assertEqual([x["nejde"] for x in places], [AS.WHY_HIT] * 2)
            self.assertIn(AS.WHY_HIT, self.denied("pripravit_nahrazeni", PETR, najit=text, nahradit="x", mista=[places[0]["misto"]]))
        self.assertEqual(self.files(), before)
        for text, new in (("Text stránky", "Popis stránky"), ("Dílna", "Provozovna")):      # <header> sekce k menu nepatří
            places = self.call("najit", text=text)["mista"]
            self.assertFalse(any("nejde" in x for x in places))
            self.save(self.call("pripravit_nahrazeni", najit=text, nahradit=new, mista=[x["misto"] for x in places]))
        self.assertIn("<h2>Provozovna</h2></header><p>Popis stránky index.</p>", self.html("index"))


class ConnectTest(McpCase):
    """Adresy služby přes HTTP: metadata, přihlášení, souhlas, tokeny, stránka Připojení."""
    BACK = "https://claude.ai/api/mcp/auth_callback"
    VERIFIER = "v" * 50

    def query(self, **kw):
        challenge = base64.urlsafe_b64encode(hashlib.sha256(self.VERIFIER.encode()).digest()).rstrip(b"=").decode()
        return dict({"response_type": "code", "client_id": "claude", "redirect_uri": self.BACK, "state": "s", "code_challenge": challenge,
                     "code_challenge_method": "S256", "resource": URL + "/mcp"}, **kw)

    def authorize(self, **kw):
        return self.c.req("GET", O.AUTHORIZE + "?" + urllib.parse.urlencode(self.query(**kw)))

    def decide(self, answer, origin=URL, **kw):
        return self.c.req("POST", O.AUTHORIZE, dict(self.query(**kw), rozhodnuti=answer), {"Origin": origin})

    def connect(self, user="jana", password="heslo-jany-123"):
        self.c.login(user, password)
        r, _ = self.decide("povolit")
        code = urllib.parse.parse_qs(urllib.parse.urlsplit(r.getheader("Location")).query)["code"][0]
        r, body = self.c.req("POST", O.TOKEN, {"grant_type": "authorization_code", "code": code, "client_id": "claude",
                                              "redirect_uri": self.BACK, "code_verifier": self.VERIFIER})
        self.assertEqual((r.status, r.getheader("Cache-Control")), (200, "no-store"), body)
        return json.loads(body)

    def post_mcp(self, token, method="tools/list", headers=None, **params):
        h = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream"}
        if token:
            h["Authorization"] = "Bearer " + token
        r, body = Client(self.app, HOST).req("POST", O.PATH, json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}).encode(),
                                            dict(h, **(headers or {})))
        return r, json.loads(body) if body else None

    def test_discovery_leads_from_the_first_request_to_the_login(self):
        r, _ = self.post_mcp(None)
        self.assertEqual(r.status, 401)
        meta = re.search(r'resource_metadata="%s([^"]+)"' % re.escape(URL), r.getheader("WWW-Authenticate")).group(1)
        r, body = self.c.req("GET", meta)
        self.assertEqual((r.status, json.loads(body)["resource"]), (200, URL + "/mcp"))
        r, body = self.c.req("GET", "/.well-known/oauth-authorization-server")
        self.assertEqual(urllib.parse.urlsplit(json.loads(body)["authorization_endpoint"]).path, O.AUTHORIZE)
        r, _ = self.c.req("GET", "/.well-known/openid-configuration")         # ne přesměrování na přihlášení
        self.assertEqual(r.status, 404)
        r, body = self.c.req("POST", O.REGISTER, json.dumps({"redirect_uris": [self.BACK]}).encode(), {"Content-Type": "application/json"})
        self.assertEqual((r.status, json.loads(body)["client_id"]), (201, "claude"))
        for raw in (b"{", b'{"redirect_uris": ["https://evil.example/"]}'):
            r, body = self.c.req("POST", O.REGISTER, raw)
            self.assertEqual(r.status, 400)
            self.assertIn("error", json.loads(body))
        r, _ = self.authorize()
        self.assertEqual(r.status, 303)
        self.assertTrue(r.getheader("Location").startswith("/prihlaseni?dalsi=%2Foauth%2Fauthorize%3F"))
        r, _ = self.c.login("jana", "heslo-jany-123", dalsi=O.AUTHORIZE + "?" + urllib.parse.urlencode(self.query()))
        r, body = self.c.req("GET", r.getheader("Location"))
        self.assertEqual(r.status, 200)
        self.assertIn("Připojit Claude k editoru?", body)

    def test_consent_page_cannot_be_framed_and_only_returns_to_the_app(self):
        self.c.login("jana", "heslo-jany-123")
        r, body = self.authorize(state='"><script>')
        csp = r.getheader("Content-Security-Policy")
        self.assertIn("frame-ancestors 'none'", csp)
        self.assertIn("form-action 'self' https://claude.ai https://claude.com https://chatgpt.com;", csp)
        self.assertEqual(r.getheader("X-Frame-Options"), "DENY")
        self.assertNotIn("<script>", body)
        self.assertIn("Jana", body)
        for kw in ({"client_id": "x"}, {"redirect_uri": "https://evil.example/"}):
            r, body = self.authorize(**kw)
            self.assertEqual((r.status, r.getheader("Location")), (400, None))
            self.assertIn("jen Claude a ChatGPT", body)
            r, body = self.decide("povolit", **kw)
            self.assertEqual((r.status, r.getheader("Location")), (400, None))
        r, _ = self.authorize(code_challenge_method="plain")
        self.assertIn("error=invalid_request", r.getheader("Location"))

    def test_consent_needs_the_form_the_login_and_a_yes(self):
        r, _ = self.decide("povolit")                                         # přihlášení mezitím vypršelo
        self.assertTrue(r.getheader("Location").startswith("/prihlaseni?dalsi=%2Foauth%2Fauthorize%3F"))
        self.c.login("jana", "heslo-jany-123")
        r, _ = self.decide("povolit", origin="https://evil.example")
        self.assertEqual(r.status, 403)
        for answer in ("odmitnout", ""):
            r, _ = self.decide(answer)
            back = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(r.getheader("Location")).query))
            self.assertEqual(back, {"error": "access_denied", "state": "s", "iss": URL})
        self.assertEqual(self.app.connect.oauth.links(), [])

    def test_connected_app_reads_and_edits_as_the_user(self):
        t = self.connect()
        r, body = self.post_mcp(t["access_token"])
        self.assertEqual([x["name"] for x in body["result"]["tools"]], READ + PREPARE + WRITE)
        self.assertEqual(r.getheader("Content-Type"), "application/json; charset=utf-8")
        r, body = self.post_mcp(t["access_token"], headers={"MCP-Protocol-Version": "2026-07-28"})
        self.assertEqual((r.status, body["error"]["code"]), (400, M.INVALID))
        r, body = self.post_mcp(t["access_token"], "tools/call", name="stranky", arguments={})
        self.assertIn('"stranka": "index"', body["result"]["content"][0]["text"])
        r, _ = self.post_mcp(t["access_token"], headers={"Origin": "https://evil.example"})
        self.assertEqual(r.status, 403)
        r, _ = self.post_mcp(t["access_token"], headers={"Origin": "https://claude.ai"})
        self.assertEqual(r.status, 200)
        r, _ = self.post_mcp("x" + t["access_token"])
        self.assertEqual(r.status, 401)
        self.assertIn('error="invalid_token"', r.getheader("WWW-Authenticate"))
        r, _ = self.c.req("GET", O.PATH, headers={"Authorization": "Bearer " + t["access_token"]})
        self.assertEqual((r.status, r.getheader("Allow")), (405, "POST"))
        r, _ = self.c.req("POST", O.PATH, b'{"jsonrpc":"2.0","id":1,"method":"tools/list"}', {"Content-Type": "application/json", "Origin": URL})
        self.assertEqual(r.status, 401)                                       # přihlášení do editoru k serveru MCP nestačí
        r, body = Client(self.app, HOST).req("GET", "/api/pages", headers={"Authorization": "Bearer " + t["access_token"]})
        self.assertEqual(r.status, 401)                                       # a token asistenta zase neotevře editor

    def test_connections_page_shows_and_ends_connections(self):
        r, _ = self.c.req("GET", CN.PAGE)
        self.assertEqual((r.status, r.getheader("Location")), (303, "/prihlaseni?dalsi=%2F_pripojeni"))
        jana, petr = self.connect(), self.connect("petr", "heslo-petra-123")
        self.post_mcp(jana["access_token"])
        r, body = self.c.req("GET", CN.PAGE)                                  # Petr je admin, vidí všechny
        self.assertEqual(r.status, 200)
        self.assertIn(URL + "/mcp", body)
        self.assertEqual(body.count(">Odpojit</button>"), 2)
        ids = {c["login"]: c["id"] for c in self.app.connect.oauth.links()}
        self.c.login("jana", "heslo-jany-123")
        r, body = self.c.req("GET", CN.PAGE)
        self.assertEqual(body.count(">Odpojit</button>"), 1)
        self.assertNotIn("Petr", body)
        r, body = self.c.req("GET", "/")
        self.assertEqual(body.count('href="/_pripojeni"'), 2)                 # horní lišta a patička pro telefon
        self.c.req("POST", CN.DISCONNECT, {"id": ids["petr"]}, {"Origin": URL})
        self.assertEqual(self.post_mcp(petr["access_token"])[0].status, 200)  # cizí připojení editor neukončí
        r, _ = self.c.req("POST", CN.DISCONNECT, {"id": ids["jana"]}, {"Origin": "https://evil.example"})
        self.assertEqual(r.status, 403)
        for bad in ("x", "", "-1", "9" * 30):
            r, _ = self.c.req("POST", CN.DISCONNECT, {"id": bad}, {"Origin": URL})
            self.assertEqual(r.status, 303)
        r, _ = self.c.req("POST", CN.DISCONNECT, {"id": ids["jana"]}, {"Origin": URL})
        self.assertEqual((r.status, r.getheader("Location")), (303, "/_pripojeni?odpojeno=1"))
        self.assertEqual(self.post_mcp(jana["access_token"])[0].status, 401)
        self.c.login("petr", "heslo-petra-123")
        self.c.req("POST", CN.DISCONNECT, {"id": ids["petr"]}, {"Origin": URL})
        r, body = self.c.req("GET", CN.PAGE)
        self.assertIn("Není připojený žádný asistent.", body)
        rows = [json.loads(x) for x in (self.tmp / "journal" / "audit.jsonl").read_text(encoding="utf-8").splitlines()]
        self.assertEqual([(x["action"], x["user"]) for x in rows if x["action"] != "mcp"],
                         [("mcp-connect", "jana"), ("mcp-connect", "petr"), ("mcp-disconnect", "jana"), ("mcp-disconnect", "petr")])

    def test_revoke_and_refresh_over_http(self):
        t = self.connect()
        r, body = self.c.req("POST", O.TOKEN, {"grant_type": "refresh_token", "refresh_token": t["refresh_token"], "client_id": "claude"})
        new = json.loads(body)
        self.assertEqual(self.post_mcp(new["access_token"])[0].status, 200)
        r, body = self.c.req("POST", O.TOKEN, {"grant_type": "refresh_token", "refresh_token": "neznamy"})
        self.assertEqual((r.status, json.loads(body)["error"]), (400, "invalid_grant"))
        r, _ = self.c.req("POST", O.REVOKE, {"token": new["refresh_token"]})
        self.assertEqual(r.status, 200)
        self.assertEqual(self.post_mcp(new["access_token"])[0].status, 401)


class OffTest(ServerCase):
    """Bez CMS_MCP editor o připojení neví."""

    def test_addresses_do_not_exist(self):
        for path in (O.PATH, CN.PAGE, O.AUTHORIZE, "/.well-known/oauth-protected-resource"):
            r, _ = self.c.req("GET", path)
            self.assertEqual((r.status, r.getheader("Location").split("?")[0]), (303, "/prihlaseni"), path)
        self.c.login("petr", "heslo-petra-123")
        for path in (O.PATH, CN.PAGE, O.AUTHORIZE, "/.well-known/oauth-protected-resource"):
            r, _ = self.c.req("GET", path)
            self.assertEqual(r.status, 404, path)
        r, _ = self.c.req("POST", O.PATH, b"{}", {"X-KE": "1", "Origin": URL})
        self.assertEqual(r.status, 404)
        r, body = self.c.req("GET", "/")
        self.assertNotIn("_pripojeni", body)

    def test_it_is_only_for_the_service_and_only_when_asked(self):
        with self.assertRaisesRegex(ValueError, "CMS_URL"):
            E.App(self.root, port=0, journal_dir=self.tmp / "j2", check_drift=False, mcp=True)
        env = {"CMS_URL": URL, "CMS_USERS": str(self.users_file), "CMS_JOURNAL": str(self.tmp / "j3")}
        with mock.patch.object(E.App, "__init__", return_value=None) as init:
            for value, on in ((None, False), ("", False), ("0", False), ("1", True)):
                E.app_from_env(dict(env, **({} if value is None else {"CMS_MCP": value})), self.root)
                self.assertIs(init.call_args.kwargs["mcp"], on, value)


if __name__ == "__main__":
    unittest.main()
