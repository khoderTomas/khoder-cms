# -*- coding: utf-8 -*-
"""Měření na webu (0.7.0): datová vrstva v názvech GA4, souhlas návštěvníka, Google Tag Manager a nákup ze serveru.

Kdo co dělá:
  measurement.py     (tady) čte [measurement] z cms.toml a nastavení webu, vyrábí bloky do stránek a kontroluje je
                     proti plánu měření, kopíruje skripty do složky webu
  tagmanager.py      z téhož plánu a nastavení vyrobí kontejner pro import do Google Tag Manageru
  measuring.py       panel Měření v editoru
  measurement/       plan.json (které události web hlásí, kdy a proč), mereni.js (prohlížeč) a PHP část (souhlas,
                     zdroj poptávek a objednávek, odeslání nákupu a vratky do GA4)
  webpart.py         kopírování PHP části a volání správy, společné s prodejem a poptávkami; společné třídy PHP jsou v php/

Majitel webu vyplní jen identifikátory. Co stránka je a co ukazuje, ví build a zapíše to do HTML, takže kontejner nic
nehledá v textu ani ve vzhledu stránky a úprava textu měření nerozbije:

  <!-- Google Tag Manager -->
  <script type="application/json" data-mereni="page">{"container", "host", "consent": {…}, "layer": {"page": {…}, "platforms": {…}}}</script>
  <script src="/mereni/mereni.js" defer></script>
  <!-- End Google Tag Manager -->

Komentáře kolem bloku drží náhled v editoru (view.py), který podle nich měření ze stránky vyndá.

Texty o souhlasu patří webu. Prvek s data-mereni-for="analytics|marketing" (odstavec lišty, účel, řádek o cookies) je
vidět, jen když web pro ten účel nějakou platformu má, a prvek s "basic|advanced", jen když web měří v tomhle režimu
souhlasu. Atribut hidden k nim dává build. Jestli zásady webu sedí s tím, co web opravdu dělá, hlídá check().

  [measurement]
  settings = "<soubor>.json"   datový soubor webu s identifikátory, mění ho panel Měření a publikuje se s webem
  events   = "<soubor>.json"   nepovinné: vlastní události webu ve stejném tvaru jako plan.json (events, params), v extend
                               parametry navíc u události, kterou hlásí motor: {"generate_lead": ["has_phone"]}
  path     = "mereni"          složka skriptů pod složkou stránek
  allowed  = ["…"]             cizí domény, ze kterých smí stránka načítat i bez souhlasu (písma, vlastní CDN)

Nastavení webu (settings), povinný je jen container a ga4:
  {"container": "GTM-…", "ga4": "G-…",
   "google_ads": {"id": "AW-…", "labels": {"purchase": "…", "generate_lead": "…", "contact_click": "…"}},
   "lead_value": 1500,           průměrná hodnota poptávky bez DPH, podle ní reklamy poznají, kolik smí poptávka stát
   "consent": {"mode": "basic", "revision": 1, "months": 12, "remind": 6},
   "origin": "/…", "environment": "&gtm_auth=…&gtm_preview=…&gtm_cookies_win=x", "gateways": ["stripe.com"],
   "custom_html": false}

Klíč pro odeslání ze serveru (GA4 Measurement Protocol) sem nepatří. Vkládá se v panelu Měření a drží ho jen evidence
na serveru webu. Její umístění a token pro editor má soubor <složka webu>.mereni.php (measurement/lib/Site.php).
"""
import argparse
import json
import re
import sys
from decimal import ROUND_HALF_UP, Decimal
from html import escape as html_escape, unescape
from pathlib import Path

import adapter as AD
import blocks as B
import webpart as WP

