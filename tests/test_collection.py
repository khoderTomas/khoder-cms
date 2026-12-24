# -*- coding: utf-8 -*-
"""Kolekce položek v editoru (collection.py, 0.3.0) nad kopií ukázkového webu (kolekce Hotové kusy):
nastavení, fotky, akce panelu, stránky z generátoru, Vrátit, klik do textu na stránce kusu, smazání
publikovaného kusu a publikace s fotkami. Mazání souboru v journalu.

  python -m unittest discover -s tests -t tests -p "test_collection.py"
"""
import base64
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import urllib.parse
from pathlib import Path
from unittest import mock

CMS = Path(__file__).resolve().parents[1]
EXAMPLE = CMS / "example"
sys.path.insert(0, str(CMS))
# kopie ukázky nemá motor vedle sebe (cms/), její build ho najde takhle
os.environ["PYTHONPATH"] = str(CMS)
import adapter as AD        # noqa: E402
import apply as A           # noqa: E402
import blocks as B          # noqa: E402
import collection as CO     # noqa: E402
import htmltext as H        # noqa: E402
import publish as P         # noqa: E402
from fail import Fail       # noqa: E402
from journal import Journal  # noqa: E402

AD.load(EXAMPLE)
GIT_ENV = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.com", "GIT_COMMITTER_NAME": "t",
           "GIT_COMMITTER_EMAIL": "t@example.com", "GIT_CONFIG_NOSYSTEM": "1"}
PHOTO = (EXAMPLE / "www" / "assets" / "img" / "skrine-600.webp").read_bytes()     # WebP 600 px
SMALL = (EXAMPLE / "www" / "assets" / "img" / "masiv-400.webp").read_bytes()
DATA = "content/kusy.json"


def b64(b):
    return base64.b64encode(b).decode("ascii")


def git(cwd, *args):
    return subprocess.run(["git", *args], cwd=cwd, env=dict(os.environ, **GIT_ENV), check=True, capture_output=True,
                          text=True, encoding="utf-8").stdout.strip()


def copy_example(test):
    tmp = Path(tempfile.mkdtemp(prefix="cms-kolekce-"))
    test.addCleanup(shutil.rmtree, tmp, True)
    shutil.copytree(EXAMPLE, tmp / "work", ignore=shutil.ignore_patterns("__pycache__", ".cms"))
    return tmp / "work"


def git_site(test):
    if not shutil.which("git"):
        test.skipTest("bez gitu")
    work = copy_example(test)
    git(work, "init", "-q", "-b", "main")
    git(work, "add", "-A")
    git(work, "commit", "-q", "-m", "ukázka")
    git(work.parent, "clone", "-q", "--bare", str(work), "origin.git")
    git(work, "remote", "add", "origin", str(work.parent / "origin.git"))
    git(work, "fetch", "-q", "origin")
    git(work, "branch", "-q", "--set-upstream-to=origin/main", "main")
    return work


def build_ok(root, *args):
    p = subprocess.run([sys.executable, "build/build.py", *args], cwd=root, capture_output=True, text=True,
                       encoding="utf-8", env=dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONDONTWRITEBYTECODE="1"))
    return p.returncode == 0 and "BUILD OK" in p.stdout, p.stdout + p.stderr


class JournalDeleteTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="cms-journal-"))
        self.addCleanup(shutil.rmtree, self.root, True)
        (self.root / "a.txt").write_bytes(b"A")
        self.j = Journal(self.root, self.root / ".journal")

    def test_none_deletes_and_undo_restores(self):
        e = self.j.write({"a.txt": None, "sub/b.bin": b"B"}, label="x")
        self.assertFalse((self.root / "a.txt").exists())
        self.assertEqual((self.root / "sub/b.bin").read_bytes(), b"B")
        self.assertIsNone(next(f for f in e["files"] if f["path"] == "a.txt")["after"])
        self.assertEqual(self.j.stale_files(), [])
        self.j.undo(e["id"])
        self.assertEqual((self.root / "a.txt").read_bytes(), b"A")
        self.assertFalse((self.root / "sub/b.bin").exists())

    def test_recover_finishes_pending_delete(self):
        e = self.j._begin({"a.txt": None}, {"label": "x"})
        (self.root / "a.txt").unlink()
        self.j.recover()
        self.assertEqual(self.j.get(e["id"])["state"], "done")


