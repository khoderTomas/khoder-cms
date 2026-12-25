# -*- coding: utf-8 -*-
"""Rám editoru (frame.py, 0.8.0) nad kopií ukázkového webu: z každé obrazovky vede cesta do všech částí webu,
každá část má vlastní ikonu, kolekce se otevře vedle stránky, která její položky ukazuje, náhledy
v seznamu stránek, barvy stejné na každém webu, panel Změny podle částí a náhled uvnitř rámu.

  python -m unittest discover -s tests -t tests -p "test_frame.py"
"""
import base64
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
import urllib.parse
from pathlib import Path

CMS = Path(__file__).resolve().parents[1]
EXAMPLE = CMS / "example"
sys.path.insert(0, str(CMS))
# kopie ukázky nemá motor vedle sebe (cms/), její build ho najde takhle
os.environ["PYTHONPATH"] = str(CMS)
import app as W             # noqa: E402
import collection as CO     # noqa: E402
import editor as E          # noqa: E402
import frame as FR          # noqa: E402

ADMIN, EDITOR = ({"login": r, "name": r, "role": r} for r in ("admin", "editor"))
PARTS = ["stranky", "kolekce-kusy", "objednavky", "poptavky", "mereni"]
ITEM = "orechova-policka"


class PlainHost:
    """Hostitel s vlastním rámem (editor jako sekce administrace): stránku kreslí sám a o částech webu neví."""

    @staticmethod
    def ic(name, size=None, cls=""):
        return '<svg class="k-ic"><use href="#i-%s"/></svg>' % name

    @staticmethod
    def page(title, body, crumbs, metas):
        return "<!doctype html><title>%s</title>%s<main>%s</main>" % (
            title, "".join('<meta name="%s" content="%s">' % x for x in metas.items()), body)