PLAN_FILE = WP.ENGINE / "measurement" / "plan.json"
KEYS = {"settings", "events", "path", "allowed"}
SETTINGS = {"container", "environment", "origin", "ga4", "google_ads", "lead_value", "consent", "gateways", "custom_html"}
CONSENT = {"mode": "basic", "revision": 1, "months": 12, "remind": 6}
MODES = ("basic", "advanced")
IDS = {"container": (r"GTM-[A-Z0-9]{4,10}", "GTM-XXXXXXX"), "ga4": (r"G-[A-Z0-9]{6,14}", "G-XXXXXXXXXX")}
ADS = (r"AW-\d{6,14}", "AW-XXXXXXXXX")
LABEL = r"[A-Za-z0-9_-]{6,40}"
LABELS = ("purchase", "generate_lead", "contact_click")
# platforma → účel, ke kterému potřebuje souhlas návštěvníka
PURPOSES = {"ga4": "analytics", "google_ads": "marketing"}
GATEWAYS = ["stripe.com", "gopay.cz", "gopay.com", "comgate.cz", "payu.com", "csob.cz", "gpwebpay.com"]
BLOCK_RE = re.compile(r"[ \t]*<!-- Google Tag Manager -->.*?<!-- End Google Tag Manager -->\n?", re.S)
NOSCRIPT_RE = re.compile(r"[ \t]*<!-- Google Tag Manager \(noscript\) -->.*?<!-- End Google Tag Manager \(noscript\) -->\n?", re.S)
DATA_RE = re.compile(r'<script type="application/json" data-mereni="(page|event)">(.*?)</script>', re.S)
HEAD_RE = re.compile(r'<meta name="viewport"[^>]*>\n?|<meta charset="[^"]*">\n?|<head[^>]*>\n?')
# v první vrstvě lišty s Google Ads musí být: co s údaji dělá Google (zásady souhlasu uživatelů z EU)
GOOGLE_TERMS = "https://business.safety.google/privacy/"
FOR_RE = re.compile(r'(\bdata-mereni-for="(analytics|marketing|basic|advanced)")(?: hidden)?')
# Zásady webu po větách. Věta z doby, kdy web neměřil, by se zapnutým měřením tvrdila návštěvníkovi opak; podmínka
# („bez souhlasu“, „dokud“) z ní dělá pravdu a na webu bez reklam je pravda i to, že reklamní cookies nepoužívá.
BREAK_RE = re.compile(r"</(?:p|li|h[1-6]|td|th|dt|dd|div|section)>|<br\b[^>]*>", re.I)
SENTENCE_RE = re.compile(r"(?<=[.!?])(?<!např\.)(?<!tzv\.)(?<!resp\.)(?<!popř\.)\s+(?=[„\"(]?[A-ZÁČĎÉĚÍŇÓŘŠŤÚŮÝŽ])")
DENIES_RE = re.compile(r"\bnepoužív(?:á|áme|ají)\b", re.I)
VISITS_RE = re.compile(r"\bměř[ií]cí\b|\banalytick|\bGoogle Analytics\b", re.I)
COOKIES_RE = re.compile(r"\bcookies?\b", re.I)
ADS_WORD_RE = re.compile(r"\b(?:re)?(?:marketing|reklam)|\btřetích stran\b", re.I)
IF_RE = re.compile(r"\b(?:bez|jen|pouze|až|teprve)\b.*\bsouhlas|\bdokud\b|\bpokud\b|\bnepovol|\bodmítn", re.I)
SILENT_RE = re.compile(r"\bne(?:odejd|odesíl|odešl|posíl)\w*", re.I)
TAGS_RE = re.compile(r"<[^>]+>")
# co se načte z cizí domény hned se stránkou, tedy i bez souhlasu; data-src čeká na klik návštěvníka
FOREIGN_RE = re.compile(r'<(?:script|iframe|img|video|source|embed)\b[^>]*(?<![\w-])src="(?:https?:)?//([^/"]+)')
LINK_RE = re.compile(r'<link\b(?=[^>]*\brel="[^"]*\b(?:stylesheet|preload|prefetch|preconnect|modulepreload|icon)\b)[^>]*(?<![\w-])href="(?:https?:)?//([^/"]+)')
SCRIPT_RE = re.compile(r'<script\b(?![^>]*\btype="application/)[^>]*>(.*?)</script>', re.S)
TRACKERS_RE = re.compile(r"\b(?:connect\.facebook\.net|(?:www\.)?clarity\.ms|static\.hotjar\.com|c\.seznam\.cz|analytics\.tiktok\.com|snap\.licdn\.com)\b")
CARD_RE = re.compile(r'\bdata-mereni-item="([^"]*)"')
NAME_RE = re.compile(r"(?!firebase_|ga_|google_|gtag\.|_)[a-z][a-z0-9_]{0,39}")      # jméno události a parametru, které GA4 přijme
OWN_PARAMS = 16                                  # GA4 bere 25 parametrů události, devět jich přidá stránka a modul
KEY_EVENT = 38                                   # delší jméno klíčové události GA4 mlčky zahodí
# Jména, kterými by vlastní událost webu přepsala, co ke každé události dává motor nebo samotná GA4 (parametry stránky
# hlídá plan). session_id návštěvu rozdělí, user_id odejde jako User-ID, page_view přidá zobrazení stránky navíc.
RESERVED = {"events": {"page_view", "session_start", "first_visit", "user_engagement"},
            "params": {"session_id", "user_id", "client_id", "sid", "uid", "cid", "gclid", "dclid", "gbraid", "wbraid", "srsltid", "event_id",
                       "traffic_type", "debug_mode", "ignore_referrer", "engagement_time_msec", "page_title", "language"}}
