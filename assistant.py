# -*- coding: utf-8 -*-
"""Editor očima AI asistenta (Claude, ChatGPT): co smí číst, jak se úprava připraví a jak se uloží jako koncept.
Nástroje MCP nad ním má mcp.py.

Editor     apply.Editor omezený na to, co asistent smí. Pracuje vždycky s rolí editor a bez odemčených stránek, takže
           menu, patičku, zamčené stránky a údaje o firmě motor odmítne sám, i když se připojil admin. Text, který by
           se musel od zdroje odpojit (ruční přepis), odmítne taky. Zdroj stránky, texty mimo bloky, odemčení,
           zahození ani publikace tu nejsou.
Příprava   projde stejnou cestou jako uložení z editoru (stejný build a kontrola webu), jen journal nic nezapíše
           (Ledger). Vrátí znění před a po, dotčené stránky, varování a kód platný PLAN_S sekund.
Hranice    se měří na tom, co by se opravdu zapsalo (Assistant._result), ne na cestě, kterou úprava jde: zamčená stránka, menu
           a patička ani údaje o firmě se nesmí změnit, ani když jde o text sdílený s jinou stránkou.
Uložení    chce kód i celé nové znění, aby ho člověk viděl v dialogu, kterým zápis v asistentovi potvrzuje. Znění se
           proto skládá z toho, co se opravdu zapíše, ne z toho, co asistent poslal. Změnil se od přípravy některý ze
           souborů, nebo vychází jiný výsledek, nezapíše se nic. Víc bloků se uloží buď všechno, nebo nic, a to pod
           jedním zámkem, takže mezi ně nevstoupí publikace ani jiný uživatel. Záznam v journalu nese
           via = {login, client, links}: podle loginu smí asistent vrátit jen vlastní úpravu, links jsou nové odkazy.

Text bloku se asistentovi ukazuje jako jednoduché značky: <strong>, <em>, <a href>, <br> a ostatní prvky s číslem id,
které musí zůstat. Pevný prvek (ikona, cena z dat) je <pevny id="3">2 390 Kč</pevny>. to_text a to_html převádějí tam
a zpět, cokoli navíc to_html odmítne.
"""
import collections
import html
import json
import re
import secrets
import threading
import time
import unicodedata
from html.parser import HTMLParser

import adapter as AD
import apply as A
import blocks as B
import classify as C
import collection as CO
import frame as FR
import htmltext as H
import login as L
import replace as R
import seo as S
from journal import sha

PLAN_S = 30 * 60            # jak dlouho platí připravená úprava
MAX_PLANS = 50              # kolik připravených úprav drží paměť
MAX_PAGE = 40_000           # znaků textu stránky v jedné odpovědi, další část vrátí parametr od
MAX_CHANGES = 100           # kolik nepublikovaných úprav vypíše zmeny
JOINERS = "\u00ad\u200c\u200d"   # neviditelné, ale poctivé: měkké dělení slova a spojovače (emoji, některá písma)
ENTRY = re.compile(r"\d{8}-\d{6}-[0-9a-f]{6}", re.A)
BLOCK = re.compile(r"(\d{1,6})\.([0-9a-f]{12})", re.A)
FIXED = "pevny"
NEW = ("strong", "em", "b", "i", "a")
CLICKABLE = ("a", "button")   # uvnitř nich odkaz být nemůže
KINDS = {"p": "odstavec", "li": "položka seznamu", "a": "odkaz nebo tlačítko", "button": "tlačítko", "summary": "otázka",
         "td": "buňka tabulky", "th": "záhlaví tabulky", "figcaption": "popisek fotky", "label": "popisek pole",
         "blockquote": "citace", "dt": "pojem", "dd": "vysvětlení", "legend": "nadpis skupiny polí"}

ONLY_HUMAN = "Tohle asistent nemění, upraví to jen člověk v editoru."
WHY_OWNER = "Zamčená stránka. " + ONLY_HUMAN
WHY_PART = "Menu a patička jsou na všech stránkách. " + ONLY_HUMAN
WHY_ENTITY = "Údaje o firmě jsou na všech stránkách. " + ONLY_HUMAN
WHY_PIN = "Text skládá build z dat nebo ze skriptu a uložení by ho od nich odpojilo. " + ONLY_HUMAN
WHY_COMMENT = "Text nese značku buildu. " + ONLY_HUMAN
TRY_ITEM = " Jestli jde o údaj položky z kolekce, změň ho nástrojem pripravit_polozku."
WHY_OWNERS = "Úprava by změnila i zamčené stránky (%s). " + ONLY_HUMAN + TRY_ITEM
WHY_FRAME = "Úprava by změnila i menu nebo patičku (%s). " + ONLY_HUMAN + TRY_ITEM
WHY_HIT = "Hledaný text je na stránce i v menu nebo patičce, nahrazení by je změnilo. Text stránky změň nástrojem pripravit_text."
STALE = "Web se od přípravy změnil, nic se neuložilo. Načti si aktuální znění a připrav úpravu znovu."


class Refused(Exception):
    """Asistent to udělat nemůže: věta pro něj (co se stalo a co dál)."""


# ── texty bloků ──
def _visible(text):
    return "".join({"&": "&amp;", "<": "&lt;", ">": "&gt;", "\u2060": ""}.get(c, c) for c in text)


