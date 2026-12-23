# -*- coding: utf-8 -*-
"""Prodej kusů z kolekce (0.5.0): propojuje stránky webu, PHP část na serveru a přehled objednávek v editoru.

Kdo co dělá:
  shop.py      (tady) čte [shop] z cms.toml, vyrábí bloky do stránek, kopíruje PHP část do složky webu
               a volá její správu pro přehled objednávek
  shop/        PHP část: přijme objednávku, založí platbu a zásilku, pošle e-maily, drží evidenci.
               Build ji kopíruje do <složka stránek>/<path>/, na web ji pouští [deploy] php

Produkt, objednávka, doprava i platba mají názvy a tvar ze Shoptet API (https://api.docs.shoptet.com). Co modul
proti němu nemá a proč, je v README § Prodej.

Cena jde na server stránkou kusu. Editor totiž nasazuje jen HTML, a cena, kterou vidí zákazník, i cena,
kterou zaplatí, jsou tak vždy ze stejného souboru. Blok nese stránka jen tehdy, když kus jde koupit:

  <script type="application/json" data-prodej="product">{"type": "product", "name", "url", "images": [{"name",
      "description"}], "variants": [{"code", "stock", "unit", "weight" (kg), "width", "height", "depth" (cm), "price",
      "includingVat", "vatRate", "currencyCode"}]}</script>

Stránka objednávky nese blok data-prodej="eshop": prodejce, měna, plátcovství a způsoby dopravy. PHP čte oba bloky
z nasazených souborů, z prohlížeče cenu nikdy nebere.

  [shop]
  collection = "kusy"          kolekce, ze které se prodává ([collections.kusy])
  state      = "k-mani"        stav, ve kterém jde kus koupit, výchozí je první stav kolekce
  sold       = "prodano"       stav pro prodané kusy, výchozí je poslední stav kolekce
  price      = "cena"          číselné pole s cenou; kus bez ceny zůstane na poptávku
  weight     = "hmotnost"      číselné pole v kg, nepovinné; kus bez hmotnosti dopravce nevezme
  size       = "balik"         pole typu size s rozměry balíku, nepovinné; mapa pak nabídne jen místa, kam se vejde
  delivery   = "doprava"       kolekce způsobů dopravy: pole nazev, zpusob, cena, nepovinná do_kg a popis;
                               nabízí se položky v prvním stavu kolekce
  path       = "prodej"        složka PHP části pod složkou stránek
  currency   = "CZK"
  country    = "CZ"            země prodejce, do které se i doručuje
  vat        = 21              sazba DPH v procentech, ceny jsou s daní; bez klíče web prodává jako neplátce
  pages      = { order = "objednavka", done = "objednavka-prijata", terms = "obchodni-podminky",
                 withdrawal = "odstoupeni-od-smlouvy" }

Způsob dopravy (pole zpusob): osobni = vyzvednutí u prodejce, adresa = vlastní doprava na adresu,
<dopravce> = výdejní místo dopravce, <dopravce>-domu = dopravce až na adresu. Dopravce v 0.5.0: zasilkovna.
"""
import json
import re
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

import adapter as AD
import collection as CO
from fail import Fail, for_admin

SRC = Path(__file__).resolve().parent / "shop"
CARRIERS = {"zasilkovna": "Zásilkovna"}
CURRENCIES = {"CZK": "Kč", "EUR": "€"}
PAGES = {"order": "objednavka", "done": "objednavka-prijata", "terms": "obchodni-podminky",
         "withdrawal": "odstoupeni-od-smlouvy"}
KEYS = {"collection", "state", "sold", "price", "weight", "size", "delivery", "path", "currency", "country", "vat", "pages"}
WEB_FILE = "web.php"
NBSP = chr(0xA0)
_PUA = re.compile("[%s-%s]" % (chr(0xE000), chr(0xF8FF)))    # značky zkušebního buildu (provenance.py)


class ShopError(ValueError):
    pass


def load(root, config=None):
    """Shop podle [shop] v cms.toml webu, nebo None (web neprodává)."""
    config = AD.read_config(root) if config is None else config
    return Shop(root, config) if config.get("shop") else None