NUMERIC_RE = re.compile(r"[+-]?\d+([.,]\d+)*([eE][+-]?\d+)?")
_PUA = re.compile("[%s-%s]" % (chr(0xE000), chr(0xF8FF)))    # značky zkušebního buildu (provenance.py)


class MeasurementError(ValueError):
    pass


def plan(own=None, where="vlastní události"):
    """Plán měření motoru, doplněný o vlastní události webu. Web smí přidat, ne měnit, co hlásí motor."""
    p = json.loads(PLAN_FILE.read_text(encoding="utf-8"))
    if not own:
        return p
    if not isinstance(own, dict) or set(own) - {"events", "params", "extend"}:
        raise MeasurementError("%s: znám jen events, params a extend." % where)
    for part in ("params", "events"):
        for name, x in (own.get(part) or {}).items():
            if not NAME_RE.fullmatch(name):
                raise MeasurementError("%s: %s není jméno, které GA4 přijme." % (where, name))
            if name in p[part] or name in RESERVED[part] or (part == "params" and name in p["page"]):
                raise MeasurementError("%s: %s už používá motor nebo GA4, zvolte jiné jméno." % (where, name))
            if part == "params" and x.get("type") not in ("string", "number"):
                raise MeasurementError("%s: parametr %s má mít type string nebo number." % (where, name))
            if part == "events":
                x = dict(x, source="script", own=True)
                rules = x.get("params") or {}
                miss = [k for k in (rules.get("required") or []) + (rules.get("optional") or []) if k not in p["params"]]
                if miss or not x.get("when") or not x.get("why") or x.get("ecommerce"):
                    raise MeasurementError("%s: událost %s potřebuje when, why a jen známé parametry%s."
                                           % (where, name, " (chybí %s)" % ", ".join(miss) if miss else ""))
                if len((rules.get("required") or []) + (rules.get("optional") or [])) > OWN_PARAMS:
                    raise MeasurementError("%s: událost %s má víc než %d parametrů, GA4 by zbytek zahodila." % (where, name, OWN_PARAMS))
                if x.get("key_event") and len(name) > KEY_EVENT:
                    raise MeasurementError("%s: klíčová událost %s má víc než %d znaků." % (where, name, KEY_EVENT))
            p[part][name] = x
    for name, more in (own.get("extend") or {}).items():
        x = p["events"].get(name) or {}
        if x.get("own") or not x.get("params") or not isinstance(more, list):
            raise MeasurementError("%s: %s nejde rozšířit, extend přidává parametry událostem motoru mimo prodej." % (where, name))
        rules = dict(x["params"], optional=(x["params"].get("optional") or []) + more)
        every = (rules.get("required") or []) + rules["optional"]
        miss = [k for k in more if k not in p["params"]]
        if miss or len(set(every)) < len(every) or len(every) > OWN_PARAMS:
            raise MeasurementError("%s: %s rozšířit nejde (%s)." % (where, name, "chybí parametr %s" % ", ".join(miss) if miss
                                   else "parametr je tam dvakrát" if len(set(every)) < len(every) else "nejvýš %d parametrů" % OWN_PARAMS))
        p["events"][name] = dict(x, params=rules)
    return p


def load(root, config=None, overlay=None):
    """Měření podle [measurement] v cms.toml webu, nebo None (web neměří). overlay = {cesta: text} neuloženého nastavení."""
    config = AD.read_config(root) if config is None else config
    return Measurement(root, config, overlay) if config.get("measurement") else None


def script(name, data):
    """JSON blok do stránky. < uvnitř dat se zapíše jako \\u003c, blok tak nejde předčasně ukončit."""
    text = json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")
    return '<script type="application/json" data-mereni="%s">%s</script>' % (name, text)


def plain(value, most=100):
    """Text z dat webu do datové vrstvy: jeden řádek bez značek buildu a bez vlnovky, kterou GA4 dělí pole položky. Delší
    text by GA4 zahodila, prohlížeč (mereni.js) i server (Conversions.php) ho krátí stejně."""
    return " ".join(_PUA.sub("", str(value or "")).replace("~", "-").split())[:most].rstrip()


def sentences(html):
    """[věta], kterou návštěvník na stránce vidí: bez skriptů a částí s hidden, tedy i bez textů pro nepoužitý účel."""
    cut, queue = [], [B.parse(html)]
    while queue:
        for n in queue.pop().children:
            if n.tag in ("head", "script", "style", "template") or "hidden" in n.attrs:
                cut.append((n.s, n.e or n.se))
            else:
                queue.append(n)
    for a, z in sorted(cut, reverse=True):
        html = html[:a] + " " + html[z:]
    text = unescape(TAGS_RE.sub("", BREAK_RE.sub("\n", " ".join(html.split()))))
    return [" ".join(s.split()) for line in text.split("\n") for s in SENTENCE_RE.split(line) if s.strip()]