def _label(src, node):
    """Čím je pevný prvek poznat: jeho text, nebo popisek obrázku."""
    return H.norm(src[node.s:node.e]) or H.norm(node.attrs.get("alt", ""))


def to_text(src, block, ids=True):
    """Text bloku pro asistenta. ids=False = znění pro člověka: bez čísel prvků, pevný prvek jen svým textem."""
    by, out = {k: e for k, e, _ in block.elems}, []
    for key, _ in H.orig_units(src, block):
        if key == H.WS:
            out.append(" ")
        elif isinstance(key, str):
            out.append(_visible(key))
        elif key[0] == "br":
            out.append("<br>")
        elif key[0] == "a":
            label = _visible(_label(src, by[key[1]]))
            out.append('<%s id="%d">%s</%s>' % (FIXED, key[1], label, FIXED) if ids else label)
        elif key[0] in "se" and (ids or by[key[1]].tag in NEW):
            tag, href = by[key[1]].tag, by[key[1]].attrs.get("href")
            out.append("</%s>" % tag if key[0] == "e" else "<%s%s%s>" % (
                tag, ' id="%d"' % key[1] if ids else "", ' href="%s"' % html.escape(href) if tag == "a" and href else ""))
    return "".join(out).strip()


def _whole(src, block):
    """Blok po úpravě ve stránce src, celý. Odstavec, jehož nové znění je jediný odkaz, blocks.py rozpadne na blok toho
    odkazu a z něj samotného by odkaz vidět nebyl; proto zpátky na prvek ve stejné hloubce, jako měl původní."""
    def depth(node):
        return 0 if node.parent is None else 1 + depth(node.parent)
    node = next(b.node for b in B.blocks(src) if b.n == block.n)
    while depth(node) > depth(block.node):
        node = node.parent
    if node.tag != block.node.tag:
        raise Refused("Úprava změnila strukturu stránky, nic se neuložilo.")
    whole = B.Block(block.n, node, None)
    B._elems(node, whole.elems)
    return whole


def _added(src, block, cand, whole):
    """Prvky, které blok whole ve stránce cand proti původnímu bloku přibral: ([adresy nových odkazů], [ostatní značky,
    které to_text člověku neukáže])."""
    def tags(s, b, seen):
        return collections.Counter(s[e.s:e.se] for _, e, atom in b.elems if e.tag != "br" and (not atom and e.tag in NEW) == seen)
    links, was = [], tags(src, block, True)
    for _, e, atom in whole.elems:
        raw = cand[e.s:e.se]
        if e.tag == "a" and not atom:
            if was[raw]:
                was[raw] -= 1
            else:
                links.append(e.attrs.get("href", ""))
    return links, sorted((tags(cand, whole, False) - tags(src, block, False)).elements())


def _has_comment(src, block):
    return any(isinstance(k, tuple) and k[0] == "c" for k, _ in H.orig_units(src, block))