def script(name, data):
    """JSON blok pro stránku. < uvnitř dat se zapíše jako \\u003c, blok tak nejde předčasně ukončit."""
    text = json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")
    return '<script type="application/json" data-prodej="%s">%s</script>' % (name, text)


# ── hodnoty z dat: uvnitř celé haléře, gramy a milimetry, v blocích text jako v Shoptet API ──
def plain(value):
    return _PUA.sub("", value or "").strip()


def _number(value, places, what):
    """Číslo z dat („2390“, „3.2“) na celé číslo o places řádů níž, prázdné = None."""
    v = plain(value)
    if not v:
        return None
    m = re.fullmatch(r"(\d{1,9})(?:\.(\d{1,%d}))?" % places, v)
    if not m:
        raise ShopError("%r není %s" % (v, what))
    return int(m.group(1) + (m.group(2) or "").ljust(places, "0"))


def minor(value):
    """„2390“ nebo „129.5“ na haléře."""
    return _number(value, 2, "částka")


def grams(value):
    """„3.2“ kg na gramy, prázdné nebo 0 = None."""
    return _number(value, 3, "hmotnost") or None


def millimetres(value):
    """„62 × 22.5 × 20“ cm na (délka, šířka, výška) v milimetrech, prázdné = None."""
    v = plain(value)
    if not v:
        return None
    parts = v.split(CO.TIMES)
    if len(parts) != 3:
        raise ShopError("%r nejsou tři rozměry" % v)
    return tuple(_number(p, 1, "rozměr") for p in parts)


def amount_text(minor_units):
    """239000 → „2390.00“"""
    return "%d.%02d" % divmod(minor_units, 100)


def weight_text(g):
    """3200 → „3.200“ (kg)"""
    return None if g is None else "%d.%03d" % divmod(g, 1000)