class ImageTest(unittest.TestCase):
    def test_webp_and_jpeg_headers(self):
        self.assertEqual(CO.image_info(PHOTO)[:1], ("webp",))
        self.assertEqual(max(CO.image_info(PHOTO)[1:]), 600)
        vp8x = b"RIFF\0\0\0\0WEBPVP8X" + b"\0" * 8 + (1999).to_bytes(3, "little") + (999).to_bytes(3, "little")
        self.assertEqual(CO.image_info(vp8x), ("webp", 2000, 1000))
        bits = (800 - 1) | ((600 - 1) << 14)
        vp8l = b"RIFF\0\0\0\0WEBPVP8L\0\0\0\0\x2f" + bits.to_bytes(4, "little") + b"\0" * 8
        self.assertEqual(CO.image_info(vp8l), ("webp", 800, 600))
        jpeg = (b"\xff\xd8\xff\xe0\x00\x04ab\xff\xc0\x00\x11\x08" + (900).to_bytes(2, "big") + (1600).to_bytes(2, "big")
                + b"\x03" + b"\0" * 9)
        self.assertEqual(CO.image_info(jpeg), ("jpeg", 1600, 900))
        for bad in (b"GIF89a" + b"\0" * 40, b"<svg></svg>" * 4):
            with self.assertRaises(CO.CollectionError):
                CO.image_info(bad)

    def test_slug_and_id(self):
        self.assertEqual(CO.slugify("Hořčicová šála"), "horcicova-sala")
        self.assertEqual(CO.new_id("Hořčicová šála", {"horcicova-sala", "horcicova-sala-2"}), "horcicova-sala-3")


class ConfigTest(unittest.TestCase):
    def test_example_collection(self):
        c = CO.collections(AD.Site(EXAMPLE))["kusy"]
        self.assertEqual((c.label, c.prefix, c.page_rel("x"), c.title), ("Hotové kusy", "foto/kusy", "www/kusy/x.html", "nazev"))
        self.assertEqual([s for s, _ in c.states], ["k-mani", "prodano"])

    def test_invalid_config(self):
        base = {"file": "d.json", "media": "www/foto", "states": [["a", "A"]], "fields": [{"key": "nazev"}]}
        for bad, msg in (({"media": "foto"}, "podsložka"), ({"page": "www/x.html", "source": "g.py"}, "{id}"),
                         ({"page": "www/{id}.html"}, "source"), ({"states": []}, "states"),
                         ({"fields": [{"key": "id"}]}, "key"), ({"fields": [{"key": "a", "type": "obrazek"}]}, "type")):
            with self.assertRaisesRegex(CO.CollectionError, msg.replace("{", "\\{").replace("}", "\\}")):
                CO.Collection("k", dict(base, **bad), "www")

    def test_site_without_collections(self):
        site = AD.Site(EXAMPLE, {"deploy": {"source": "www"}})
        self.assertEqual(CO.config_metas(site), {})
        with self.assertRaises(Fail):
            CO.get(site, "kusy")


class FieldTest(unittest.TestCase):
    """Čísla a rozměry: co člověk do panelu napíše a co z toho je v datech."""

    def test_number(self):
        for typed, decimals, unit, want in (
                ("2 390 Kč", 0, "Kč", "2390"), ("2.390", 0, "Kč", "2390"), ("1.234.567", 0, "", "1234567"), ("007", 0, "", "7"),
                ("3,20", 1, "kg", "3.2"), ("3.2 KG", 1, "kg", "3.2"), ("0,5", 1, "", "0.5"), ("5,0", 0, "", "5"),
                ("2.390", 2, "", None), ("3,25", 1, "kg", None), ("1,5", 0, "", None), ("12x", 0, "", None), ("-5", 0, "", None)):
            self.assertEqual(CO.number(typed, decimals, unit), want, typed)

    def test_size(self):
        for typed, want in (("62 × 22 × 20", "62 × 22 × 20"), ("62x22,5X20 cm", "62 × 22.5 × 20"), ("62 cm x 22 cm x 20 cm", "62 × 22 × 20"),
                            ("62*22*20", "62 × 22 × 20"), ("62 22 20", "62 × 22 × 20"), ("62 × 22", None), ("62 × 22 × 0", None),
                            ("velký", None)):
            self.assertEqual(CO.size(typed), want, typed)

    def test_config(self):
        base = {"file": "d.json", "states": [["a", "A"]], "fields": [{"key": "nazev"}]}
        c = CO.Collection("k", dict(base, tool=False), "www")                   # bez media je kolekce bez fotek
        self.assertEqual((c.media, c.max_photos, c.tool, c.meta()["photos"]), (None, 0, False, None))
        self.assertEqual(CO.clean_item(c, {"fields": {"nazev": "X"}, "fotky": [{"src": "x", "src_male": "x"}]}), {"nazev": "X"})
        with self.assertRaisesRegex(CO.CollectionError, "media"):
            CO.Collection("k", dict(base, photos={"max": 3}), "www")
        with self.assertRaisesRegex(CO.CollectionError, "decimals 0 až 3"):
            CO.Collection("k", dict(base, fields=[{"key": "cena", "type": "number", "decimals": 4}]), "www")