class _Reader(HTMLParser):
    """Nové znění od asistenta → HTML, jaké vrací editační pohled (data-ke-t, data-ke-atom). Co nezná, odmítne."""

    def __init__(self, src, block):
        super().__init__(convert_charrefs=True)
        self.src = src
        self.elems = {k: e for k, e, atom in block.elems if not atom and e.tag != "br"}
        self.atoms = {k: e for k, e, atom in block.elems if atom}
        self.out, self.stack, self.used, self.fixed, self.inside = [], [], [], [], None     # stack = [[značka, má text]]
        self.clickable, node = False, block.node
        while node is not None:
            self.clickable, node = self.clickable or node.tag in CLICKABLE, node.parent

    def _id(self, tag, attrs, known):
        value = attrs.get("id") or ""
        k = int(value) if re.fullmatch(r"\d{1,6}", value, re.A) else None
        if k not in known or (tag != FIXED and known[k].tag != tag):
            raise Refused('Prvek <%s id="%s"> v původním textu není. Prvky s id přepiš přesně tak, jak je vrátil nástroj stranka.'
                          % (tag, value[:20]))
        if k in self.used:
            raise Refused('Prvek <%s id="%d"> je v textu dvakrát.' % (tag, k))
        self.used.append(k)
        return k

    def _open(self, tag, clickable):
        """Odkaz ani jiný klikací prvek nemůže být uvnitř odkazu nebo tlačítka: prohlížeč by vnější ukončil a stránku rozbil."""
        if clickable and any(t == "a" for t, _ in self.stack):
            raise Refused("Odkaz nemůže být uvnitř jiného odkazu.")
        if tag != FIXED:
            self.stack.append([tag, False])

    def handle_starttag(self, tag, attrs):
        a = {k: clean(v or "", multiline=False).strip() for k, v in attrs}      # entity jsou tu už dekódované
        if self.inside:
            raise Refused("Uvnitř <%s> nemůže být další značka." % FIXED)
        extra = set(a) - ({"id", "href"} if tag == "a" else set() if tag == "br" else {"id"})
        if extra:
            raise Refused("Značka <%s> nemůže mít atribut %s." % (tag, ", ".join(sorted(extra))[:80]))
        if tag == "br":
            self.out.append("<br>")
        elif tag == FIXED:
            k = self._id(tag, a, self.atoms)
            self._open(tag, any(n.tag in CLICKABLE for n in [self.atoms[k], *B._iter(self.atoms[k])]))
            self.fixed.append(k)
            self.inside = [k, ""]
            self.out.append('<span data-ke-atom="" data-ke-t="%d">' % k)
        elif "id" in a:
            k = self._id(tag, a, self.elems)
            if "href" in a and a["href"] != self.elems[k].attrs.get("href", ""):
                raise Refused("Cíl stávajícího odkazu asistent nemění, změní ho člověk v editoru.")
            self._open(tag, tag == "a")
            self.out.append('<%s data-ke-t="%d">' % (tag, k))
        elif tag in NEW:
            if tag == "a" and not a.get("href"):
                raise Refused("Nový odkaz <a> potřebuje href.")
            if tag == "a" and self.clickable:
                raise Refused("Blok je sám odkaz nebo tlačítko, další odkaz v něm být nemůže. Kam vede, změní jen člověk v editoru.")
            if tag == "a" and re.search(r"\s", a["href"]):      # prohlížeč bílý znak zahodí a odkaz vede jinam, než je vidět
                raise Refused("V adrese odkazu nemůže být mezera ani konec řádku.")
            self._open(tag, tag == "a")
            self.out.append('<a href="%s">' % html.escape(a["href"]) if tag == "a" else "<%s>" % tag)
        else:
            raise Refused("Značku <%s> do textu vložit nejde. Nové smí být jen <strong>, <em>, <a href> a <br>." % tag[:40])

    def handle_endtag(self, tag):
        if tag == "br":
            return
        if tag == FIXED and self.inside:
            k, text = self.inside
            if H.norm(html.escape(text)) not in ("", _label(self.src, self.atoms[k])):
                raise Refused('Obsah <%s id="%d"> bere web z dat, v textu ho změnit nejde.' % (FIXED, k))
            self.inside = None
            self.out.append("</span>")
            return
        if not self.stack or self.stack[-1][0] != tag:
            raise Refused("Značky se kříží nebo chybí začátek: </%s>." % tag[:40])
        if not self.stack.pop()[1]:              # prázdnou značku ani značku kolem pevného prvku by potvrzení neukázalo
            raise Refused("Uvnitř <%s> chybí text. Prázdnou značku vynech, kolem samotného pevného prvku ji dát nejde." % tag)
        self.out.append("</%s>" % tag)

    def handle_data(self, data):
        if self.inside:
            self.inside[1] += data
        else:
            data = clean(data)                   # znovu: znak zapsaný entitou je vidět až tady
            if any(not c.isspace() and c not in JOINERS for c in data):
                for x in self.stack:
                    x[1] = True
            self.out.append(html.escape(data, quote=False))

    def _refuse(self, *_):
        raise Refused("Do textu nejde vložit komentář ani jiný kód.")

    handle_comment = handle_decl = handle_pi = unknown_decl = _refuse


def to_html(src, block, text):
    """(HTML pro uložení bloku, [co z textu zmizí]). Nesrozumitelné nebo zakázané znění = Refused."""
    r = _Reader(src, block)
    r.feed(clean(text, multiline=False))
    r.close()
    if r.stack or r.inside:
        raise Refused("V textu není uzavřená značka <%s>." % (r.stack[-1][0] if r.stack else FIXED))
    if r.fixed != list(r.atoms):
        raise Refused("V textu musí zůstat všechny pevné prvky <%s id> ve stejném pořadí: %s."
                      % (FIXED, ", ".join('<%s id="%d">' % (FIXED, k) for k in r.atoms)))
    if not H.norm("".join(r.out)):
        raise Refused("Nový text je prázdný. Mazání textu patří do editoru.")
    lost = ["odkaz „%s“" % H.norm(src[e.s:e.e]) if e.tag == "a" else "formátování části „%s“" % H.norm(src[e.s:e.e])
            for k, e in r.elems.items() if k not in r.used]
    return "".join(r.out), lost


def clean(text, multiline=True):
    """Text od asistenta: sjednocené Unicode a konce řádků. Skryté znaky (řídicí, formátovací, směrové, značky) odmítne:
    člověk by je v potvrzení neviděl."""
    text = unicodedata.normalize("NFC", text).replace("\r\n", "\n").replace("\u2060", "")
    for c in text:
        if ((unicodedata.category(c) in ("Cc", "Cf", "Cs", "Co", "Zl", "Zp") and c not in "\n\t" + JOINERS)
                or 0xE0000 <= ord(c) <= 0xE01EF):
            raise Refused("Text obsahuje skrytý znak U+%04X. Napiš ho znovu bez něj." % ord(c))
    return text if multiline else re.sub(r"\s*\n\s*", " ", text)


def same(a, b):
    """Je to totéž znění? Bílé znaky a pevné mezery nerozhodují, asistent je při opisu mění."""
    def norm(s):
        return " ".join(unicodedata.normalize("NFC", s).replace("\u00a0", " ").split())
    return norm(a) == norm(b)


# ── editor s omezením ──
class Ledger:
    """Journal pro asistenta. Bez check (příprava) nic nezapíše a zápis si jen zapamatuje, s check ho před zapsáním
    zkontroluje a podepíše (via)."""

    def __init__(self, journal, via=None, check=None):
        self._journal, self._via, self._check, self.write_ = journal, via, check, None

    def __getattr__(self, name):
        return getattr(self._journal, name)

    def write(self, writes, **meta):
        self.write_ = (writes, meta)
        if self._check is None:
            return {"id": None}
        self._check(writes, meta)
        return self._journal.write(writes, via=self._via, **meta)


