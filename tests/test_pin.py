# -*- coding: utf-8 -*-
"""Ruční přepis (adapter.PIN): text, který editor neumí zapsat do zdroje (zamčená oblast, prvek zamčený
adaptérem, text, který build skládá, smazaný pevný prvek v textu z dat), se uloží přímo do stránky.
Editor ho neodmítne; nic nezapíše, jen když build webu přepis nerespektuje (úkol pro adaptér).

Testovací web: stránka index s oblastí ceníku, kterou build plní z content/data.json (rodina „cenik“
odemčená, bloky se upravují v datech) a s citací zamčenou podle id."""
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import adapter as AD    # noqa: E402
import apply as A       # noqa: E402
import blocks as B      # noqa: E402
import classify as C    # noqa: E402

ADAPTER = r'''
import contextlib
import html
import json
import re
import threading

import adapter as CA

HONOR = True                                    # test přepíná: build respektuje ruční přepis
WHY = "Ceník plní build z content/data.json."
START, END = "<!-- CENIK -->", "<!-- /CENIK -->"
_P = re.compile(r"<p\b[^>]*>.*?</p>", re.S)


class Rules(CA.Rules):
    atom_attrs = frozenset({"data-cs"})
    lock_ids = {"citace": "Citace klienta, mění se jen se souhlasem klienta."}
    value_markup = ((re.compile(r"\{limit\}"), "atom"),)
    unlocked = frozenset({"cenik"})

    def regions(self, src):
        a, z = src.find(START), src.find(END)
        return [(a + len(START), z, WHY)] if a >= 0 and z > a else []

    def region_source(self, why):
        return ("cenik", []) if why == WHY else None


class Site(CA.Site):
    rules = Rules()
    contract = CA.CONTRACT
    _local = threading.local()

    def data_files(self):
        return ["content/data.json"]

    @contextlib.contextmanager
    def overlay(self, files):
        prev = getattr(self._local, "files", None)
        self._local.files = dict(prev or {}, **(files or {}))
        try:
            yield
        finally:
            self._local.files = prev

    def data(self):
        files = getattr(self._local, "files", None) or {}
        text = files.get("content/data.json")
        if text is None:
            text = (self.root / "content" / "data.json").read_text(encoding="utf-8")
        return json.loads(text)

    def inject(self, src, slug, sources=None):
        d = self.data()
        new = ["<p>%s</p>" % html.escape(d["intro"]),
               '<p class="cena">Cena: %s Kč</p>' % html.escape(d["price"]),
               "<p>%s</p>" % html.escape(d["note"]).replace("{limit}", '<span data-cs="limit">500</span>')]
        a, z = src.find(START) + len(START), src.find(END)
        old = _P.findall(src[a:z])
        if HONOR:
            new = [old[i] if i < len(old) and CA.PIN in old[i].split(">", 1)[0] else p for i, p in enumerate(new)]
        return src[:a] + "\n" + "\n".join(new) + "\n" + src[z:]
'''

PAGE = """<!doctype html>
<html lang="cs"><head><title>Ceník</title></head>
<body>
<main>
<h1>Ceník služeb</h1>
<blockquote id="citace"><p>Skvělá práce, doporučuji.</p></blockquote>
<section>
<!-- CENIK -->
<!-- /CENIK -->
</section>
</main>
</body>
</html>
"""


class PinTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="cms-pin-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        prev = AD.RULES
        self.addCleanup(AD.install, prev)
        (self.tmp / "build").mkdir()
        (self.tmp / "content").mkdir()
        (self.tmp / "www").mkdir()
        (self.tmp / "build" / "pin_test_adapter.py").write_text(ADAPTER, encoding="utf-8")
        (self.tmp / "cms.toml").write_text('[deploy]\nsource = "www"\nsite = "https://www.example.com"\n'
                                           'pages = "content/pages.json"\n\n[editor]\n'
                                           'adapter = "build/pin_test_adapter.py"\n', encoding="utf-8")
        (self.tmp / "content" / "pages.json").write_text(json.dumps(
            {"index": {"kind": "handbuilt", "output": "www/index.html", "source": "www/index.html"}}), encoding="utf-8")
        (self.tmp / "content" / "data.json").write_text(json.dumps(
            {"intro": "Ceník platí od ledna.", "price": "100", "note": "Doprava zdarma nad {limit} Kč."},
            ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        self.ed = A.Editor(self.tmp, journal_dir=self.tmp / ".cms" / "journal")
        self.mod = sys.modules["pin_test_adapter"]
        self.mod.HONOR = True
        self.addCleanup(setattr, self.mod, "HONOR", True)
        (self.tmp / "www" / "index.html").write_text(self.ed.site.inject(PAGE, "index"), encoding="utf-8", newline="")

    def block(self, text):
        src = self.ed.read_page("index")
        return src, next(b for b in B.blocks(src) if text in B.block_text(src, b))

    def save(self, text, fn, confirm=False):
        src, b = self.block(text)
        bl, extra = C.blocks(src)
        ann = B.annotate(src, bl, extra)
        inner = next(x for x in B.blocks(ann) if x.n == b.n).inner(ann)
        r = self.ed.save_block("index", b.n, b.hash(src), B.page_hash(src), fn(inner))
        if confirm and r.get("confirm"):
            r = self.ed.save_block("index", b.n, b.hash(src), B.page_hash(src), fn(inner), confirm=r["confirm"])
        return r

    def test_edit_view_offers_locked_and_unmapped_blocks(self):
        src = self.ed.read_page("index")
        pv = self.ed.provenance("index")
        bl, extra = C.blocks(src, prov=pv)
        quote = next(b for b in bl if "doporučuji" in B.block_text(src, b))
        price = next(b for b in bl if "Cena:" in B.block_text(src, b))
        self.assertIsNone(quote.lock)
        self.assertIn("data-ke-pin=", extra[quote.n])
        self.assertIn("data-ke-pin=", extra[price.n])      # „Cena: 100 Kč“ skládá build, v datech není
        ann = B.annotate(src, bl, extra)
        self.assertNotIn("data-ke-lock", ann)

    def test_mapped_text_still_goes_to_data(self):
        r = self.save("Ceník platí", lambda s: s.replace("od ledna", "od února"))
        self.assertTrue(r.get("ok"), r)
        self.assertNotIn("pinned", r)
        self.assertIn("od února", (self.tmp / "content" / "data.json").read_text(encoding="utf-8"))

    def test_locked_block_is_saved_as_pin_after_confirm(self):
        r = self.save("doporučuji", lambda s: s.replace("Skvělá", "Výborná"))
        self.assertIn("confirm", r, r)
        r = self.save("doporučuji", lambda s: s.replace("Skvělá", "Výborná"), confirm=True)
        self.assertTrue(r.get("ok") and r.get("pinned"), r)
        page = self.ed.read_page("index")
        self.assertIn('<p %s="">Výborná práce, doporučuji.</p>' % AD.PIN, page)
        # další úprava už ručního přepisu se nepotvrzuje
        r = self.save("doporučuji", lambda s: s.replace("Výborná", "Pečlivá"))
        self.assertTrue(r.get("ok"), r)
        self.assertIn("Pečlivá práce", self.ed.read_page("index"))
        self.ed.undo(r["entry"])
        self.assertIn("Výborná práce", self.ed.read_page("index"))

    def test_unmapped_text_is_saved_as_pin_and_build_keeps_it(self):
        r = self.save("Cena:", lambda s: s.replace("Cena: 100 Kč", "Cena dohodou"), confirm=True)
        self.assertTrue(r.get("ok") and r.get("pinned"), r)
        page = self.ed.read_page("index")
        self.assertIn("Cena dohodou", page)
        self.assertEqual(self.ed.site.inject(page, "index"), page)       # build ruční přepis nechá
        self.assertIn('"price": "100"', (self.tmp / "content" / "data.json").read_text(encoding="utf-8"))

    def test_deleted_atom_in_data_text_is_saved_as_pin(self):
        def drop(s):
            a = s.index("<span")
            z = s.index("</span>") + len("</span>")
            return s[:a] + "pět set" + s[z:]
        r = self.save("Doprava zdarma", drop, confirm=True)
        self.assertTrue(r.get("ok") and r.get("pinned"), r)
        page = self.ed.read_page("index")
        self.assertIn("Doprava zdarma nad pět set Kč.", page)
        self.assertNotIn('data-cs="limit"', page)

    def test_build_ignoring_pin_writes_nothing(self):
        self.mod.HONOR = False
        before = self.ed.read_page("index")
        with self.assertRaises(A.Fail) as cm:
            self.save("Cena:", lambda s: s.replace("Cena: 100 Kč", "Cena dohodou"), confirm=True)
        self.assertEqual(cm.exception.code, "pin")
        self.assertEqual(self.ed.read_page("index"), before)


if __name__ == "__main__":
    unittest.main()


class PublishPinTest(unittest.TestCase):
    def test_generated_page_with_pin_is_merged_as_source(self):
        import publish as PB
        tmp = Path(tempfile.mkdtemp(prefix="cms-pinpub-"))
        self.addCleanup(shutil.rmtree, tmp, True)
        (tmp / "a.html").write_text('<p %s="">x</p>' % AD.PIN, encoding="utf-8")
        (tmp / "b.html").write_text("<p>x</p>", encoding="utf-8")
        self.assertTrue(PB._has_pin(tmp / "a.html"))
        self.assertFalse(PB._has_pin(tmp / "b.html"))
        self.assertFalse(PB._has_pin(tmp / "chybi.html"))


class SvgTextTest(unittest.TestCase):
    """Text v SVG jde v Dalších textech vyprázdnit i přepsat na číslo (prvek z panelu nezmizí)."""

    def test_svg_text_number_and_empty(self):
        nl = chr(10)
        page = nl.join(['<!doctype html>', '<html lang="cs"><head><title>T</title></head>', '<body>', '<main>',
                        '<h1>Graf</h1>', '<svg viewBox="0 0 10 10"><text x="1" y="1">Popisek grafu</text></svg>',
                        '</main>', '</body>', '</html>', ''])
        tmp = Path(tempfile.mkdtemp(prefix="cms-svg-"))
        self.addCleanup(shutil.rmtree, tmp, True)
        prev = AD.RULES
        self.addCleanup(AD.install, prev)
        (tmp / "content").mkdir()
        (tmp / "www").mkdir()
        (tmp / "cms.toml").write_text('[deploy]\nsource = "www"\nsite = "https://www.example.com"\n'
                                      'pages = "content/pages.json"\n', encoding="utf-8")
        (tmp / "content" / "pages.json").write_text(json.dumps(
            {"index": {"kind": "handbuilt", "output": "www/index.html", "source": "www/index.html"}}), encoding="utf-8")
        (tmp / "www" / "index.html").write_text(page, encoding="utf-8", newline="")
        ed = A.Editor(tmp, journal_dir=tmp / ".cms" / "journal")
        old = "Popisek grafu"
        for new in ("120", ""):
            src = ed.read_page("index")
            x = next(n for n in ed.attr_nodes("index", src) if C.ATTR_TEXT in n.names)
            r = ed.save_attrs("index", [{"i": x.i, "a": C.ATTR_TEXT, "old": old, "new": new}])
            self.assertTrue(r.get("ok"), r)
            self.assertIn('<text x="1" y="1">%s</text>' % new, ed.read_page("index"))
            old = new



class DiscardPinTest(unittest.TestCase):
    """Zahodit ruční přepis generované stránky vrátí stránku do stavu poslední publikace."""

    def _generated_site(self, tmp):
        NL = chr(10)
        ADAPTER = NL.join([
            "import re",
            "import adapter as CA",
            "NL = chr(10)",
            "TEMPLATE = NL.join(['<!doctype html>', '<html lang=\"cs\"><head><title>G</title></head>', '<body>', '<main>', '<h1>Nadpis</h1>', '<p>%s</p>', '</main>', '</body>', '</html>', ''])",
            "class Rules(CA.Rules):",
            "    pass",
            "class Site(CA.Site):",
            "    rules = Rules()",
            "    contract = CA.CONTRACT",
            "    def scripts(self):",
            "        return ['build/gen.py']",
            "    def generate(self, overrides=None, scripts=None):",
            "        overrides = overrides or {}",
            "        script = overrides.get('build/gen.py') or (self.root / 'build' / 'gen.py').read_text(encoding='utf-8')",
            "        text = re.search('TEXT = \"([^\"]*)\"', script).group(1)",
            "        page = overrides.get('www/g.html')",
            "        if page is None:",
            "            pp = self.root / 'www' / 'g.html'; page = pp.read_text(encoding='utf-8') if pp.exists() else ''",
            "        out = TEMPLATE % text",
            "        m = re.search('<p data-cms-pin=\"\">.*?</p>', page)",
            "        if m:",
            "            out = re.sub('<p>.*?</p>', lambda _: m.group(0), out, count=1)",
            "        return True, '', {'g': out}",
            ""])
        for d in ("build", "content", "www"):
            (tmp / d).mkdir()
        (tmp / "build" / "pin_discard_adapter.py").write_text(ADAPTER, encoding="utf-8")
        (tmp / "build" / "gen.py").write_text('TEXT = "Puvodni text ze skriptu."' + NL, encoding="utf-8")
        (tmp / "cms.toml").write_text(NL.join(['[deploy]', 'source = "www"', 'site = "https://www.example.com"',
                                               'pages = "content/pages.json"', '', '[editor]',
                                               'adapter = "build/pin_discard_adapter.py"', '']), encoding="utf-8")
        (tmp / "content" / "pages.json").write_text(json.dumps(
            {"g": {"kind": "generated", "output": "www/g.html", "source": "build/gen.py"}}), encoding="utf-8")
        (tmp / ".gitignore").write_text(NL.join([".cms/", "__pycache__/", ""]), encoding="utf-8")
        ed = A.Editor(tmp, journal_dir=tmp / ".cms" / "journal")
        ok, err, out = ed.site.generate({}, ["build/gen.py"])
        (tmp / "www" / "g.html").write_text(out["g"], encoding="utf-8", newline="")
        return ed

    def test_discard_generated_pin_restores_head(self):
        import subprocess
        import publish as PB
        tmp = Path(tempfile.mkdtemp(prefix="cms-pin-discard-"))
        self.addCleanup(shutil.rmtree, tmp, True)
        prev = AD.RULES
        self.addCleanup(AD.install, prev)
        ed = self._generated_site(tmp)
        for c in (["init", "-q"], ["add", "-A"], ["-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "init"]):
            subprocess.run(["git", *c], cwd=tmp, check=True)
        head = ed.read_page("g")

        src = ed.read_page("g")
        block = next(b for b in B.blocks(src) if "Puvodni" in B.block_text(src, b))
        new_inner = "Rucni prepis od majitele."
        r = ed._save_pinned("g", src, block, new_inner, None, "tok", "test")
        r = ed._save_pinned("g", src, block, new_inner, "tok", "tok", "test")
        self.assertTrue(r.get("pinned"), r)
        c = PB.discard(ed, "g")
        d = PB.discard(ed, "g", confirm=c["confirm"])
        self.assertTrue(d.get("ok"), d)
        page = ed.read_page("g")
        self.assertEqual(page, head)
        self.assertEqual(ed.journal.unpublished_files(), [])
        self.assertEqual(subprocess.run(["git", "status", "--porcelain"], cwd=tmp, capture_output=True, text=True).stdout.strip(), "")

    def test_discard_second_edit_of_published_pin_restores_head(self):
        import subprocess
        import publish as PB
        tmp = Path(tempfile.mkdtemp(prefix="cms-pin-discard2-"))
        self.addCleanup(shutil.rmtree, tmp, True)
        prev = AD.RULES
        self.addCleanup(AD.install, prev)
        ed = self._generated_site(tmp)

        def git(*c):
            subprocess.run(["git", *c], cwd=tmp, check=True)
        git("init", "-q")
        git("add", "-A")
        git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "init")
        src = ed.read_page("g")
        block = next(b for b in B.blocks(src) if "Puvodni" in B.block_text(src, b))
        self.assertTrue(ed._save_pinned("g", src, block, "Prvni prepis.", "tok", "tok", "test").get("pinned"))
        git("add", "-A")
        git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "publish pin")
        ed.journal.mark_published([e["id"] for e in ed.journal.entries() if e["state"] == "done"], "x")
        head = ed.read_page("g")
        src = ed.read_page("g")
        block = next(b for b in B.blocks(src) if "Prvni" in B.block_text(src, b))
        self.assertTrue(ed.save_block("g", block.n, block.hash(src), B.page_hash(src), "Druhy prepis.").get("ok"))
        c = PB.discard(ed, "g")
        self.assertTrue(PB.discard(ed, "g", confirm=c["confirm"]).get("ok"))
        self.assertEqual(ed.read_page("g"), head)