class PanelTest(unittest.TestCase):
    def setUp(self):
        self.root = copy_example(self)
        self.ed = A.Editor(self.root, journal_dir=self.root.parent / "journal")

    def panel(self):
        return CO.panel(self.ed, "kusy")

    def save(self, op, **d):
        return CO.save(self.ed, "kusy", op, dict(d, v=self.panel()["v"]))

    def stage(self):
        return CO.stage_photo(self.ed, CO.get(self.ed.site, "kusy"), b64(PHOTO), b64(SMALL))

    def manifest(self):
        return json.loads((self.root / "content/pages.json").read_text(encoding="utf-8"))

    def test_panel_lists_live_items(self):
        p = self.panel()
        self.assertEqual(p["counts"], {"k-mani": 3, "prodano": 1})
        self.assertEqual(p["collection"]["label"], "Hotové kusy")
        self.assertEqual([x["id"] for x in p["items"]][0], "orechova-policka")

    def test_add_with_photo_builds_page_and_undo_removes_all(self):
        ph = self.stage()
        self.assertRegex(ph["src"], r"^foto/kusy/[0-9a-f]{16}-1600\.webp$")
        r = self.save("add", stav="k-mani", item={"fields": {"nazev": "Jasanový stolek", "material": "Jasan",
                                                             "popis": "Malý stolek.\n\nDruhý odstavec."},
                                                  "fotky": [ph]})
        self.assertTrue(r["ok"], r)
        self.assertEqual(r["id"], "jasanovy-stolek")
        self.assertEqual(r["items"][0]["id"], "jasanovy-stolek")       # nový kus na začátek svého stavu
        self.assertEqual(r["items"][0]["fotky"][0]["alt"], "Jasanový stolek")
        page = self.root / "www/kusy/jasanovy-stolek.html"
        html = page.read_text(encoding="utf-8")
        self.assertIn('<h1 data-kus="nazev">Jasanový stolek</h1>', html)
        self.assertIn('<p data-kus="popis">Druhý odstavec.</p>', html)
        self.assertIn('<header class="site-header">', html)              # build vyplnil hlavičku
        self.assertIn("/kusy/jasanovy-stolek", (self.root / "www/hotove-kusy.html").read_text(encoding="utf-8"))
        self.assertEqual(self.manifest()["kusy/jasanovy-stolek"]["kind"], "generated")
        foto = self.root / "www" / ph["src"]
        self.assertEqual(foto.read_bytes(), PHOTO)
        self.assertEqual(list((self.root.parent / "journal" / "upload").iterdir()), [])
        self.assertIn("kusy/jasanovy-stolek", r["pages"])
        self.assertEqual(r["warnings"], [])     # odkaz na fotku z téhož zápisu kontrola nehlásí
        ok, out = build_ok(self.root)
        self.assertTrue(ok, out)
        self.assertIn("0 souborů aktualizováno", out)                    # editor zapsal, co build napíše
        e = self.ed.journal.unpublished()[-1]
        self.assertEqual((e["kind"], e["collection"]), ("replace", "kusy"))
        self.assertEqual(e["label"], "Hotové kusy · Jasanový stolek (přidání)")
        self.ed.undo(e["id"])
        self.assertFalse(page.exists())
        self.assertFalse(foto.exists())
        self.assertNotIn("kusy/jasanovy-stolek", self.manifest())

    def test_photos_from_site_data_with_any_name_do_not_block_panel(self):
        # kolekce převzatá z dat webu: fotka s vlastním jménem a úvodním lomítkem
        data = json.loads((self.root / "content/kusy.json").read_text(encoding="utf-8"))
        first = data["polozky"][0]
        old = self.root / "www" / first["fotky"][0]["src"]
        (old.parent / "skrin-1.webp").write_bytes(old.read_bytes())
        first["fotky"][0]["src"] = "/foto/kusy/skrin-1.webp"
        (self.root / "content/kusy.json").write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        other = data["polozky"][1]["id"]
        r = self.save("state", id=other, stav="prodano")
        self.assertTrue(r["ok"], r)
        r = self.save("update", id=first["id"], item={"fields": {"nazev": "Skříň"}})
        self.assertTrue(r["ok"], r)
        bad = dict(first["fotky"][0], src="/foto/../assets/img/masiv.webp")
        with self.assertRaises(CO.Fail):
            self.save("update", id=first["id"], item={"fields": {"nazev": "Skříň"}, "fotky": [bad]})

    def test_published_photo_with_diacritics_is_kept(self):
        # in_head čte cesty gitu bez uvozovek: publikovaná fotka s diakritikou se při odebrání nemaže
        self.root = git_site(self)
        self.ed = A.Editor(self.root, journal_dir=self.root.parent / "journal")
        data = json.loads((self.root / "content/kusy.json").read_text(encoding="utf-8"))
        first = data["polozky"][0]
        old = self.root / "www" / first["fotky"][0]["src"]
        new = old.parent / "skříň-1.webp"
        new.write_bytes(old.read_bytes())
        first["fotky"][0]["src"] = "foto/kusy/skříň-1.webp"
        (self.root / "content/kusy.json").write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        git(self.root, "add", "-A")
        git(self.root, "commit", "-q", "-m", "foto")
        r = self.save("update", id=first["id"], item={"fields": {"nazev": "Skříň"}, "fotky": []})
        self.assertTrue(r["ok"], r)
        self.assertTrue(new.exists())

    def test_update_state_and_order(self):
        r = self.save("update", id="kuchynsky-ostruvek-z-jasanu", stav="prodano",
                      item={"fields": {"nazev": "Ostrůvek z jasanu", "rozmer": ""}})
        it = next(x for x in r["items"] if x["id"] == "kuchynsky-ostruvek-z-jasanu")
        self.assertEqual((it["nazev"], it["stav"], it["rozmer"]), ("Ostrůvek z jasanu", "prodano", ""))
        self.assertEqual(len(it["fotky"]), 2)                            # fotky beze změny, když nepřišly
        self.assertEqual(r["counts"], {"k-mani": 2, "prodano": 2})
        html = (self.root / "www/kusy/kuchynsky-ostruvek-z-jasanu.html").read_text(encoding="utf-8")
        self.assertIn("Prodáno.", html)
        r = self.save("state", id="kuchynsky-ostruvek-z-jasanu", stav="k-mani")
        self.assertEqual(r["counts"], {"k-mani": 3, "prodano": 1})
        ids = ["dubova-skrin-s-posuvnymi-dvermi", "kuchynsky-ostruvek-z-jasanu", "orechova-policka"]
        r = self.save("order", stav="k-mani", ids=ids)
        self.assertEqual([x["id"] for x in r["items"] if x["stav"] == "k-mani"], ids)
        listing = (self.root / "www/hotove-kusy.html").read_text(encoding="utf-8")
        self.assertLess(listing.index("dubova-skrin"), listing.index("kuchynsky-ostruvek"))
        ok, out = build_ok(self.root, "--verify")
        self.assertTrue(ok, out)

    def test_delete_unpublished_removes_page_photos_and_manifest_row(self):
        it = next(x for x in self.panel()["items"] if x["id"] == "renovovana-komoda-po-babicce")
        r = self.save("delete", id=it["id"])
        self.assertNotIn(it["id"], [x["id"] for x in r["items"]])
        self.assertFalse((self.root / "www/kusy/renovovana-komoda-po-babicce.html").exists())
        self.assertNotIn("kusy/renovovana-komoda-po-babicce", self.manifest())
        self.assertFalse((self.root / "www" / it["fotky"][0]["src"]).exists())
        ok, out = build_ok(self.root, "--verify")
        self.assertTrue(ok, out)

    def test_refuses_stale_missing_required_and_foreign_photo(self):
        with self.assertRaises(Fail) as cm:
            CO.save(self.ed, "kusy", "state", {"v": "jina", "id": "renovovana-komoda-po-babicce", "stav": "k-mani"})
        self.assertEqual(cm.exception.code, "stale")
        with self.assertRaises(Fail) as cm:
            self.save("add", item={"fields": {"nazev": "  "}})
        self.assertEqual(cm.exception.code, "required")
        with self.assertRaises(Fail):
            self.save("add", item={"fields": {"nazev": "X"}, "fotky": [{"src": "assets/img/skrine.webp",
                                                                       "src_male": "assets/img/skrine-600.webp"}]})
        with self.assertRaises(Fail) as cm:
            CO.stage_photo(self.ed, CO.get(self.ed.site, "kusy"), b64(b"GIF89a" + b"\0" * 40), b64(SMALL))
        self.assertEqual(cm.exception.code, "photo")
        big = b"RIFF\0\0\0\0WEBPVP8X" + b"\0" * 8 + (2999).to_bytes(3, "little") + (999).to_bytes(3, "little")
        with self.assertRaisesRegex(Fail, "nejvýš 1600"):
            CO.stage_photo(self.ed, CO.get(self.ed.site, "kusy"), b64(big), b64(SMALL))

    def test_price_weight_and_size_from_panel(self):
        iid = "kuchynsky-ostruvek-z-jasanu"
        page = self.root / "www/kusy" / (iid + ".html")
        self.assertNotIn('data-prodej="product"', page.read_text(encoding="utf-8"))
        r = self.save("update", id=iid, item={"fields": {"cena": "18 900 Kč", "hmotnost": "4,50", "balik": "60x40x35 cm"}})
        it = next(x for x in r["items"] if x["id"] == iid)
        self.assertEqual((it["cena"], it["hmotnost"], it["balik"]), ("18900", "4.5", "60 × 40 × 35"))
        self.assertEqual(r["warnings"], [])
        html = page.read_text(encoding="utf-8")
        self.assertIn('data-prodej="product"', html)                     # s cenou jde kus koupit
        self.assertIn("18&nbsp;900&nbsp;Kč", html)
        ok, out = build_ok(self.root, "--verify")
        self.assertTrue(ok, out)
        for fields, code in (({"cena": "dohodou"}, "number"), ({"hmotnost": "4,55"}, "number"), ({"balik": "60 × 40"}, "size")):
            with self.assertRaises(Fail) as cm:
                self.save("update", id=iid, item={"fields": fields})
            self.assertEqual((cm.exception.code, cm.exception.status), (code, 422))
        self.save("update", id=iid, item={"fields": {"cena": ""}})
        self.assertNotIn('data-prodej="product"', page.read_text(encoding="utf-8"))

    def test_shipping_price_reaches_order_page_and_pieces(self):
        pages = ["kusy/dubova-skrin-s-posuvnymi-dvermi", "kusy/orechova-policka", "objednavka"]
        before = {p: (self.root / "www" / (p + ".html")).read_bytes() for p in pages}
        v = CO.panel(self.ed, "doprava")["v"]
        r = CO.save(self.ed, "doprava", "update", {"v": v, "id": "osobni-odber", "item": {"fields": {"cena": "50"}}})
        self.assertEqual((r["ok"], r["pages"], r["warnings"]), (True, sorted(pages), []))
        self.assertIn('"price":"50.00"', (self.root / "www/objednavka.html").read_text(encoding="utf-8"))
        self.assertIn("50&nbsp;Kč", (self.root / "www/kusy/dubova-skrin-s-posuvnymi-dvermi.html").read_text(encoding="utf-8"))
        self.assertIn("Po–Pá 7–16&nbsp;hodin", (self.root / "www/objednavka.html").read_text(encoding="utf-8"))
        ok, out = build_ok(self.root, "--verify")
        self.assertTrue(ok, out)
        self.ed.undo(r["entry"])
        self.assertEqual({p: (self.root / "www" / (p + ".html")).read_bytes() for p in pages}, before)

    def test_click_edit_on_item_page_writes_collection_data(self):
        slug = "kusy/renovovana-komoda-po-babicce"
        src = self.ed.read_page(slug)
        b = next(x for x in B.blocks(src) if H.norm(B.block_text(src, x)).startswith("Komodu jsme"))
        ann = B.annotate(src)
        inner = next(x for x in B.blocks(ann) if x.n == b.n).inner(ann)
        r = self.ed.save_block(slug, b.n, b.hash(src), B.page_hash(src), inner.replace("vyspravili", "pečlivě vyspravili"))
        self.assertTrue(r.get("ok"), r)
        data = json.loads((self.root / DATA).read_text(encoding="utf-8"))
        it = next(x for x in data["polozky"] if x["id"] == "renovovana-komoda-po-babicce")
        self.assertIn("pečlivě vyspravili", it["popis"])
        self.assertNotIn(AD.PIN, self.ed.read_page(slug))