class Editor(A.Editor):
    """Pohled na editor ed: stejný web, journal přes Ledger, žádná stránka odemčená."""

    def __init__(self, ed, via=None, check=None):
        self.__dict__.update(ed.__dict__)
        self._ed, self._unlocks, self.journal = ed, {}, Ledger(ed.journal, via, check)

    def provenance(self, slug, stale=False):          # sonda webu patří společnému editoru
        return self._ed.provenance(slug, stale)

    def site_prov(self):
        return self._ed.site_prov()

    def lock_reason(self, slug, stale=False):
        why = super().lock_reason(slug, stale)
        return WHY_OWNER if why and self.kind(slug) == "owner" else why

    def seo_lock(self, slug, sp=None):
        return WHY_OWNER if self.kind(slug) == "owner" else super().seo_lock(slug, sp)

    def _save_pinned(self, *a, **k):
        raise A.Fail(WHY_PIN, code="pin", status=403)

    def _save_part(self, *a, **k):
        raise A.Fail(WHY_PART, code="locked", status=403)

    def save_entity(self, *a, **k):
        raise A.Fail(WHY_ENTITY, code="locked", status=403)

    def _forbidden(self, *a, **k):
        raise A.Fail(ONLY_HUMAN, code="locked", status=403)

    save_source = save_attrs = unlock = _forbidden


class Step:
    """Jeden zápis motoru. save(editor, confirm) ho provede, result(writes, meta) z něj složí, co se mění:
    {kde, pred, po, případně nove_odkazy}, a echo je věta, kterou člověk potvrdí při uložení (výchozí po).
    derived = smí se změnit i menu a zamčená stránka: výpis kolekce na ně skládá build, jejich text to není.
    planned doplní příprava."""

    def __init__(self, save, result, echo="%(po)s", derived=False):
        self.save, self.result, self.echo, self.derived, self.planned, self.entry = save, result, echo, derived, None, None


class Plan:
    """Připravená úprava: kdo a z kterého připojení, kroky, otisky souborů, znění k potvrzení a výsledek uložení."""

    def __init__(self, who, until, steps, state, text, info):
        self.who, self.until, self.steps, self.state, self.text, self.info, self.result = who, until, steps, state, text, info, None


def acting(who, ip=None):
    """Asistent pracuje jménem uživatele a vždy s rolí editor. who = {login, name, email, client}."""
    name = "%s (přes %s)" % (who.get("name") or who["login"], who["client"])
    return A.acting({"login": who["login"], "role": "editor", "name": name, "email": who.get("email")}, ip)


