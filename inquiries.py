# -*- coding: utf-8 -*-
"""Poptávky z formuláře na webu (0.6.0): evidence na serveru webu a přehled v editoru.

Kdo co dělá:
  inquiries.py   (tady) čte [inquiries] z cms.toml, kopíruje PHP část do složky webu a volá její správu
  inquiries/     PHP část: přijme formulář, odfiltruje spam, poptávku uloží a pošle o ní e-mail. Build ji kopíruje
                 do <složka stránek>/<path>/, na web ji pouští [deploy] php
  webpart.py     kopírování PHP části a volání správy, společné s prodejem; společné třídy PHP jsou v php/

  [inquiries]
  path        = "poptavky"     složka PHP části pod složkou stránek, formulář míří na /<path>/api.php
  anchor      = "napiste"      kotva formuláře, kam se vrátí návštěvník bez JavaScriptu, nepovinná
  subject     = "kousek"       pole typu text, které říká, o co jde: sloupec přehledu a předmět e-mailu, nepovinné
  no_subject  = "Bez kousku"   co v tom sloupci stojí, když pole zůstalo prázdné
  collection  = "kusy"         kolekce, ze které editor k poptávce doplní fotku a odkaz, nepovinná
  keep_months = 12             starší poptávky se smažou samy, 0 = nechat (výchozí)
  links       = ["instagram.com"]   odkazy, které filtr spamu nepočítá, nepovinné
  fields = [
    { key = "typ", label = "Zájem", type = "choice", options = [["kus", "Hotový kousek"]] },
    { key = "jmeno", label = "Jméno", type = "name", required = true }, …]
           key je jméno pole ve formuláři (name="…"), label popisek v e-mailu a v editoru, max nejvíc znaků
           type: name, email, phone, message (každý nejvýš jednou), text, textarea, choice

Zdroj poptávek v editoru je objekt s metodou call(action, params=None, data=None, user=""). Vrací ho client() níž,
nebo ho dodá hostitel (app.Web, inquiries=). Nepovinný atribut roles říká, které role poptávky vidí. Akce:

  count                       {count}: kolik jich čeká na vyřízení
  inquiries (list, q, page)   {options, counts: {all, <id stavu>: počet}, todo: nové, nejnovější nahoře (nejvýš 50),
                              inquiries: po 30, paginator, mail: null | {failed, error}}
      options = {statuses: [{id, name, plural}] (první čeká na vyřízení, poslední je hotovo), actions: co jde dělat
                 (status, notes, delete, email), subject: nadpis sloupce | null, none: text za prázdný předmět,
                 images: ukazovat fotky, search: nápověda hledání, note: věta pod tabulkou, empty: věta v prázdném stavu}
  inquiry (id)                řádek ze seznamu {id, creationTime, changeTime, fullName, email, phone, message, kind,
                              subject: {name, image, url} | null, page: {title, path, url}, status: {id, name},
                              suspicious, link: {label, url} | null, mail: null | waiting | failed} a k němu
                              {fields: [{key, label, value}], notes: {eshopRemark}, now: {title, text, tone} | null,
                              extra: [{title, rows: [[popisek, text, url | null]]}], emails: [{kind, name, status, error}],
                              history: [{creationTime, text, author}], closedTime,
                              visit: [[popisek, text, url | null]]: odkud zákazník na web přišel, nepovinné}
  status (id, {statusId}) · notes (id, {eshopRemark}) · delete (id) · email (id, bez něj všechny nedoručené) → {error}

Zdroj návštěvy (visit), číslo poptávky pro GA4 a zdroj v e-mailu dodává modul měření, když ho web má ([measurement],
inquiries/lib/Measurement.php).

link, now a extra jsou pro hostitele, který stav poptávek vede jinde: tlačítko na řádku, věta, co je na řadě,
a oddíly detailu. Odkazy (url) jsou https nebo cesta začínající /, stejně tak image. Zdroj, který dovolí jen část
změn, vyjmenuje je i ve svém atributu actions (výchozí jsou všechny), prázdný = přehled jen pro čtení.
"""
import re
from pathlib import Path