def net(minor, rate):
    """Cena v haléřích s DPH na částku bez DPH. Stejné zaokrouhlení má PHP část (shop/lib/Money.php)."""
    return int((Decimal(minor) / (1 + Decimal(str(rate or 0)) / 100)).quantize(Decimal(1), ROUND_HALF_UP))


def number(minor):
    """239000 → 2390, 12950 → 129.5"""
    return minor // 100 if minor % 100 == 0 else round(minor / 100, 2)


def settings(data, where="nastavení měření"):
    """Ověřené nastavení webu. Do stránky jdou jen hodnoty, které prošly vzorem."""
    if not isinstance(data, dict):
        raise MeasurementError("%s: čekám objekt." % where)
    unknown = sorted(set(data) - SETTINGS)
    if unknown:
        raise MeasurementError("%s: neznámé klíče %s." % (where, ", ".join(unknown)))
    out = {}
    for key, (pattern, example) in IDS.items():
        v = str(data.get(key) or "").strip()
        if v and not re.fullmatch(pattern, v):
            raise MeasurementError("%s: %s = %r, čekám tvar %s." % (where, key, v, example))
        if v:
            out[key] = v
    ads = data.get("google_ads") or {}
    if ads:
        if not isinstance(ads, dict) or set(ads) - {"id", "labels"} or not re.fullmatch(ADS[0], str(ads.get("id") or "")):
            raise MeasurementError("%s: google_ads potřebuje id ve tvaru %s a nepovinné labels." % (where, ADS[1]))
        labels = {k: v for k, v in (ads.get("labels") or {}).items() if v}
        for k, v in labels.items():
            if k not in LABELS or not re.fullmatch(LABEL, str(v)):
                raise MeasurementError("%s: štítek konverze %s = %r nesedí (znám %s)." % (where, k, v, ", ".join(LABELS)))
        out["google_ads"] = {"id": ads["id"], "labels": labels}
    value = data.get("lead_value")
    if value not in (None, "", 0):
        if not isinstance(value, (int, float)) or isinstance(value, bool) or not 0 < value <= 10 ** 7:
            raise MeasurementError("%s: lead_value = %r, čekám kladné číslo." % (where, value))
        out["lead_value"] = value
    if set(out) - {"lead_value"} and not out.get("container"):
        raise MeasurementError("%s: chybí container (GTM-…), bez něj se nic neměří." % where)
    if out.get("container") and not out.get("ga4"):      # lišta by se ptala na nic a rozhodnutí z té doby by platila dál
        raise MeasurementError("%s: chybí ga4 (G-…), bez něj web nemá co měřit." % where)
    c = dict(CONSENT, **(data.get("consent") or {}))
    if set(c) != set(CONSENT) or c["mode"] not in MODES or not all(isinstance(c[k], int) and 1 <= c[k] <= 999 for k in ("revision", "months", "remind")):
        raise MeasurementError("%s: consent má mode (%s) a čísla revision, months, remind." % (where, " nebo ".join(MODES)))
    if c["months"] > 12:
        raise MeasurementError("%s: souhlas platí nejvýš 12 měsíců." % where)
    out["consent"] = c
    for key, pattern in (("origin", r"(?:https://[a-z0-9.-]+)?(?:/[A-Za-z0-9_-]+)+"),
                         ("environment", r"&gtm_auth=[\w-]+&gtm_preview=env-\d+&gtm_cookies_win=x")):
        v = data.get(key)
        if v and not re.fullmatch(pattern, str(v)):
            raise MeasurementError("%s: %s = %r nemá čekaný tvar." % (where, key, v))
        if v:
            out[key] = v
    gateways = data.get("gateways", GATEWAYS)
    if not isinstance(gateways, list) or not all(re.fullmatch(r"[a-z0-9-]+(\.[a-z0-9-]+)+", str(g)) for g in gateways):
        raise MeasurementError("%s: gateways je seznam domén platebních bran." % where)
    out["gateways"] = gateways
    out["custom_html"] = data.get("custom_html") is True
    return out