class Assistant:
    """web = app.Web editoru, base = veřejná adresa editoru. who = {id připojení, login, name, email, client}."""

    def __init__(self, web, base, clock=time.time):
        self.web, self.ed, self.base, self.clock = web, web.editor, base.rstrip("/"), clock
        self._plans = {}                 # otisk kódu → Plan
        self._lock = threading.Lock()    # jedna příprava nebo uložení naráz, zkušební build vytíží jádro

    # ── čtení ──
    def link(self, slug):
        """Odkaz na stránku v editoru."""
        return "%s/%s?e=1" % (self.base, slug)

    def slug(self, value):
        """Stránka od asistenta: kontakt, /kontakt i kontakt.html, úvodní je index nebo /."""
        slug = value.strip().strip("/").removesuffix(".html") or "index"
        if slug not in self.ed.registry():
            raise Refused("Stránka %s na webu není. Seznam vrátí nástroj stranky." % value[:80])
        return slug

    def pages(self):
        out = []
        for p in self.web.pages():
            row = {"stranka": p["slug"], "nazev": p["name"], "titulek": p["title"], "nepublikovano": p["pending"]}
            if p["kind"] == "owner":
                row["nejde"] = WHY_OWNER
            out.append(row)
        return {"web": self.web.site, "stranky": out}

    def _blocks(self, ed, slug, src):
        lock = ed.lock_reason(slug)
        prov = ed.provenance(slug) if ed.mapped(slug, src) and not lock else None
        bl, extra = C.blocks(src, lock, prov, None, WHY_PART)
        frame = B.frame_ranges(src)
        menu = {b.n for b in bl if b.part or any(a <= b.node.s < z for a, z in frame)}
        return lock, prov, bl, extra, menu

    @staticmethod
    def _why(src, b, extra, menu):
        """Proč blok asistent nezmění, nebo None. menu = čísla bloků v menu a patičce."""
        if b.n in menu:
            return WHY_PART
        if b.lock or C.pin_reason(extra, b.n):
            return b.lock or WHY_PIN
        return WHY_COMMENT if _has_comment(src, b) else None

    def page(self, value, start=0):
        ed, slug = Editor(self.ed), self.slug(value)
        src = ed.read_page(slug)
        lock, prov, bl, extra, menu = self._blocks(ed, slug, src)
        out = {"stranka": slug, "nazev": S.values(src).get("title"), "v_editoru": self.link(slug)}
        if lock:
            out["nejde"] = lock
        rows, size = [], 0
        for b in bl:
            if b.n in menu or b.n < start:
                continue
            row = {"blok": "%d.%s" % (b.n, b.hash(src)), "druh": _kind(b.node), "text": to_text(src, b)}
            why = None if lock else self._why(src, b, extra, menu)
            if why:
                row["nejde"] = why
            bp = prov.blocks.get(b.n) if prov is not None and not why else None
            shared = sorted(p for p in (bp.pages if bp else ()) if p != slug)
            if shared:
                row["propise_se_i_na"] = shared
            size += len(row["text"]) + 60
            if rows and size > MAX_PAGE:
                out["dalsi_od"] = b.n
                break
            rows.append(row)
        out["bloky"] = rows
        if menu:
            out["menu_a_paticka"] = WHY_PART
        return out

    def find(self, text):
        f, locks = self._places(Editor(self.ed), text)
        out = {"hledano": f["query"], "celkem": f["total"], "mista": [self._place(x, locks[x["path"]]) for x in f["files"]]}
        if f["error"]:
            out["chyba"] = f["error"]
        left = sum(f["skipped"].values())
        if left:
            out["jinde"] = "%d× i v místech, která editor nemění (kód, data webu nebo zamčený text)." % left
        return out

    @staticmethod
    def _place(x, why):
        row = {"misto": x["path"], "stranky": x["pages"], "pocet": x["n"], "kde": x["where"], "ukazka": "".join(x["sample"])}
        if why:
            row["nejde"] = why
        return row

    @staticmethod
    def _places(ed, text):
        """(výsledek hledání motoru, {místo: proč ho asistent nezmění, nebo None}). Web bez sdílených souborů má menu
        a patičku přímo ve stránkách, tam rozhoduje, kde v ní nález leží."""
        fs = R._Files(ed.root)
        f, hits = R._search(ed, text, fs)
        locks = {}
        for x in f["files"]:
            rel, why = x["path"], WHY_PART if x["kind"] == "partial" else WHY_OWNER if x["lock"] else None
            if why is None and hits[rel]["type"] == "html":
                frame = B.frame_ranges(fs.text(rel))
                why = WHY_HIT if any(a <= h[1] < z for h in hits[rel]["hits"] for a, z in frame) else None
            locks[rel] = why
        return f, locks

    def seo(self, value):
        ed, slug = Editor(self.ed), self.slug(value)
        p = ed.seo_panel(slug)
        out = {"stranka": slug, "v_editoru": self.link(slug), "pole": [_seo_row(f) for f in p["fields"]]}
        if p["faq"]:
            out["faq"] = [{"otazka": _seo_row(f["q"], "Otázka"), "odpoved": _seo_row(f["a"], "Odpověď")} for f in p["faq"]]
        rows = [_seo_row(r, "%s: %s" % (o["label"], r["label"])) for o in p["ld"] for r in o["rows"] if r["edit"]]
        if rows:
            out["strukturovana_data"] = rows
        return out

    def collections(self, key=None, item=None):
        colls = CO.collections(self.ed.site)
        if key is None:
            return {"kolekce": [dict(self._coll(c), polozek=len(CO.panel(self.ed, k)["items"])) for k, c in colls.items()]}
        c = self._collection(key)
        p = CO.panel(self.ed, key)
        out = dict(self._coll(c), v_editoru=self._coll_link(c))
        if item is None:
            out["polozky"] = [{"polozka": x["id"], "nazev": x.get(c.title, ""), "stav": x.get("stav")} for x in p["items"]]
            return out
        x = next((x for x in p["items"] if x["id"] == item), None)
        if x is None:
            raise Refused("Položka %s v kolekci není." % item[:80])
        out["polozka"] = {"polozka": x["id"], "stav": x.get("stav"), "pole": {f["key"]: x.get(f["key"], "") for f in c.fields},
                          "stranka": p["where"].get(x["id"])}
        if c.media:
            out["polozka"]["fotek"] = len(x.get("fotky") or [])
        return out

    def _collection(self, key):
        c = CO.collections(self.ed.site).get(key)
        if c is None:
            raise Refused("Kolekce %s na webu není. Seznam vrátí nástroj kolekce bez parametrů." % key[:80])
        return c

    def _coll_link(self, c):
        return self.base + FR.collection_href(self.web, c)[len(self.web.base):]

    @staticmethod
    def _coll(c):
        fields = []
        for f in c.fields:
            row = {"pole": f["key"], "popisek": f["label"], "typ": f["type"], "povinne": f["required"]}
            if f["options"]:
                row["moznosti"] = {k: label for k, label in f["options"]}
            row.update({k2: f[k] for k, k2 in (("unit", "jednotka"), ("hint", "napoveda")) if f.get(k)})
            fields.append(row)
        return {"klic": c.key, "nazev": c.label, "stavy": dict(c.states), "pole": fields}

    def changes(self, who):
        """Nepublikované úpravy, nejnovější první."""
        rows = []
        for e in reversed(self.ed.journal.unpublished()):
            rows.append({"zmena": e["id"], "co": e.get("label"), "stranky": e.get("pages") or [e.get("slug")],
                         "pred": e.get("before"), "po": e.get("after"), "kdo": e.get("user"),
                         "kdy": time.strftime("%Y-%m-%d %H:%M", time.localtime(e["t"])), "jde_vratit": _mine(e, who)})
            if (e.get("via") or {}).get("links"):
                rows[-1]["nove_odkazy"] = e["via"]["links"]
        out = {"celkem": len(rows), "zmeny": rows[:MAX_CHANGES], "v_editoru": self.base + "/"}
        return out

    # ── příprava ──
    def prepare_text(self, who, value, items):
        ed, slug = Editor(self.ed), self.slug(value)
        src = ed.read_page(slug)
        lock, _, bl, extra, menu = self._blocks(ed, slug, src)
        if lock:
            raise Refused(lock)
        steps, lost, seen = [], [], set()
        for it in items:
            m = BLOCK.fullmatch(it["blok"])
            hit = [b for b in bl if m and b.hash(src) == m.group(2)]
            b = next((b for b in hit if b.n == int(m.group(1))), hit[0] if len(hit) == 1 else None)
            if b is None:
                raise Refused("Blok %s na stránce není nebo se mezitím změnil. Načti stránku znovu nástrojem stranka." % it["blok"][:40])
            if b.n in seen:
                raise Refused("Blok %s je v úpravě dvakrát." % it["blok"])
            seen.add(b.n)
            why = self._why(src, b, extra, menu)
            if why:
                raise Refused(why)
            after, gone = to_html(src, b, it["text"])
            lost += gone
            steps.append(self._text_step(slug, src, b, after))
        notes = ["Z textu zmizí %s." % x for x in lost]
        return self._prepare(who, steps, "\n\n", notes, self.link(slug))

    def _text_step(self, slug, src, b, after):
        rel, bhash = self.ed.page_rel(slug), b.hash(src)

        def save(ed, confirm):
            return ed.save_block(slug, b.n, bhash, B.page_hash(ed.read_page(slug)), after, confirm)

        def result(writes, meta):
            cand = writes[rel].decode("utf-8")
            whole = _whole(cand, b)
            links, unseen = _added(src, b, cand, whole)
            if unseen:
                raise Refused("Úprava by do stránky přidala i prvek, který v textu není vidět (%s). Nic se neuložilo."
                              % ", ".join(unseen)[:200])
            out = {"kde": _kind(b.node), "pred": to_text(src, b, False), "po": to_text(cand, whole, False)}
            return dict(out, nove_odkazy=links) if links else out
        return Step(save, result)

    def prepare_seo(self, who, value, items):
        ed, slug = Editor(self.ed), self.slug(value)
        src, p = ed.read_page(slug), ed.seo_panel(slug)
        if p["lock"]:
            raise Refused(p["lock"])
        rows = {f["id"]: (f, f["label"]) for f in p["fields"]}
        rows.update({r["id"]: (r, r["label"]) for o in p["ld"] for r in o["rows"]})
        rows.update({f[k]["id"]: (f[k], S.label(f[k]["id"], src)) for f in p["faq"] for k in ("q", "a")})
        changes, order = [], []
        for it in items:
            f, label = rows.get(it["pole"], (None, None))
            if f is None:
                raise Refused("Pole %s na stránce není. Pole vrátí nástroj seo." % it["pole"][:80])
            if not f["edit"]:
                raise Refused("%s: %s" % (label, f["why"] or ONLY_HUMAN))
            if it["pole"] in order:
                raise Refused("Pole %s je v úpravě dvakrát." % it["pole"])
            order.append(it["pole"])
            new = clean(it["hodnota"])
            changes.append({"id": it["pole"], "old": f["value"], "new": new.split("\n") if isinstance(f["value"], list) else new})
        rel = self.ed.page_rel(slug)

        def values(text):
            v = dict(S.values(text), **S.ld_values(text))
            return "\n".join("%s: %s" % (S.label(k, text), ", ".join(v[k]) if isinstance(v.get(k), list) else v.get(k) or "") for k in order)

        def result(writes, meta):
            return {"kde": "SEO stránky /%s" % slug, "pred": values(src), "po": values(writes[rel].decode("utf-8"))}
        step = Step(lambda ed, confirm: ed.save_seo(slug, changes, confirm), result, "%(kde)s\n%(po)s")
        return self._prepare(who, [step], "\n", [], self.link(slug))

    def prepare_replace(self, who, old, new, places):
        ed = Editor(self.ed)
        f, locks = self._places(ed, clean(old, multiline=False))
        by = {x["path"]: x for x in f["files"]}
        for place in places:
            if place not in by:
                raise Refused("Na místě %s se hledaný text nenašel. Místa vrátí nástroj najit." % place[:120])
            if locks[place]:
                raise Refused("%s: %s" % (place, locks[place]))
        new = R.norm_rep(clean(new, multiline=False))
        count = sum(by[p]["n"] for p in dict.fromkeys(places))

        def save(ed, confirm):
            return R.replace(ed, f["query"], new, places, R.find(ed, f["query"])["sig"], confirm)

        def result(writes, meta):
            return {"kde": "%d× na stránkách %s" % (count, ", ".join("/" + p for p in meta["pages"])),
                    "pred": f["query"], "po": new or "(smazat)"}
        step = Step(save, result, "Nahradit „%(pred)s“ za „%(po)s“, %(kde)s")
        return self._prepare(who, [step], "\n", [], self.base + "/")

    def prepare_item(self, who, key, item, fields, state):
        c = self._collection(key)
        p = CO.panel(self.ed, key)
        known = {f["key"]: f for f in c.fields}
        values = {}
        for it in fields:
            if it["pole"] not in known:
                raise Refused("Kolekce %s nemá pole %s." % (c.label, it["pole"][:80]))
            values[it["pole"]] = clean(it["hodnota"])
        if state is not None:
            state = next((k for k, label in c.states if state in (k, label)), None)
            if state is None:
                raise Refused("Kolekce %s má jen stavy %s." % (c.label, ", ".join(k for k, _ in c.states)))
        old = next((x for x in p["items"] if x["id"] == item), None)
        if item is not None and old is None:
            raise Refused("Položka %s v kolekci není." % item[:80])
        if item is None and not values.get(c.title):
            raise Refused("Nová položka potřebuje pole %s." % c.title)
        body = {"item": {"fields": values}, "stav": state}
        op = "add" if item is None else "update" if values else "state"

        def save(ed, confirm):
            return CO.save(ed, key, op, dict(body, v=CO.panel(ed, key)["v"], id=item))

        def shown(x):
            """Pole položky, kterých se úprava týká, jako řádky (u nové všechna vyplněná)."""
            rows = ["%s: %s" % (f["label"], CO.shown(f, x)) for f in c.fields if f["key"] in values or (item is None and x.get(f["key"]))]
            if item is None or (state and state != old.get("stav")):
                rows.append("Stav: %s" % c.state_label(x.get("stav")))
            return "\n".join(rows)

        def result(writes, meta):
            data = json.loads(writes[c.file].decode("utf-8"))[CO.LIST]
            before = {x["id"] for x in CO.read(self.ed.root, c)[1][CO.LIST]}      # i smazané, v datech kolekce zůstávají
            now = next(x for x in data if (x["id"] == item if item else x["id"] not in before))
            return {"kde": "%s: %s" % (c.label, now.get(c.title)), "pred": shown(old) if old else "(nová položka)", "po": shown(now)}
        notes = ["Položka bude bez fotek, doplní je člověk v editoru."] if item is None and c.media else []
        return self._prepare(who, [Step(save, result, "%(kde)s\n%(po)s", derived=True)], "\n", notes, self._coll_link(c))

    def _run(self, ed, step):
        """Krok v editoru ed, i s potvrzením, které by v editoru odklikl člověk. Vrací (odpověď motoru, poznámky, ukázky)."""
        r = step.save(ed, None)
        notes, samples = [], []
        if r.get("confirm"):
            if r.get("owners"):
                raise Refused(WHY_OWNERS % ", ".join("/" + p for p in r["owners"]))
            notes = list(r.get("details") or [])
            samples = [{"stranka": x["page"], "pred": _side(x["ops"], "-"), "po": _side(x["ops"], "+")} for x in r.get("examples") or []]
            r = step.save(ed, r["confirm"])
        if r.get("unchanged"):
            raise Refused("Nové znění je stejné jako dnešní, není co uložit.")
        return r, notes, samples

    def _result(self, step, writes, meta):
        """Co krok opravdu zapíše, pro člověka. Tady platí hranice asistenta, ať úprava prošla motorem kudykoli."""
        if step.derived:
            return step.result(writes, meta)
        site, reg, ent, owners, frames = self.ed.site, self.ed.registry(), AD.RULES.entity, [], []

        def firm(text):
            data = site.entity_data(text)
            return data.get(ent["key"]), data.get("pages")

        def frame(text):
            return [text[a:z] for a, z in B.frame_ranges(text)]
        for rel, data in writes.items():
            path, slug = self.ed.root / rel, site.page_slug(rel)
            old, new = path.read_bytes().decode("utf-8") if path.exists() else "", (data or b"").decode("utf-8")
            if rel in site.partial_files():
                raise Refused(WHY_PART)
            if ent and rel == ent["file"] and firm(old) != firm(new):
                raise Refused(WHY_ENTITY)
            if slug in reg and reg[slug]["kind"] == "owner":
                owners.append(slug)
            elif slug in reg and frame(old) != frame(new):
                frames.append(slug)
        for why, pages in ((WHY_OWNERS, owners), (WHY_FRAME, frames)):
            if pages:
                raise Refused(why % (", ".join("/" + p for p in pages[:8]) + (" …" if len(pages) > 8 else "")))
        return step.result(writes, meta)

    def _prepare(self, who, steps, joiner, notes, url):
        state, warnings, pages, samples = {}, [], [], []
        with self._lock:
            self._idle()
            for step in steps:
                ed = Editor(self.ed)
                r, more, some = self._run(ed, step)
                writes, meta = ed.journal.write_
                step.planned = self._result(step, writes, meta)
                state.update({rel: self._sha(rel) for rel in writes})
                notes += more
                samples += some
                warnings += r.get("warnings") or []
                pages += [p for p in meta.get("pages") or [] if p not in pages]
            text = joiner.join(s.echo % s.planned for s in steps)
            code = secrets.token_urlsafe(16)
            now = self.clock()
            self._plans = {k: p for k, p in self._plans.items() if p.until > now}
            while len(self._plans) >= MAX_PLANS:
                self._plans.pop(next(iter(self._plans)))
            info = {"stranky": pages, "v_editoru": url}
            self._plans[L.digest(code)] = Plan((who["id"], who["login"]), now + PLAN_S, steps, state, text, info)
        out = {"ulozeno": False, "zmeny": [s.planned for s in steps], "stranky": pages, "nove_zneni": text, "kod": code,
               "plati_minut": PLAN_S // 60, "v_editoru": url}
        if samples:
            out["ukazky"] = samples
        if notes:
            out["poznamky"] = list(dict.fromkeys(notes))
        if warnings:
            out["varovani_kontroly_webu"] = list(dict.fromkeys(warnings))
        return out

    def _sha(self, rel):
        p = self.ed.root / rel
        return sha(p.read_bytes()) if p.exists() else None

    def _idle(self):
        if self.web.publisher.running():
            raise Refused("Právě běží publikace webu. Zkus to za minutu znovu.")

    # ── zápis ──
    def save(self, who, code, text):
        with self._lock:
            key = L.digest(code)
            plan = self._plans.get(key)
            if plan is None or plan.until <= self.clock() or plan.who != (who["id"], who["login"]):
                raise Refused("Kód neplatí nebo vypršel, nic se neuložilo. Připrav úpravu znovu.")
            if not same(text, plan.text):
                raise Refused("nove_zneni nesouhlasí s připravenou úpravou, nic se neuložilo. Pošli ho přesně tak, jak ho "
                              "vrátila příprava, nebo připrav novou úpravu.")
            if plan.result:                      # opakované volání; kdo úpravu mezitím vrátil, tomu ji znovu nepodstrčit
                if any((self.ed.journal.get(s.entry) or {}).get("state") not in ("done", "published") for s in plan.steps):
                    raise Refused("Tuhle úpravu už někdo po uložení vrátil. Když ji uživatel chce zpátky, připrav ji znovu.")
                return dict(plan.result, uz_bylo_ulozeno=True)
            self._idle()
            with A.write_lock(self.ed.root):     # obsazený zámek = nic se nezapsalo a kód platí dál
                self._idle()                     # publikace mohla začít při čekání na zámek
                if any(self._sha(rel) != h for rel, h in plan.state.items()):
                    del self._plans[key]
                    raise Refused(STALE)
                try:
                    self._save(who, plan)
                except BaseException:
                    self._plans.pop(key, None)
                    raise
            self.ed.warm()
            plan.result = {"ulozeno": True, "zmeny": [dict(s.planned, zmena=s.entry) for s in plan.steps], "dal":
                           "Uloženo jako koncept. Na web se to dostane, až to člověk v editoru zkontroluje a klikne na Publikovat.",
                           **plan.info}
            return dict(plan.result)

    def _save(self, who, plan):
        """Všechny kroky, nebo nic: když některý selže, vrátí už zapsané. Volá se pod zámkem zápisu."""
        try:
            for step in plan.steps:
                links = step.planned.get("nove_odkazy")
                via = {"login": who["login"], "client": who["client"], **({"links": links} if links else {})}

                def check(writes, meta, step=step):
                    if self._result(step, writes, meta) != step.planned:
                        raise Refused(STALE)
                step.entry = self._run(Editor(self.ed, via, check), step)[0]["entry"]
        except BaseException:
            left = []
            for step in reversed([s for s in plan.steps if s.entry]):
                try:
                    self.ed.undo(step.entry)
                except Exception:                # noqa: BLE001 (disk, zámek: ostatní kroky vrátit a zbytek přiznat)
                    left.append(step.planned["kde"])
            if left:
                raise Refused("Úprava se uložila jen zčásti (%s), zbytek selhal. Zkontroluj ji nástrojem zmeny." % ", ".join(left)) from None
            raise

    def undo(self, who, eid):
        with self._lock:
            self._idle()
            e = self.ed.journal.get(eid) if ENTRY.fullmatch(eid) else None
            if e is None or e["state"] != "done":
                raise Refused("Taková nepublikovaná úprava není. Seznam vrátí nástroj zmeny.")
            if not _mine(e, who):
                raise Refused("Tuhle úpravu neuložil asistent pro tohoto uživatele, vrátit ji může jen člověk v editoru.")
            self.ed.undo(eid)
            self.ed.warm()
        return {"vraceno": True, "co": e.get("label"), "zpatky_je": e.get("before"), "v_editoru": self.base + "/"}


def _mine(entry, who):
    return (entry.get("via") or {}).get("login") == who["login"]


def _side(ops, side):
    """Jedna strana rozdílu po slovech (publish.word_ops): side - = před, + = po."""
    return "".join(text for op, text in ops if op in ("=", side)).strip()


def _kind(node):
    return "nadpis %s" % node.tag[1] if re.fullmatch(r"h[1-6]", node.tag) else KINDS.get(node.tag, "text")


def _seo_row(f, label=None):
    row = {"pole": f["id"], "popisek": label or f["label"],
           "hodnota": "\n".join(f["value"]) if isinstance(f["value"], list) else f["value"]}
    if isinstance(f["value"], list):
        row["seznam"] = "každá položka na vlastním řádku"
    if f.get("max"):
        row["doporuceno_znaku"] = f["max"]
    if not f["edit"]:
        row["nejde"] = f["why"] or ONLY_HUMAN
    return row