import adapter as AD
import collection as CO
import webpart as WP

KEYS = {"path", "anchor", "subject", "no_subject", "collection", "keep_months", "links", "fields"}
FIELD_KEYS = {"key", "label", "type", "required", "max", "options"}
COLUMNS = {"name": 100, "email": 200, "phone": 40, "message": 5000}      # sloupce evidence a jejich výchozí max
TYPES = dict(COLUMNS, text=200, textarea=2000, choice=100)
FORM = {"pole_x", "vyplneni", "page_path", "page_title"}                 # pole, která do formuláře přidává modul
OPS = ("status", "notes", "delete", "email")                             # co jde s poptávkou z editoru dělat


class InquiriesError(ValueError):
    pass


def load(root, config=None):
    """Inquiries podle [inquiries] v cms.toml webu, nebo None (web poptávky neukládá)."""
    config = AD.read_config(root) if config is None else config
    return Inquiries(root, config) if config.get("inquiries") else None


def _need(ok, text, *args):
    if not ok:
        raise InquiriesError("cms.toml [inquiries]: " + text % args)


class Inquiries(WP.Part):
    SRC, WHAT = "inquiries", "poptávky"

    def __init__(self, root, config):
        s = config["inquiries"]
        _need(isinstance(s, dict), "musí být tabulka.")
        unknown = sorted(set(s) - KEYS)
        _need(not unknown, "neznámé klíče %s.", ", ".join(unknown))
        dep = config.get("deploy") or {}
        self.root, self.config = Path(root), config
        self.source = dep.get("source", "dist")
        self.url = (dep.get("site") or "").rstrip("/")
        _need(self.url, "chybí [deploy] site. Podle adresy webu se pozná, že formulář přišel z něj.")
        self.path = str(s.get("path") or "poptavky").strip("/")
        _need(re.fullmatch(WP.PATH, self.path), "path smí mít jen malá písmena, číslice, pomlčku a lomítko.")
        self.anchor = str(s.get("anchor") or "")
        _need(re.fullmatch(r"[A-Za-z0-9_-]*", self.anchor), "anchor je id prvku na stránce, bez mřížky.")
        self.keep_months = s.get("keep_months", 0)
        _need(type(self.keep_months) is int and 0 <= self.keep_months <= 120, "keep_months je počet měsíců, 0 = nechat.")
        self.links = s.get("links") or []
        _need(isinstance(self.links, list) and all(isinstance(x, str) and re.fullmatch(r"[a-z0-9-]+(?:\.[a-z0-9-]+)+", x)
                                                   for x in self.links), 'links je seznam domén, třeba ["instagram.com"].')
        self.fields = self._fields(s.get("fields"))
        self.subject = s.get("subject")
        _need(self.subject is None or any(f["key"] == self.subject and f["type"] == "text" for f in self.fields),
              "subject = %r není pole typu text.", self.subject)
        self.no_subject = str(s.get("no_subject") or "Neuvedeno")
        self.collection = None
        if s.get("collection"):
            name, colls = s["collection"], config.get("collections") or {}
            _need(name in colls, "collection = %r není kolekce z [collections].", name)
            _need(self.subject, "collection potřebuje subject, pole s názvem položky.")
            self.collection = CO.Collection(name, colls[name], self.source)

    @staticmethod
    def _fields(fields):
        _need(isinstance(fields, list) and fields and all(isinstance(f, dict) for f in fields), "chybí fields.")
        out = []
        for f in fields:
            key, kind = f.get("key"), f.get("type", "text")
            _need(isinstance(key, str) and re.fullmatch(r"[a-z][a-z0-9_]*", key) and key not in FORM,
                  "pole %r má neplatný key.", key)
            _need(key not in [x["key"] for x in out], "pole %s je tam dvakrát.", key)
            unknown = sorted(set(f) - FIELD_KEYS)
            _need(not unknown, "pole %s má neznámé klíče %s.", key, ", ".join(unknown))
            _need(kind in TYPES, "pole %s má neznámý typ %r (umím %s).", key, kind, ", ".join(TYPES))
            _need(kind not in COLUMNS or kind not in [x["type"] for x in out], "pole typu %s smí být jen jedno.", kind)
            most = f.get("max", TYPES[kind])
            _need(type(most) is int and 1 <= most <= 20000, "pole %s má max mimo 1 až 20000.", key)
            options = f.get("options") or []
            _need((kind == "choice") == bool(options) and all(
                isinstance(o, list) and len(o) == 2 and all(isinstance(x, str) and x for x in o) for o in options),
                "pole %s: options = [[hodnota, popisek], …] má každé pole typu choice a žádné jiné.", key)
            out.append({"key": key, "label": str(f.get("label") or key), "type": kind, "required": bool(f.get("required")),
                        "max": most, "options": options})
        _need(any(f["type"] in ("email", "phone") and f["required"] for f in out),
              "fields potřebuje povinný e-mail nebo telefon, jinak není kam odpovědět.")
        return out

    # ── PHP část ve složce webu (webpart.Part) ──
    def web_config(self):
        return dict({"url": self.url, "anchor": self.anchor, "subject": self.subject, "noSubject": self.no_subject,
                     "keepMonths": self.keep_months, "links": self.links, "fields": self.fields}, **WP.measured(self.config))

    # ── položka kolekce, o které poptávka je ──
    def pieces(self):
        """[(název, cesta stránky, fotka)] položek kolekce."""
        c = self.collection
        out = []
        for x in CO.live(CO.read(self.root, c)[1][CO.LIST]):
            page, photo = c.page_rel(x["id"]), (x.get("fotky") or [None])[0]
            out.append((_same(x.get(c.title)), page and "/" + page[len(self.source) + 1:-len(".html")],
                        photo and "/" + photo["src_male"].lstrip("/")))
        return out

    def dress(self, row, pieces):
        """Doplní do řádku poptávky fotku a odkaz položky. Rozhoduje název, potom stránka, ze které poptávka přišla:
        položku mohl mezitím někdo přejmenovat. Odkaz v poli předmětu je cizí věc, ta fotku z webu nemá."""
        subject, path = row["subject"], row["page"]["path"]
        name = _same(subject and subject["name"])
        if re.match(r"https?://", name):
            return
        here = [p for p in pieces if p[1] and p[1] == path]
        named = [p for p in here + pieces if p[0] == name]
        found = (named or here or [None])[0]
        if subject and found:
            subject["image"], subject["url"] = found[2], found[1] and self.url + found[1]