class Measurement(WP.Part):
    SRC, WHAT = "measurement", "měření"
    SUFFIXES = (".php", ".js", ".css", ".json")

    def __init__(self, root, config, overlay=None):
        m = config["measurement"]
        if not isinstance(m, dict) or set(m) - KEYS or not m.get("settings"):
            raise MeasurementError("cms.toml [measurement] zná jen %s a settings je povinné." % ", ".join(sorted(KEYS)))
        dep = config.get("deploy") or {}
        self.root = Path(root)
        self.selling = bool(config.get("shop"))
        self.source = dep.get("source", "dist")
        self.url = (dep.get("site") or "").rstrip("/")
        self.host = re.sub(r"^https?://(?:www\.)?", "", self.url).split("/")[0].split(":")[0]
        self.file, self.own = m["settings"], m.get("events")
        self.path = str(m.get("path") or "mereni").strip("/")
        self.allowed = {self.host, "www." + self.host, *(m.get("allowed") or [])}
        if not re.fullmatch(r"[a-z0-9_-]+", self.path):
            raise MeasurementError("cms.toml [measurement]: path smí mít jen malá písmena, číslice a pomlčku.")
        self.settings = settings(self._read(self.file, overlay), self.file)
        self.plan = plan(self._read(self.own, overlay), self.own) if self.own else plan()

    def _read(self, rel, overlay):
        text = (overlay or {}).get(rel)
        try:
            return json.loads((self.root / rel).read_text(encoding="utf-8") if text is None else text)
        except FileNotFoundError:
            raise MeasurementError("cms.toml [measurement]: %s chybí." % rel) from None
        except json.JSONDecodeError as e:
            raise MeasurementError("%s nejde přečíst: %s" % (rel, e)) from None

    # ── co je zapnuté ──
    @property
    def on(self):
        """Měří web? Bez kontejneru zůstanou stránky beze změny, i s Tag Managerem, který už mají."""
        return bool(self.settings.get("container"))

    def platforms(self):
        return {k: self.settings[k]["id"] if k == "google_ads" else self.settings[k] for k in PURPOSES if self.settings.get(k)}

    def purposes(self):
        """Účely, na které se lišta ptá: jen ty, které vyplněné platformy potřebují."""
        need = {PURPOSES[k] for k in self.platforms()}
        return [p for p in ("analytics", "marketing") if p in need]

    # ── bloky do stránek ──
    def page_block(self, page_type, content_group="", language="cs", currency="CZK"):
        """Nastavení a datová vrstva stránky. page_type je z číselníku plánu, content_group je název skupiny pro lidi."""
        types = self.plan["page"]["page_type"]["values"]
        if page_type not in types:
            raise MeasurementError("Typ stránky %r plán nezná (%s)." % (page_type, ", ".join(types)))
        s = self.settings
        page = {"page_type": page_type, "content_group": plain(content_group) or page_type, "page_language": language}
        layer = {"page": page, "platforms": self.platforms()}
        if not s["custom_html"]:
            layer["gtm.blocklist"] = ["customScripts"]       # v kontejneru nejde pustit vlastní HTML ani JavaScript
        data = {"container": s["container"], "host": self.host, "currency": currency,
                "consent": dict(s["consent"], purposes=self.purposes()), "gateways": s["gateways"], "layer": layer}
        data.update({k: s[k] for k in ("lead_value", "origin", "environment") if s.get(k)})
        return script("page", data)

    def head(self, *a, **k):
        return ("<!-- Google Tag Manager -->\n%s\n<script src=\"/%s/mereni.js\" defer></script>\n<!-- End Google Tag Manager -->\n"
                % (self.page_block(*a, **k), self.path))

    def for_purposes(self, html):
        """Texty a tlačítka lišty podle účelů, které web používá, a podle režimu souhlasu (data-mereni-for): co neplatí, je
        skryté. Web, který skládá lištu ze šablony, jí tím projde už šablonu, jinak by se stránka po každém kroku buildu
        lišila."""
        used = self.purposes() + ([self.settings["consent"]["mode"]] if self.on else [])
        return FOR_RE.sub(lambda m: m.group(1) + ("" if m.group(2) in used else " hidden"), html)

    def inject(self, html, *a, **k):
        """Stránka s blokem měření, opakovaně beze změny. Blok nahradí dosavadní vložení GTM, nebo se vloží na začátek
        hlavičky, aby byl skript před ostatními skripty stránky. Google dává svůj kód se stejnými komentáři: vedle bloku
        měření zůstane a ohlásí ho check(). Web bez kontejneru blok nemá a jeho dosavadní GTM běží dál, dokud správce
        nevyplní identifikátory."""
        own = lambda x: 'data-mereni="page"' in x.group()                                           # noqa: E731
        if not self.on:
            return self.for_purposes(BLOCK_RE.sub(lambda x: "" if own(x) else x.group(), html))
        html = self.for_purposes(NOSCRIPT_RE.sub("", html))
        block, found = self.head(*a, **k), list(BLOCK_RE.finditer(html))
        if found:
            m = next(filter(own, found), found[0])
            return html[:m.start()] + block + html[m.end():]
        end = max((m.end() for m in HEAD_RE.finditer(html[:html.find("</head>")])), default=None)
        if end is None:
            raise MeasurementError("Stránka nemá <head>, měření není kam vložit.")
        return html[:end] + block + html[end:]

    def item(self, code, name, price=None, vat=0, category=(), brand="", variant="", availability="", quantity=1):
        """Položka ve tvaru GA4. price = cena v haléřích s DPH, vat = sazba v procentech; do GA4 jde cena bez DPH.
        Položka na poptávku cenu nemá. category = nejvýš pět úrovní od nejširší. Kód se nekrátí, dva kusy by splynuly."""
        out = {"item_id": plain(code, None), "item_name": plain(name), "item_brand": plain(brand), "item_variant": plain(variant),
               "item_availability": availability}
        for i, c in enumerate([plain(c) for c in category if plain(c)][:5]):
            out["item_category" + (str(i + 1) if i else "")] = c
        if price is not None:
            out["price"] = number(net(price, vat))
        out["quantity"] = quantity
        return {k: v for k, v in out.items() if v != ""}

    def ecommerce(self, items, currency="CZK", **more):
        """Objekt ecommerce: value je součet price × quantity, bez cen chybí i currency."""
        out = dict(more)
        if items and all("price" in x for x in items):
            out.update(currency=currency, value=round(sum(x["price"] * x["quantity"] for x in items), 2))
        return dict(out, items=items)

    def event_block(self, name, ecommerce=None, params=None):
        """Událost, která platí hned po zobrazení stránky (view_item). Blok patří do hlavičky, do rozvržení nezasahuje."""
        if not self.on:
            return ""
        data = {"event": name}
        data.update({"event_params": params} if params else {})
        data.update({"ecommerce": ecommerce} if ecommerce else {})
        bad = problems(self.plan, data)
        if bad:
            raise MeasurementError("Událost %s: %s." % (name, "; ".join(bad)))
        return script("event", data)

    def card(self, item, list_id, list_name, index):
        """Atribut karty ve výpisu (s mezerou na začátku). index = pořadí ve výpisu od nuly. Měření do rozvržení stránky
        nepřidává žádný prvek: vzhled webu smí karty počítat (:last-child, :nth-child)."""
        if not self.on:
            return ""
        x = dict(item, item_list_id=list_id, item_list_name=plain(list_name), index=index)
        bad = _items(self.plan, [x])
        if bad:
            raise MeasurementError("Výpis %s: %s." % (list_id, "; ".join(bad)))
        return ' data-mereni-item="%s"' % html_escape(json.dumps(x, ensure_ascii=False, separators=(",", ":")))

    # ── kontrola ──
    def check(self, html):
        """[problém] stránky: blok měření právě jednou, události a karty výpisů podle plánu, lišta souhlasu a její odkaz."""
        if not self.on:
            return []
        out = []
        found = [(m.group(1), json.loads(m.group(2)) if _json(m.group(2)) else None) for m in DATA_RE.finditer(html)]
        if [n for n, _ in found].count("page") != 1:
            out.append("blok měření má být na stránce právě jednou")
        if any(d is None for _, d in found):
            out.append("blok měření není platný JSON")
        # v celé stránce: blok měření adresu Googlu nenese a cizí vložení může mít kolem sebe stejné komentáře
        extra = re.findall(r"googletagmanager\.com/(?:gtm|gtag/js|ns)[^\"' ]*", html)
        if extra:
            out.append("druhé vložení Google Tag Manageru mimo modul (%s), měřilo by se dvakrát" % extra[0])
        out += ["%s: %s" % (d.get("event"), p) for name, d in found if d and name == "event" for p in problems(self.plan, d)]
        for text in CARD_RE.findall(html):
            x = json.loads(unescape(text)) if _json(unescape(text)) else None
            bad = _items(self.plan, [x]) if x and x.get("item_list_id") and x.get("item_list_name") else ["karta výpisu není platná"]
            out += ["karta %s: %s" % ((x or {}).get("item_id", "?"), p) for p in bad]
        if 'data-mereni="consent"' not in html:
            out.append("chybí lišta souhlasu (data-mereni=\"consent\"), návštěvník nemá jak měření povolit")
        else:
            used = self.purposes()
            out += ["lišta se neptá na účel %s, i když ho web používá (data-mereni-purpose=\"%s\")" % (p, p)
                    for p in used if len(used) > 1 and 'data-mereni-purpose="%s"' % p not in html]
            if "marketing" in used and GOOGLE_TERMS not in html:
                out.append("lišta s Google Ads má odkázat na to, jak Google s údaji nakládá (%s)" % GOOGLE_TERMS)
        if 'data-mereni="consent-open"' not in html:
            out.append("chybí odkaz, kterým se volba souhlasu dá změnit (data-mereni=\"consent-open\")")
        if _page_type(html) == "legal":
            out += self._policy(html)
        foreign = {*FOREIGN_RE.findall(html), *LINK_RE.findall(html), *TRACKERS_RE.findall(" ".join(SCRIPT_RE.findall(html)))}
        out += ["obsah z cizí domény %s se načte i bez souhlasu, do allowed v cms.toml [measurement] patří, jen když souhlas nepotřebuje" % h
                for h in sorted(foreign - self.allowed)]
        return out

    def _policy(self, html):
        """[problém] zásad webu proti tomu, co web opravdu dělá. Čte se jen to, co návštěvník vidí."""
        out, ads, open_ = [], "marketing" in self.purposes(), self.settings["consent"]["mode"] == "advanced"
        said = sentences(html)
        for s in said:
            quote = s if len(s) <= 160 else s[:157].rstrip() + "…"
            if DENIES_RE.search(s) and (COOKIES_RE.search(s) or VISITS_RE.search(s)) and not IF_RE.search(s) \
                    and (ads or VISITS_RE.search(s) or not ADS_WORD_RE.search(s)):
                out.append("stránka říká „%s“, ale web měří. Nejdřív opravte text" % quote)
            elif open_ and SILENT_RE.search(s):
                out.append("stránka říká „%s“, ale v režimu advanced dostane Google zprávu bez cookies i bez souhlasu" % quote)
        if any("Google Analytics" in s for s in said):
            if ads and not any("Google Ads" in s for s in said):
                out.append("stránka popisuje Google Analytics, ale o Google Ads neříká nic")
            if open_ and not re.search(r'data-mereni-for="advanced"(?! hidden)', html):
                out.append("stránka popisuje Google Analytics, ale neříká, co Google dostane bez souhlasu (data-mereni-for=\"advanced\")")
        return out

    # ── přehled pro editor ──
    def usage(self, pages):
        """Co stránky {adresa: html} hlásí: {total, used, problems, events: {událost: {all, pages}}}. Událost, kterou web
        nemá čím vyvolat, v events chybí. Vlastní události hlásí skripty webu (script), ve stránkách vidět nejsou."""
        found, bad = {}, []

        def add(name, slug):
            found.setdefault(name, []).append(slug)
        for slug, html in pages.items():
            bad += [{"page": slug, "text": t} for t in self.check(html)]
            for name in {json.loads(m.group(2)).get("event") for m in DATA_RE.finditer(html) if m.group(1) == "event" and _json(m.group(2))}:
                add(name, slug)
            if CARD_RE.search(html):
                add("view_item_list", slug)
                add("select_item", slug)
            for mark, names in (("data-mereni-form=", ("form_start", "generate_lead", "form_error")), ("data-mereni-cta=", ("select_content",)),
                                ('data-prodej="order"', ("begin_checkout", "add_shipping_info", "add_payment_info", "checkout_error"))):
                if mark in html:
                    for name in names:
                        add(name, slug)
            if re.search(r'href="(?:tel:|mailto:|https://wa\.me/)|data-mereni-contact=', html):
                add("contact_click", slug)
        legal = [slug for slug, html in pages.items() if _page_type(html) == "legal"]
        if self.on and not any("Google Analytics" in s for slug in legal for s in sentences(pages[slug])):
            bad.append({"page": legal[0] if legal else "web", "text": "zásady webu neříkají, že měří přes Google Analytics (stránka typu legal)"})
        out = {k: {"all": len(set(v)) == len(pages), "pages": sorted(set(v))} for k, v in found.items()}
        out.update({k: {"all": False, "pages": [], "script": True} for k, v in self.plan["events"].items() if v.get("own")})
        if self.selling:
            out.update({k: {"all": False, "pages": [], "server": True} for k in ("purchase", "refund")})
        return {"total": len(pages), "used": len([k for k in out if k in self.plan["events"]]), "problems": bad, "events": out}

    def samples(self, pages):
        """{událost: záznam datové vrstvy} z opravdových stránek webu, pro panel a dokumentaci."""
        out = {}
        for html in pages.values():
            for m in DATA_RE.finditer(html):
                if m.group(1) == "event" and _json(m.group(2)):
                    e = json.loads(m.group(2))
                    out.setdefault(e.get("event"), e)
            card = CARD_RE.search(html)
            if card and "view_item_list" not in out and _json(unescape(card.group(1))):
                x = json.loads(unescape(card.group(1)))
                of = {k: x.pop(k) for k in ("item_list_id", "item_list_name")}
                out["view_item_list"] = {"event": "view_item_list", "ecommerce": dict(of, items=[x])}
                out["select_item"] = {"event": "select_item", "ecommerce": dict(of, items=[x])}
        return out

    # ── PHP část a skripty ve složce webu (webpart.Part) ──
    def web_config(self):
        return {"url": self.url}                     # ostatní čte PHP ze stránek webu (lib/Site.php)

    def files(self):
        """Plán je na webu i s vlastními událostmi webu, čte ho ladění."""
        plan = json.dumps(self.plan, ensure_ascii=False, separators=(",", ":")) + "\n"
        return dict(super().files(), **{"%s/%s/%s" % (self.source, self.path, PLAN_FILE.name): plan})