class Shop:
    def __init__(self, root, config):
        s = config["shop"]
        if not isinstance(s, dict):
            raise ShopError("cms.toml [shop] musí být tabulka.")
        unknown = sorted(set(s) - KEYS)
        if unknown:
            raise ShopError("cms.toml [shop]: neznámé klíče %s." % ", ".join(unknown))
        dep = config.get("deploy") or {}
        self.root = Path(root)
        self.source = dep.get("source", "dist")
        self.url = (dep.get("site") or "").rstrip("/")
        self.path = str(s.get("path") or "prodej").strip("/")
        if not re.fullmatch(r"[a-z0-9_-]+(?:/[a-z0-9_-]+)*", self.path):
            raise ShopError("cms.toml [shop]: path smí mít jen malá písmena, číslice, pomlčku a lomítko.")
        colls = config.get("collections") or {}

        def coll(key):
            name = s.get(key)
            if name not in colls:
                raise ShopError("cms.toml [shop]: %s = %r není kolekce z [collections]." % (key, name))
            return CO.Collection(name, colls[name], self.source)

        def field(c, name, what, kind="number"):
            f = next((x for x in c.fields if x["key"] == name), None)
            if f is None or f["type"] != kind:
                raise ShopError("cms.toml [shop]: %s potřebuje v kolekci %s pole %s typu %s." % (what, c.key, name, kind))
            return f
        self.collection, self.delivery = coll("collection"), coll("delivery")
        if not self.collection.page:
            raise ShopError("cms.toml [shop]: kolekce %s potřebuje page, stránka kusu nese cenu." % self.collection.key)
        self.state = s.get("state") or self.collection.states[0][0]
        if self.state not in dict(self.collection.states):
            raise ShopError("cms.toml [shop]: kolekce %s nemá stav %r." % (self.collection.key, self.state))
        self.sold = s.get("sold") or self.collection.states[-1][0]
        if self.sold not in dict(self.collection.states) or self.sold == self.state:
            raise ShopError("cms.toml [shop]: kolekce %s potřebuje stav pro prodané kusy (sold), jiný než %r."
                            % (self.collection.key, self.state))
        self.price, self.weight, self.size = s.get("price") or "cena", s.get("weight"), s.get("size")
        if field(self.collection, self.price, "price")["decimals"] > 2:
            raise ShopError("cms.toml [shop]: cena má nejvýš 2 desetinná místa.")
        if self.weight:
            field(self.collection, self.weight, "weight")
        if self.size:
            field(self.collection, self.size, "size", "size")
        field(self.delivery, "nazev", "delivery", "text")
        field(self.delivery, "zpusob", "delivery", "choice")
        field(self.delivery, "cena", "delivery")
        for f in self.delivery.fields:
            if f["key"] == "zpusob":
                for v, _ in f["options"]:
                    method(v)
        self.currency = s.get("currency") or "CZK"
        if self.currency not in CURRENCIES:
            raise ShopError("cms.toml [shop]: měna %r, umím %s." % (self.currency, ", ".join(CURRENCIES)))
        self.country = str(s.get("country") or "CZ").upper()
        vat = s.get("vat")
        if vat is not None and (isinstance(vat, bool) or not isinstance(vat, (int, float)) or not 0 <= vat < 100):
            raise ShopError("cms.toml [shop]: vat je sazba DPH v procentech, třeba 21. Neplátce klíč nemá.")
        self.vat_payer, self.vat_rate = vat is not None, "%.2f" % (vat or 0)
        self.pages = dict(PAGES, **(s.get("pages") or {}))
        if set(self.pages) != set(PAGES):
            raise ShopError("cms.toml [shop]: pages zná jen %s." % ", ".join(sorted(PAGES)))

    # ── kus ──
    def _value(self, item, key, read):
        try:
            return read(item.get(key)) if key else None
        except ShopError as e:
            raise ShopError("%s, kus %s: %s" % (self.collection.file, item.get("id"), e)) from None

    def amount(self, item):
        """Cena kusu v haléřích, None = bez ceny (poptávka)."""
        return self._value(item, self.price, minor) or None

    def grams(self, item):
        return self._value(item, self.weight, grams)

    def for_sale(self, item):
        """Jde kus koupit online? Musí být ve stavu [shop] state a mít cenu."""
        return not item.get("smazano") and item.get("stav") == self.state and self.amount(item) is not None

    def page_url(self, item):
        rel = self.collection.page_rel(item["id"])[len(self.source) + 1:]
        return "/" + rel[:-len(".html")]

    def product_block(self, item):
        """Blok na stránku kusu, prázdný text u kusu, který koupit nejde."""
        if not self.for_sale(item):
            return ""
        photo = (item.get("fotky") or [None])[0]
        length, width, height = self._value(item, self.size, millimetres) or (None, None, None)

        def cm(mm):
            return None if mm is None else "%d.%d" % divmod(mm, 10)
        return script("product", {
            "type": "product", "name": plain(item.get(self.collection.title)) or item["id"], "url": self.page_url(item),
            "images": [{"name": "/" + photo["src_male"].lstrip("/"), "description": plain(photo.get("alt"))}] if photo else [],
            "variants": [{"code": item["id"], "stock": "1.000", "unit": "ks", "weight": weight_text(self.grams(item)),
                          "width": cm(width), "height": cm(height), "depth": cm(length), "price": amount_text(self.amount(item)),
                          "includingVat": True, "vatRate": self.vat_rate, "currencyCode": self.currency}]})

    def order_url(self, item):
        return "/%s?code=%s" % (self.pages["order"], item["id"])

    def money(self, amount):
        """239000 → „2 390 Kč“, 1290 v EUR → „12,90 €“ (pevné mezery)."""
        whole, rest = divmod(amount, 100)
        text = "{:,}".format(whole).replace(",", NBSP)
        if rest or self.currency != "CZK":
            text += ",%02d" % rest
        return text + NBSP + CURRENCIES[self.currency]

    # ── doprava ──
    def shipping_methods(self, data):
        """Nabízené způsoby dopravy z dat kolekce delivery (rozparsovaný JSON), v pořadí z panelu a ve tvaru GET
        /api/shipping-methods. Navíc nesou delivery: personal = vyzvednutí, address = na adresu, branch = výdejní místo."""
        first, out = self.delivery.states[0][0], []
        for x in CO.live(data.get(CO.LIST) or []):
            if x.get("stav") != first:
                continue
            try:
                delivery, carrier = method(x.get("zpusob") or "")
                price, until = minor(x.get("cena")) or 0, grams(x.get("do_kg"))
            except ShopError as e:
                raise ShopError("%s, doprava %s: %s" % (self.delivery.file, x.get("id"), e)) from None
            out.append({
                "guid": x["id"], "name": plain(x.get("nazev")) or x["id"], "description": plain(x.get("popis")) or None,
                "shippingCompany": {"code": carrier, "name": CARRIERS[carrier]} if carrier else None, "delivery": delivery,
                "priceList": {"priceTiers": [{"countryCode": self.country, "currencyCode": self.currency,
                                              "weightUntil": weight_text(until), "price": amount_text(price),
                                              "includingVat": True, "vatRate": self.vat_rate}]}})
        return out

    @staticmethod
    def shipping_price(m):
        """Cena způsobu dopravy v haléřích, 0 = zdarma."""
        return minor(m["priceList"]["priceTiers"][0]["price"])

    def fits(self, m, item):
        """Jde kus poslat tímhle způsobem? Dopravce potřebuje hmotnost a kus se musí vejít do limitu. Totéž pravidlo má
        PHP část (shop/lib/Shop.php, shippingMethods) a rozhoduje ona."""
        weight, until = self.grams(item), grams(m["priceList"]["priceTiers"][0]["weightUntil"])
        if weight is None:
            return m["shippingCompany"] is None
        return until is None or weight <= until

    def eshop_block(self, methods, seller):
        """Blok na stránku objednávky ve tvaru GET /api/eshop. seller = contactInformation a billingInformation
        prodejce, jdou do potvrzení objednávky a k odstoupení. registration je zápis v rejstříku (§ 435 občanského
        zákoníku), nepovinný je jen on a vatId."""
        contact, billing = seller["contactInformation"], seller["billingInformation"]
        need = {"eshopName": contact, "email": contact, "phone": contact, "billingName": billing,
                "companyId": billing["company"], "streetAddress": billing["address"], "city": billing["address"],
                "zip": billing["address"]}
        missing = [k for k, v in need.items() if not v.get(k)]
        if missing:
            raise ShopError("Údajům prodejce chybí %s, bez nich nejde potvrdit objednávku." % ", ".join(missing))
        return script("eshop", {
            "contactInformation": contact, "billingInformation": dict(billing, country={"countryCode": self.country}),
            "settings": {"vatPayer": self.vat_payer}, "currencies": [{"code": self.currency, "isDefault": True}],
            "shippingMethods": methods})

    # ── PHP část ve složce webu ──
    def web_file(self):
        """<path>/web.php: nastavení webu z cms.toml, které PHP část potřebuje. Tajné údaje sem nepatří."""
        def php(v):
            return "'%s'" % str(v).replace("\\", "\\\\").replace("'", "\\'")
        page = self.collection.page[len(self.source) + 1:]
        rows = [("root", "/".join([".."] * (self.path.count("/") + 1))), ("url", self.url), ("product", page),
                ("order", self.pages["order"] + ".html"), ("done", "/" + self.pages["done"]),
                ("terms", self.pages["terms"] + ".html"), ("withdrawal", "/" + self.pages["withdrawal"])]
        return ("<?php\n// Khoder CMS %s: nastavení webu pro prodej. Píše ho build z cms.toml, ručně se neupravuje.\nreturn [\n%s];\n"
                % (AD.VERSION, "".join("    %s => %s,\n" % (php(k), php(v)) for k, v in rows)))

    def files(self):
        """{cesta v repu: text} PHP části a skriptu do stránek, jak mají ležet ve složce webu."""
        base = "%s/%s/" % (self.source, self.path)
        out = {base + f.relative_to(SRC).as_posix(): f.read_text(encoding="utf-8")
               for f in sorted(SRC.rglob("*")) if f.is_file() and f.suffix in (".php", ".js")}
        out[base + WEB_FILE] = self.web_file()
        return out

    def stale(self):
        """Soubory PHP části, které ve složce webu chybí, liší se od motoru, nebo tam přebývají."""
        want = self.files()
        out = []
        for rel, text in want.items():
            p = self.root / rel
            if not p.is_file() or p.read_text(encoding="utf-8") != text:
                out.append(rel)
        base = self.root / self.source / self.path
        have = {p.relative_to(self.root).as_posix() for p in base.rglob("*")
                if p.is_file() and p.suffix in (".php", ".js")} if base.is_dir() else set()
        return out + sorted(have - set(want))

    def sync(self):
        """Zapíše PHP část do složky webu (volá build webu). Vrací změněné soubory."""
        want, changed = self.files(), self.stale()
        for rel in changed:
            p = self.root / rel
            if rel not in want:
                p.unlink()                           # soubor starší verze motoru
                continue
            p.parent.mkdir(parents=True, exist_ok=True)
            with open(p, "w", encoding="utf-8", newline="") as f:
                f.write(want[rel])
        return changed