def _same(name):
    """Název na porovnání: bez rozdílu ve velikosti písmen a v mezerách, i pevných."""
    return " ".join((name or "").split()).casefold()


# ── správa poptávek z editoru ──
class Client(WP.Client):
    """Volá <web>/<path>/sprava.php s tokenem a doplňuje fotky a odkazy z kolekce."""

    CODE, HEADER, LIST = "inquiries", "Poptavky", "poptávek"

    def __init__(self, inquiries, url, token, timeout=35):
        super().__init__(url, token, timeout)
        self.inquiries = inquiries

    def call(self, action, params=None, data=None, user=""):
        out = super().call(action, params, data, user)
        if self.inquiries.collection and action in ("inquiries", "inquiry"):
            pieces = self.inquiries.pieces()
            for row in [out] if action == "inquiry" else out["todo"] + out["inquiries"]:
                self.inquiries.dress(row, pieces)
            if action == "inquiries":
                out["options"]["images"] = bool(self.inquiries.collection.media)
        return out


def client(site, token, url=None):
    """Client pro web s [inquiries]. token = CMS_INQUIRIES_TOKEN, týž jako v nastavení poptávek na serveru, url = adresa
    PHP části, výchozí podle [deploy] site. None = web poptávky neukládá, nebo editor token nemá."""
    part = load(site.root, site.config)
    if part is None or not token:
        return None
    return Client(part, url or "%s/%s" % (part.url, part.path), token)