# ── událost proti plánu ──
def _json(text):
    try:
        return isinstance(json.loads(text), dict)
    except ValueError:
        return False


def _page_type(html):
    text = next((m.group(2) for m in DATA_RE.finditer(html) if m.group(1) == "page"), "")
    return json.loads(text)["layer"]["page"]["page_type"] if _json(text) else None


def _type(kind, v):
    if kind == "number":
        return isinstance(v, (int, float)) and not isinstance(v, bool)
    if kind == "currency":
        return isinstance(v, str) and re.fullmatch(r"[A-Z]{3}", v) is not None
    if kind == "items":
        return isinstance(v, list) and all(isinstance(x, dict) for x in v)
    return isinstance(v, str) and 0 < len(v) <= 100


def _items(p, items):
    out = []
    for i, x in enumerate(items):
        for k, rule in p["item"].items():
            if rule.get("required") and not x.get(k):
                out.append("položka %d nemá %s" % (i + 1, k))
        for k, v in x.items():
            rule = p["item"].get(k)
            if rule is None:
                out.append("položka %d: %s plán nezná" % (i + 1, k))
            elif not _type(rule["type"], v) or (rule.get("values") and v not in rule["values"]):
                out.append("položka %d: %s = %r nemá být" % (i + 1, k, v))
    return out