def method(value):
    """(kam zboží jde: personal, address, branch; kód dopravce, nebo None) způsobu dopravy z dat webu."""
    if value == "osobni":
        return "personal", None
    if value == "adresa":
        return "address", None
    home = value.endswith("-domu")
    carrier = value[:-5] if home else value
    if carrier not in CARRIERS:
        raise ShopError("neznámý způsob dopravy %r (umím osobni, adresa, %s)"
                        % (value, ", ".join("%s, %s-domu" % (c, c) for c in CARRIERS)))
    return "address" if home else "branch", carrier


# ── správa objednávek z editoru ──
class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Přesměrování je chyba: token by odešel na cizí nebo nešifrovanou adresu a z POST by se stal GET."""

    def redirect_request(self, *args):
        return None


class Client:
    """Volá <web>/<path>/sprava.php s tokenem. Token zná jen server editoru a PHP část, prohlížeč ne."""

    def __init__(self, url, token, timeout=35):
        u = urllib.parse.urlsplit(url)
        if u.scheme != "https" and u.hostname not in ("127.0.0.1", "localhost"):
            raise ValueError("Správa objednávek jde jen přes https://, ne %r." % url)
        self.url, self.token, self.timeout = url.rstrip("/") + "/sprava.php", token, timeout
        self.open = urllib.request.build_opener(_NoRedirect).open

    def _send(self, action, params, data, user):
        url = "%s?%s" % (self.url, urllib.parse.urlencode(dict(params or {}, a=action)))
        req = urllib.request.Request(url, headers={"X-Prodej-Token": self.token, "Accept": "application/json",
                                                   "X-Prodej-Kdo": urllib.parse.quote(user or "")})
        if data is not None:
            req.data = json.dumps({"data": data}).encode("utf-8")
            req.add_header("Content-Type", "application/json")
        try:
            with self.open(req, timeout=self.timeout) as r:
                return r.headers.get_content_type(), r.read()
        except urllib.error.HTTPError as e:
            with e:
                raw = e.read()
            try:
                msg = json.loads(raw)["errors"][0]["message"]
            except (ValueError, KeyError, TypeError, IndexError):
                raise Fail(for_admin("Přehled objednávek teď nejde načíst.", "%s vrátil %d." % (self.url, e.code)),
                           code="shop", status=502) from None
            raise Fail(msg, code="shop", status=e.code if e.code in (404, 409, 422) else 502) from None
        except (urllib.error.URLError, OSError) as e:
            raise Fail(for_admin("Přehled objednávek teď nejde načíst, zkuste to za chvíli znovu.",
                                 "%s neodpovídá (%s)." % (self.url, getattr(e, "reason", e))),
                       code="shop", status=502) from None

    def call(self, action, params=None, data=None, user=""):
        """Zavolá akci správy a vrátí data odpovědi. data = tělo požadavku, None = čtení."""
        ct, raw = self._send(action, params, data, user)
        try:
            return json.loads(raw)["data"]
        except (ValueError, KeyError, TypeError):
            raise Fail(for_admin("Přehled objednávek teď nejde načíst.", "%s nevrátil JSON (%s)." % (self.url, ct)),
                       code="shop", status=502) from None

    def label(self, code, user=""):
        """Štítek zásilky objednávky jako PDF."""
        _, raw = self._send("label", {"code": code}, None, user)
        if not raw.startswith(b"%PDF"):
            raise Fail("Dopravce nevrátil štítek. Zkuste to znovu.", code="shop", status=502)
        return raw


def client(site, token, url=None):
    """Client pro web s [shop]. token = CMS_SHOP_TOKEN, týž jako v nastavení prodeje na serveru, url = adresa PHP
    části, výchozí podle [deploy] site. None = web neprodává, nebo editor token nemá."""
    shop = load(site.root, site.config)
    if shop is None or not token:
        return None
    return Client(url or "%s/%s" % (shop.url, shop.path), token)