class Case(unittest.TestCase):
    def site(self, change=None):
        """App nad kopií ukázky, change(text cms.toml) = jiné nastavení."""
        tmp = tempfile.TemporaryDirectory(prefix="cms-ram-", ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "web"
        shutil.copytree(EXAMPLE, self.root, ignore=shutil.ignore_patterns("__pycache__", ".cms"))
        if change:
            f = self.root / "cms.toml"
            old = f.read_text(encoding="utf-8")
            new = change(old)
            self.assertNotEqual(new, old)
            f.write_text(new, encoding="utf-8", newline="")
        app = E.App(self.root, check_drift=False)
        self.addCleanup(app.close)
        return app

    def get(self, web, path, user=ADMIN):
        path, _, q = path.partition("?")
        return web.handle("GET", web.base + path, urllib.parse.parse_qs(q, keep_blank_values=True), b"", user)

    def html(self, web, path, user=ADMIN):
        st, _, body = self.get(web, path, user)
        self.assertEqual(st, 200, path)
        return body.decode("utf-8")

    def post(self, web, name, user=ADMIN, **data):
        st, _, body = web.handle("POST", web.base + "/api/" + name, {}, json.dumps(data).encode("utf-8"), user)
        return st, json.loads(body)

    def save(self, web, op, **data):
        coll = CO.get(web.editor.site, "kusy")
        st, r = self.post(web, "collection", key="kusy", op=op, v=CO.version(CO.read(web.root, coll)[0]), **data)
        self.assertEqual(st, 200, r)
        return r

    def item(self, web, iid=ITEM):
        return next(x for x in CO.read(web.root, CO.get(web.editor.site, "kusy"))[1][CO.LIST] if x["id"] == iid)


def cut(section):
    """Změna cms.toml: bez sekce [section] a jejích podsekcí."""
    return lambda text: re.sub(r"(?ms)^\[%s[.\]].*?(?=^\[(?!%s\.)|\Z)" % (section, section), "", text)


class PartsTest(Case):
    """Části webu: každá obrazovka vede do všech, žádné dvě nemají stejnou ikonu."""

    SCREENS = [("/", "stranky"), ("/index?e=1", "stranky"), ("/kusy/%s?e=1" % ITEM, "kolekce-kusy"),
               ("/_objednavky", "objednavky"), ("/_poptavky", "poptavky"), ("/_mereni", "mereni")]

    def links(self, html):
        return re.findall(r'<a class="ke-part" href="([^"]*)" data-part="([^"]*)"( aria-current="page")?>', html)

    def test_every_screen_leads_to_every_part(self):
        web = self.site().web
        want = {p.key: p.href for p in FR.parts(web)}
        self.assertEqual(list(want), PARTS)
        for path, part in self.SCREENS:
            links = self.links(self.html(web, path))
            self.assertEqual({k: h for h, k, _ in links}, want, path)
            self.assertEqual([k for _, k, on in links if on], [part], path)             # otevřená část svítí
        for href in want.values():
            self.assertEqual(self.get(web, href.split("#")[0])[0], 200, href)

    def test_source_page_is_in_frame(self):
        html = self.html(self.site().web, "/kontakt?src=1")
        self.assertEqual(sorted(k for _, k, _ in self.links(html)), sorted(PARTS))

    def test_icon_does_not_repeat(self):
        ps = FR.parts(self.site().web)
        self.assertEqual(len({p.icon for p in ps}), len(ps))
        names = set(re.findall(r'<symbol id="i-([\w-]+)"', (E.STATIC / "icons.svg").read_text(encoding="utf-8")))
        used = {p.icon for p in ps} | {x for xs in FR.COLL_ICONS.values() for x in xs}
        self.assertEqual(used - names, set())

    def test_collections_without_icon_get_a_free_one(self):
        bare = ('\n[collections.%s]\nlabel = "%s"\nfile = "content/%s.json"\nstates = [["a", "A"]]\n'
                'fields = [{ key = "nazev", label = "Název" }]\n')
        app = self.site(lambda t: re.sub(r'(?m)^icon = "package".*\n', "", t)
                        + "".join(bare % (k, k, k) for k in ("reference", "tym", "cenik")))
        ps = FR.parts(app.web)
        self.assertEqual(len(ps), len(PARTS) + 3)
        self.assertEqual(len({p.icon for p in ps}), len(ps))

    def test_color_left_in_settings_does_nothing(self):
        # do verze 0.8.1 si web nastavoval svou barvu a barvu kolekce: zapomenutý klíč nesmí editor zastavit ani hlásit chybu
        old = self.site(lambda t: t.replace("[editor]\n", '[editor]\ncolor = "zelená"\n').replace('icon = "package"', 'color = "gold"\nicon = "package"')).web
        web = self.site().web
        self.assertEqual(FR.parts(old), FR.parts(web))
        self.assertEqual(old.messages, web.messages)
        self.assertEqual(self.get(old, "/_admin/brand.css")[2], self.get(web, "/_admin/brand.css")[2])

    def test_parts_follow_modules_and_role(self):
        self.assertEqual([p.key for p in FR.parts(self.site(cut("measurement")).web)], PARTS[:-1])
        self.assertEqual([p.key for p in FR.parts(self.site(cut("inquiries")).web)], [k for k in PARTS if k != "poptavky"])

    def test_own_frame_gets_row_of_parts(self):
        w = self.site().web
        web = W.Web(w.editor, w.publisher, PlainHost(), base="/web", check_drift=False)
        for path, part in self.SCREENS:
            html = self.html(web, path)
            links = self.links(html)
            self.assertEqual([k for _, k, _ in links], PARTS, path)
            self.assertTrue(all(h.startswith("/web/") for h, _, _ in links), path)
            self.assertEqual([k for _, k, on in links if on], [part], path)
            self.assertIn("/web/_admin/frame.css?v=", html, path)
            if "?e=1" not in path:                      # úprava stránky má i u něj rám editoru
                self.assertIn('<div class="ke-links"', html, path)

    def test_own_frame_gets_icons_it_does_not_have(self):
        # administrace má vlastní sadu ikon a o nových ikonách motoru neví, prázdné místo v tlačítku by nikdo nehlásil
        class Host(PlainHost):
            @staticmethod
            def sprite():
                return '<svg><symbol id="ke-i-pencil"></symbol><symbol id="ke-i-inbox"></symbol></svg>'
        w = self.site().web
        web = W.Web(w.editor, w.publisher, Host(), base="/web", check_drift=False)
        for path, prefix in (("/", "i-"), ("/index?e=1", "ke-i-")):
            html = self.html(web, path)
            used = set(re.findall(r'href="#%s([a-z0-9-]+)"' % prefix, html))
            ids = re.findall(r'<symbol id="%s([a-z0-9-]+)"' % prefix, html)
            self.assertIn("cloud-upload", used, path)
            self.assertEqual(used - set(ids) - {"pencil", "inbox"}, set(), path)
            self.assertEqual(len(ids), len(set(ids)), path)
        own = self.html(w, "/")
        self.assertEqual(own.count('<symbol id="i-pencil"'), 1)                  # samostatný editor má jednu sadu

    def test_page_list_brings_its_styles(self):
        # hostitel s vlastním rámem host.css nenačítá
        w = self.site().web
        web = W.Web(w.editor, w.publisher, PlainHost(), base="/web", check_drift=False)
        for path in ("/", "/index?src=1"):
            self.assertIn('<link rel="stylesheet" href="/web/_admin/pages.css?v=', self.html(web, path), path)

    def test_own_frame_with_single_part_has_no_row(self):
        app = self.site(lambda t: cut("collections")(cut("shop")(cut("inquiries")(cut("measurement")(t)))))
        w = app.web
        self.assertEqual([p.key for p in FR.parts(w)], ["stranky"])
        html = self.html(W.Web(w.editor, w.publisher, PlainHost(), base="/web", check_drift=False), "/")
        self.assertNotIn("ke-links", html)

    def test_log_out_is_in_the_frame_only_with_login(self):
        web = self.site().web
        self.assertNotIn("Odhlásit se", self.html(web, "/"))
        self.assertIn('action="/odhlasit"', FR.rail(web, "stranky", "/odhlasit"))

    def test_page_in_editing_may_send_only_the_log_out_form(self):
        # formulář na stránce webu nesmí z úprav nic odeslat, zvlášť ne do administrace, která editor hostí
        w = self.site().web
        for web, sends in ((w, "none"), (W.Web(w.editor, w.publisher, PlainHost(), base="/web", check_drift=False), "none")):
            self.assertIn("form-action '%s'" % sends, self.get(web, "/kontakt?e=1")[1]["Content-Security-Policy"])
        w.host.logout = lambda: "/odhlasit"
        st, headers, body = self.get(w, "/kontakt?e=1")
        self.assertIn("form-action 'self'", headers["Content-Security-Policy"])
        self.assertIn('action="/odhlasit"', body.decode("utf-8"))


class HomeTest(Case):
    """Stránka, vedle které se otevře seznam kolekce."""

    def mark(self, web, slug, ids):
        f = web.root / web.editor.page_rel(slug)
        f.write_text(f.read_text(encoding="utf-8").replace("</main>", "".join('<p data-kus="%s"></p>' % i for i in ids) + "</main>"),
                     encoding="utf-8", newline="")

    def test_listing_shows_the_collection(self):
        web = self.site().web
        self.assertEqual(CO.home(web.editor, CO.get(web.editor.site, "kusy")), "hotove-kusy")

    def test_items_of_the_menu_do_not_count(self):
        web = self.site().web
        coll = CO.get(web.editor.site, "kusy")
        for slug in web.editor.registry():
            self.mark(web, slug, [ITEM])
        self.assertEqual(CO.home(web.editor, coll), "hotove-kusy")

    def test_listing_wins_over_home_page_with_the_same_items(self):
        web = self.site().web
        coll = CO.get(web.editor.site, "kusy")
        self.mark(web, "index", [x["id"] for x in CO.shown_items(web.editor, coll)])
        self.assertEqual(CO.home(web.editor, coll), "hotove-kusy")

    def test_without_mark_it_is_the_home_page(self):
        web = self.site(lambda t: re.sub(r'(?m)^mark = .*\n', "", t)).web
        self.assertEqual(CO.home(web.editor, CO.get(web.editor.site, "kusy")), "index")

    def test_broken_data_do_not_take_the_frame_down(self):
        web = self.site().web
        (web.root / "content/kusy.json").write_text('{"polozky": [', encoding="utf-8")
        self.assertIn("ke-rail", self.html(web, "/"))
        self.assertEqual([p.key for p in FR.parts(web)], PARTS)

    def test_item_page_opens_its_form(self):
        web = self.site().web
        self.assertEqual(CO.item_of(web.editor, "kusy/" + ITEM), ("kusy", ITEM, "Ořechová polička"))
        self.assertIsNone(CO.item_of(web.editor, "kontakt"))
        html = self.html(web, "/kusy/%s?e=1" % ITEM)
        self.assertIn('<meta name="ke-item"', html)
        self.assertNotIn('<meta name="ke-item"', self.html(web, "/kontakt?e=1"))


class GoneTest(Case):
    """Adresa úpravy stránky, která v úpravách není (vrácené přidání, smazal ji někdo jiný): správce neskončí mimo editor."""

    def gone(self, web, path):
        st, headers, _ = self.get(web, path)
        self.assertEqual(st, 303, path)
        return headers["Location"]

    def test_undone_item_leads_to_its_listing(self):
        w = self.site().web
        hosted = W.Web(w.editor, w.publisher, PlainHost(), base="/web", check_drift=False)
        r = self.save(w, "add", stav="k-mani", item={"fields": {"nazev": "Nová lavice"}})
        page = "/" + r["where"][r["id"]]
        self.assertIn('<meta name="ke-item"', self.html(w, page + "?e=1"))
        self.assertEqual(self.post(w, "undo", id=r["entry"])[0], 200)
        for web in (w, hosted):
            self.assertEqual(self.gone(web, page + "?e=1"), web.base + "/hotove-kusy?e=1&neni=kusy/nova-lavice#kolekce-kusy")
            self.assertEqual(self.get(web, page)[0], 404)       # náhled bez editoru

    def test_other_page_leads_to_the_list(self):
        w = self.site().web
        for web in (w, W.Web(w.editor, w.publisher, PlainHost(), base="/web", check_drift=False)):
            for q in ("e=1", "src=1"):
                self.assertEqual(self.gone(web, "/stara?" + q), web.base + "/?neni=stara")
            self.assertEqual(self.get(web, "/stara")[0], 404)

    def test_address_does_not_get_into_the_header_as_it_is(self):
        web = self.site().web
        for path, name in (("/složka/čaj", "slo%C5%BEka/%C4%8Daj"), ("/a\r\nSet-Cookie: x=1&y#z", "a%0D%0ASet-Cookie%3A%20x%3D1%26y%23z")):
            self.assertEqual(self.gone(web, path + "?e=1"), "/?neni=" + name)


class ListTest(Case):
    """Seznam stránek: pořadí a náhledy."""

    def test_home_first_and_error_page_last(self):
        slugs = [p["slug"] for p in self.site().web.pages()]
        self.assertEqual((slugs[0], slugs[-1]), ("index", "404"))
        self.assertEqual(slugs[1:-1], sorted(slugs[1:-1]))

    def test_item_has_its_photo_and_listing_the_icon_of_its_part(self):
        web = self.site().web
        marks = FR.page_marks(web)
        photo = self.item(web)["fotky"][0]["src_male"]
        self.assertEqual(marks["kusy/" + ITEM], (photo, "package"))
        self.assertEqual(marks["hotove-kusy"], (None, "package"))
        self.assertNotIn("kontakt", marks)
        self.assertIn('<img class="k-thumb" src="/%s"' % photo, self.html(web, "/"))

    def test_deleted_item_keeps_no_photo(self):
        web = self.site().web
        f = web.root / "content/kusy.json"
        data = json.loads(f.read_text(encoding="utf-8"))
        next(x for x in data["polozky"] if x["id"] == ITEM)["smazano"] = "2026-12-24"
        f.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        self.assertEqual(FR.page_marks(web)["kusy/" + ITEM], (None, "package"))


class ColorsTest(Case):
    """Barvy editoru: na každém webu stejné, nad stránkou webu jen v prvcích editoru."""

    def test_kit_gets_colors_of_the_editor(self):
        web = self.site().web
        css = self.get(web, "/_admin/brand.css")[2].decode("utf-8")
        self.assertIn(":root {", css)
        self.assertIn("--accent: var(--ke-yellow);", css)
        over = self.get(web, "/_admin/brand-ui.css")[2].decode("utf-8")         # nad stránkou webu jen v prvcích editoru
        self.assertIn(".ke-ui {", over)
        self.assertNotIn(":root", over)

    def test_every_variable_has_a_value(self):
        # překlep nebo smazaná proměnná nechá prvek bez barvy a nikdo to nehlásí
        text = FR.brand_css() + "".join(f.read_text(encoding="utf-8") for f in sorted(E.STATIC.glob("*.*")) if f.suffix in (".css", ".js"))
        used = set(re.findall(r"var\((--ke-[\w-]+)\)", text))
        self.assertIn("--ke-yellow", used)
        self.assertEqual({v for v in used if not re.search(r"%s['\"]?\s*[:,]" % v, text)}, set())

    def test_text_on_the_frame_is_readable(self):
        color = dict(re.findall(r"(--ke-\w+): (#[0-9A-F]{6});", (E.STATIC / "frame.css").read_text(encoding="utf-8")))

        def light(name):
            c = [int(color[name][i:i + 2], 16) / 255 for i in (1, 3, 5)]
            r, g, b = (x / 12.92 if x <= .04045 else ((x + .055) / 1.055) ** 2.4 for x in c)
            return .2126 * r + .7152 * g + .0722 * b + .05
        for back in ("--ke-yellow", "--ke-amber", "--ke-soft", "--ke-tint"):
            self.assertGreaterEqual(light(back) / light("--ke-ink"), 7, back)
        self.assertGreaterEqual(light("--ke-yellow") / light("--ke-graphite"), 7)           # Publikovat pod myší


class StylesTest(Case):
    """Co musí sedět mezi Pythonem, CSS a editor.js."""

    def test_wide_window_is_the_same_everywhere(self):
        self.assertIn("@media %s {" % FR.WIDE, (E.STATIC / "frame.css").read_text(encoding="utf-8"))
        self.assertIn("var WIDE = '%s';" % FR.WIDE, (E.STATIC / "editor.js").read_text(encoding="utf-8"))
        self.assertIn('canvas.css?v=', self.html(self.site().web, "/index?e=1"))
        self.assertIn('media="%s"' % FR.WIDE, self.html(self.site().web, "/index?e=1"))

    def test_missing_style_of_the_web_does_not_stop_editing(self):
        # cms.toml [editor] css ukazuje na soubor, který v repu není: úprava jede dál bez něj
        web = self.site(lambda t: t.replace("[editor]\n", '[editor]\ncss = "build/editor.css"\n')).web
        self.assertNotIn("site.css", self.html(web, "/index?e=1"))
        (web.root / "build/editor.css").write_text("body { color: red }", encoding="utf-8")
        self.assertIn("/_admin/site.css?v=", self.html(web, "/index?e=1"))
        self.assertEqual(self.get(web, "/_admin/site.css")[2], b"body { color: red }")

    def test_frames_over_the_page_let_clicks_through(self):
        # rám sdíleného menu, tooltip a obal hlášek leží nad stránkou a klik propouští (.ke-region, .ke-tip, .k-toasts mají
        # pointer-events: none): pravidlo pro celý kořen je proto bez váhy, s #keRoot > * by menu nešlo na počítači upravit
        css = (E.STATIC / "canvas.css").read_text(encoding="utf-8")
        self.assertIn(":where(#keRoot > *) { pointer-events: auto; }", css)
        self.assertNotRegex(css, r"#keRoot > \* \{[^}]*pointer-events")

    def test_publish_stays_in_the_bottom_bar(self):
        # lišta na telefonu se posouvá bez posuvníku: Publikovat v ní drží vpravo vždy, ne podle počtu dlaždic. Za částmi
        # webu stojí skrytá mezera, podmínka na jedinou pořadovou dlaždici proto u sedmi částí neplatila
        css = (E.STATIC / "frame.css").read_text(encoding="utf-8")
        self.assertRegex(css, r"\n\.ke-rail > \.ke-part--publish \{ position: sticky; right: 0; ")
        self.assertIn("\n.ke-rail:has(> .ke-part:nth-child(n+9)) .ke-part {", css)

    def test_outline_lies_where_its_color_is_readable(self):
        # obrys má barvu textu: u bloku s vlastním pozadím (bílý text na tlačítku) by vedle něj splynul se stránkou.
        # Rám z panelu Další texty pozadí nezná, má tmavou i světlou čáru
        css = (E.STATIC / "editor.css").read_text(encoding="utf-8")
        self.assertIn("\nbody.ke-edit .ke-plate { outline-offset: -3px !important; }", css)
        self.assertIn("classList.toggle('ke-plate'", (E.STATIC / "editor.js").read_text(encoding="utf-8"))
        self.assertRegex(css, r"\.ke-xt-mark \{[^}]*solid var\(--ke-ink\);[^}]*box-shadow: [^;}]*var\(--surface\)")

    def test_frame_rules_do_not_touch_the_page(self):
        # frame.css leží nad stránkou webu: každé pravidlo musí začínat prvkem editoru, ne obecnou značkou webu
        css = re.sub(r"/\*.*?\*/", "", (E.STATIC / "frame.css").read_text(encoding="utf-8"), flags=re.S)
        css = re.sub(r"@font-face\s*\{.*?\}", "", css, flags=re.S)
        css, n = re.subn(r":root \{( --ke-\w+: #[0-9A-F]{6};)+ \}", "", css)        # barvy editoru, na :root nic jiného
        self.assertEqual(n, 1)
        for sel in re.findall(r"(?:^|[{}])\s*([^{}@]+)\{", css):
            for one in re.split(r",(?![^()]*\))", sel):
                self.assertRegex(one.strip(), r"\bke-", sel)


class ChangesTest(Case):
    """Panel Změny: co se změnilo, u které části webu a co z toho půjde do popisu publikace."""

    def test_item_edit_says_what_changed(self):
        web = self.site().web
        it = dict(self.item(web))
        fields = {f["key"]: it.get(f["key"], "") for f in CO.get(web.editor.site, "kusy").fields}
        self.save(web, "update", id=ITEM, item={"fields": dict(fields, cena="2590"), "fotky": it["fotky"]})
        x = web.changes()["replaces"][0]
        self.assertEqual(x["label"], "Hotové kusy · Ořechová polička (úprava)")
        self.assertEqual(x["diffs"], [{"label": "Cena", "before": "2390 Kč", "after": "2590 Kč"}])
        self.assertEqual(x["part"], {"label": "Hotové kusy", "icon": "package"})
        self.save(web, "state", id=ITEM, stav="prodano")
        x = web.changes()["replaces"]
        x = next(e for e in x if e["diffs"][0]["label"] == "Stav")
        self.assertEqual(x["label"], "Hotové kusy · Ořechová polička (přesun do Prodané)")
        self.assertEqual(x["diffs"], [{"label": "Stav", "before": "K mání", "after": "Prodané"}])

    def test_photo_changes_are_named(self):
        coll = CO.get(self.site().web.editor.site, "kusy")
        def ph(name, alt=""):
            return {"src": name, "src_male": name, "alt": alt}
        def photos(a, b):
            return [(d["before"], d["after"]) for d in CO._diffs(coll, {"fotky": a}, {"fotky": b}) if d["label"] == "Fotky"]
        one, two = ph("a"), ph("b")
        self.assertEqual(photos([one], [one]), [])
        self.assertEqual(photos([], [one]), [("0 fotek", "1 fotka")])
        self.assertEqual(photos([one], [one, two]), [("1 fotka", "2 fotky")])
        self.assertEqual(photos([one, two], [two, one]), [("", "jiné pořadí")])
        self.assertEqual(photos([one], [ph("a", "popisek")]), [("", "jiné popisky")])
        self.assertEqual(photos([one], [two]), [("", "vyměněné")])

    def test_message_names_items(self):
        web = self.site().web
        self.save(web, "state", id=ITEM, stav="prodano")
        entries = web.editor.journal.unpublished()
        self.assertEqual(web.publisher.default_message(entries), "content: Hotové kusy · Ořechová polička (přesun do Prodané)")
        entries = [{"slug": "index", "files": []}] + entries
        self.assertEqual(web.publisher.default_message(entries),
                         "content: úpravy textů na homepage a Hotové kusy · Ořechová polička (přesun do Prodané)")
        self.assertIn(" a další úpravy", web.publisher.default_message(entries * 3))

    def test_page_has_the_icon_from_the_list(self):
        self.assertEqual(W.page_look("index", "handbuilt", {}), (None, "house"))
        self.assertEqual(W.page_look("obchodni-podminky", "owner", {}), (None, "lock"))
        self.assertEqual(W.page_look("kontakt", "handbuilt", {}), (None, "file-text"))
        self.assertEqual(W.page_look("hotove-kusy", "generated", {"hotove-kusy": (None, "package")}), (None, "package"))


class PreviewTest(Case):
    """Náhled uvnitř rámu editoru."""

    def test_preview_reports_its_address_only_in_the_frame(self):
        html = self.html(self.site().web, "/kontakt")
        self.assertEqual(html.count(">Upravit texty</a>"), 1)                       # otevřený samostatně má cestu zpátky
        self.assertIn("if (parent !== self)", html)
        self.assertIn("parent.postMessage({kePreview: location.pathname}", html)
        js = (E.STATIC / "editor.js").read_text(encoding="utf-8")
        self.assertIn("e.source !== ", js)                                          # zpráva jen z vlastního rámu

    def test_editor_loads_the_next_page_of_the_frame(self):
        """Rám běží v sandboxu bez původu. Na stránku, na kterou by šel sám, prohlížeč přihlášení nepošle, takže si ji
        vyžádá od editoru: odkazy skript náhledu, přechody webu skriptem odpověď app.frame_login."""
        self.assertIn("parent.postMessage({keGo: ", self.html(self.site().web, "/kontakt"))
        st, headers, body = W.frame_login()
        script = re.search(r"<script>(.*?)</script>", body.decode("utf-8")).group(1)
        csp = headers["Content-Security-Policy"]
        self.assertEqual(st, 401)
        self.assertIn("{keLogin: ", script)
        self.assertLess(script.index("replaceState"), script.index("postMessage"))      # tatáž adresa s #… by se nenačetla
        self.assertIn("'sha256-%s'" % base64.b64encode(hashlib.sha256(script.encode("utf-8")).digest()).decode("ascii"), csp)
        self.assertIn("frame-ancestors 'self'", csp)
        js = (E.STATIC / "editor.js").read_text(encoding="utf-8")
        for name in ("kePreview", "keGo", "keLogin"):
            self.assertIn("typeof m.%s === 'string'" % name, js)

    @unittest.skipIf(shutil.which("node") is None, "bez Node")
    def test_editor_reads_an_address_like_the_server(self):
        """Odkaz webu může mít lomítko na konci, .html i znaky zapsané přes %. Stránku podle něj najde editor i server."""
        web = self.site().web
        pages = web.editor.registry()
        slugs = {"/": "index", "/kontakt": "kontakt", "/kontakt/": "kontakt", "/kontakt.html": "kontakt", "/%6Bontakt": "kontakt",
                 "/kusy/orechova-policka/": "kusy/orechova-policka", "/neni%20tady/": "neni%20tady", "/100%": "100%"}
        js = re.search(r"\n  function slugAt\(path\) \{.*?\n  \}\n", (E.STATIC / "editor.js").read_text(encoding="utf-8"), re.S).group(0)
        for base in ("", "/web"):
            run = "var SLUG = 'index', BASE = %s, PAGES = %s;%sprocess.stdout.write(JSON.stringify(%s.map(slugAt)))" % (
                json.dumps(base), json.dumps(dict.fromkeys(pages, 1)), js, json.dumps([base + path for path in slugs]))
            r = subprocess.run(["node", "-e", run], capture_output=True, timeout=30)
            self.assertEqual((r.returncode, r.stderr, json.loads(r.stdout)), (0, b"", list(slugs.values())))
        for path, slug in slugs.items():
            if path != "/" and slug in pages:
                self.assertEqual(self.html(web, urllib.parse.unquote(path)), self.html(web, "/" + slug), path)

    def test_files_with_scripts_stay_in_the_sandbox(self):
        """HTML a SVG webu mimo pages.json: vložené do stránky přes <iframe> by jinak směly volat API editoru."""
        web = self.site().web
        for name in ("kalkulacka.html", "assets/graf.svg", "assets/pismo.woff2"):
            (web.root / "www" / name).write_text("<script>fetch('/api/pages')</script>", encoding="utf-8")
        for path, csp in (("/kalkulacka.html", W.SANDBOX), ("/assets/graf.svg", W.SANDBOX), ("/assets/pismo.woff2", None),
                          ("/assets/style.css", None)):
            st, headers, _ = self.get(web, path)
            self.assertEqual((st, headers.get("Content-Security-Policy")), (200, csp), path)

    def test_fonts_load_in_the_sandbox(self):
        web = self.site().web
        (web.root / "www/assets/pismo.woff2").write_bytes(b"wOF2")
        st, headers, _ = self.get(web, "/assets/pismo.woff2")
        self.assertEqual((st, headers.get("Access-Control-Allow-Origin")), (200, "*"))
        for path in ("/", "/kontakt", "/kontakt?e=1", "/api/pages", "/api/status", "/_admin/editor.js", "/_poptavky"):
            self.assertNotIn("Access-Control-Allow-Origin", self.get(web, path)[1], path)      # nic, co patří editoru


if __name__ == "__main__":
    unittest.main()