def problems(p, e):
    """[co nesedí] události {event, event_params, ecommerce} proti plánu p. Stejná pravidla má ladění na webu (ladeni.js)."""
    name = e.get("event")
    spec = p["events"].get(name)
    if spec is None:
        return ["událost %s v plánu není" % name]
    out = []
    for part, rules, types in (("event_params", spec.get("params") or {}, p["params"]), ("ecommerce", spec.get("ecommerce") or {}, p["params"])):
        data = e.get(part) or {}
        need, may = rules.get("required") or [], rules.get("optional") or []
        out += ["chybí %s" % k for k in need if data.get(k) in (None, "", [])]
        for k, v in data.items():
            if k not in need and k not in may:
                out.append("%s v plánu u téhle události není" % k)
            elif not _type(types[k]["type"], v):
                out.append("%s = %r nemá být" % (k, v))
            elif types[k].get("dimension") and types[k]["type"] == "string" and NUMERIC_RE.fullmatch(v):
                out.append("%s = %r vypadá jako číslo, GA4 by ho v přehledu přepsala" % (k, v))
    ec = e.get("ecommerce") or {}
    out += ["value bez currency"] if any("value" in x and "currency" not in x for x in (ec, e.get("event_params") or {})) else []
    items = ec.get("items") or []
    out += _items(p, items)
    if "value" in ec and items and name != "refund" and all("price" in x for x in items):
        total = round(sum(x["price"] * x.get("quantity", 1) for x in items), 2)
        if abs(total - ec["value"]) > 0.01:
            out.append("value %s není součet položek %s" % (ec["value"], total))
    return out