class PublishedTest(unittest.TestCase):
    """Kus, jehož stránka je v HEAD: smazání ho nechá v datech jako „už není v nabídce“."""

    def test_delete_published_keeps_gone_page_with_noindex(self):
        work = git_site(self)
        ed = A.Editor(work, journal_dir=work.parent / "journal")
        v = CO.panel(ed, "kusy")["v"]
        r = CO.save(ed, "kusy", "delete", {"v": v, "id": "renovovana-komoda-po-babicce"})
        self.assertEqual(r["counts"]["prodano"], 0)
        data = json.loads((work / DATA).read_text(encoding="utf-8"))
        self.assertTrue(next(x for x in data["polozky"] if x["id"] == "renovovana-komoda-po-babicce")["smazano"])
        html = (work / "www/kusy/renovovana-komoda-po-babicce.html").read_text(encoding="utf-8")
        self.assertIn('<meta name="robots" content="noindex">', html)
        self.assertIn("už v&nbsp;nabídce není", html)
        self.assertNotIn("renovovana-komoda", (work / "www/hotove-kusy.html").read_text(encoding="utf-8"))
        self.assertTrue((work / "www/foto/kusy").is_dir() and any((work / "www/foto/kusy").iterdir()))
        subprocess.run([sys.executable, "build/sitemap.py"], cwd=work, capture_output=True, check=True)
        self.assertNotIn("renovovana-komoda", (work / "www/sitemap.xml").read_text(encoding="utf-8"))

    def test_publish_new_item_with_photo_deploys_page_and_photo(self):
        work = git_site(self)
        target = work.parent / "web"
        target.mkdir()
        toml = work / "cms.toml"
        text = toml.read_text(encoding="utf-8").replace('path = "/var/www/example"', 'path = "%s"' % target.as_posix())
        text = text.replace('pages_field = "output"\n', 'pages_field = "output"\nstate = "%s"\n'
                            % (work.parent / "state.json").as_posix())
        text = text.replace('sitemap_file = "www/sitemap.xml"\n', 'sitemap_file = "www/sitemap.xml"\ndeploy = "direct"\n')
        toml.write_text(text, encoding="utf-8")
        git(work, "commit", "-q", "-am", "deploy do složky")
        git(work, "push", "-q", "origin", "main")
        with mock.patch.dict(os.environ, dict(GIT_ENV, CMS_DEPLOY_SSH="")):
            ed = A.Editor(work, journal_dir=work.parent / "journal")
            coll = CO.get(ed.site, "kusy")
            ph = CO.stage_photo(ed, coll, b64(PHOTO), b64(SMALL))
            v = CO.panel(ed, "kusy")["v"]
            r = CO.save(ed, "kusy", "add", {"v": v, "stav": "k-mani",
                                            "item": {"fields": {"nazev": "Jasanový stolek"}, "fotky": [ph]}})
            self.assertTrue(r["ok"], r)

            def fetch(url):
                path = urllib.parse.urlsplit(url).path.strip("/") or "index"
                f = target / ("%s.html" % path)
                return (200, f.read_text(encoding="utf-8")) if f.is_file() else (404, "")
            pub = P.Publisher(work, ed.journal, site=ed.site, fetch=fetch, work_dir=work.parent / "wt")
            st = pub.run("Nový kus")
        self.assertEqual(st["state"], "done", json.dumps(st, ensure_ascii=False, indent=1))
        self.assertIn("Jasanový stolek", (target / "kusy/jasanovy-stolek.html").read_text(encoding="utf-8"))
        self.assertEqual((target / ph["src"]).read_bytes(), PHOTO)
        self.assertIn("kusy/jasanovy-stolek", git(work.parent / "origin.git", "show", "main:content/pages.json"))
        self.assertEqual(ed.journal.unpublished(), [])


if __name__ == "__main__":
    unittest.main()