def main(argv=None):
    a = argparse.ArgumentParser(description="Měření webu podle cms.toml [measurement].")
    a.add_argument("co", choices=["kontrola", "kontejner", "ga4"], help="kontrola stránek, kontejner pro GTM, nebo co nastavit v GA4")
    a.add_argument("--root", default=".", help="složka webu")
    a.add_argument("--out", help="kam zapsat (kontejner)")
    x = a.parse_args(argv)
    try:
        m = load(x.root)
        if m is None:
            print("cms.toml nemá [measurement], web neměří.")
            return 1
        pages = {p.relative_to(m.root).as_posix(): p.read_text(encoding="utf-8") for p in sorted((m.root / m.source).rglob("*.html"))}
        usage = m.usage(pages)
        if x.co == "kontrola":
            for t in usage["problems"]:
                print("%(page)s: %(text)s" % t)
            print("měření: %d stránek, %d nálezů" % (len(pages), len(usage["problems"])))
            return 1 if usage["problems"] else 0
        import tagmanager as TM
        if x.co == "ga4":
            print(TM.ga4_setup(m, usage["events"]))
            return 0
        text = json.dumps(TM.container(m), ensure_ascii=False, indent=2) + "\n"
        if x.out:
            Path(x.out).write_text(text, encoding="utf-8", newline="\n")
            print("kontejner: %s" % x.out)
        else:
            print(text)
        return 0
    except MeasurementError as e:
        print("měření: %s" % e)
        return 1


if __name__ == "__main__":
    sys.exit(main())
