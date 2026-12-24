# -*- coding: utf-8 -*-
"""Panel Měření v editoru (0.7.0): co stránky webu hlásí, jestli je v Tag Manageru publikovaný ten správný kontejner,
uložení identifikátorů a spojení s PHP částí měření na webu.

  panel(editor)          nastavení, plán a kontrola stránek, všechno z repa
  container(m)           co je publikované u Googlu: kontejner proti nastavení webu a kroky v GA4 a Google Ads, které jsou hotové
  save(editor, d)        nové nastavení: datový soubor a všechny stránky s blokem měření, na web až s Publikovat
  client(site, token)    konverze, souhlasy a klíč Measurement Protocolu (measurement/sprava.php)
"""
import copy
import gzip
import hashlib
import json
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from html import unescape
import urllib.error
import urllib.request

import apply as A
import measurement as ME
import tagmanager as TM
import webpart as WP

Fail = A.Fail
GTM, LIBRARY = ("https://www.googletagmanager.com/%s?id=" % x for x in ("gtm.js", "gtag/js"))
NB = chr(160)
LIVE_S = 600                                     # jak dlouho platí, co jsme u Googlu zjistili
# hodnoty nastavení v souhrnu změn; štítky konverzí Google Ads každý zvlášť, ať je vidět i oprava překlepu
LABELS = (("container", "Google Tag Manager"), ("ga4", "Google Analytics 4"), ("google_ads", "Google Ads, účet"), ("purchase", "Google Ads, nákup"),
          ("generate_lead", "Google Ads, poptávka"), ("contact_click", "Google Ads, klik na kontakt"), ("lead_value", "Hodnota poptávky"),
          ("mode", "Bez rozhodnutí návštěvníka"), ("revision", "Znění souhlasu"))
MODES = {"basic": "neodejde nic", "advanced": "odejde adresa stránky, IP adresa a prohlížeč, bez cookies"}
_live, _lock = {}, threading.Lock()


class Client(WP.Client):
    """Volá <web>/<path>/sprava.php s tokenem ze souboru <složka webu>.mereni.php."""
    CODE, HEADER, LIST = "measurement", "Mereni", "konverzí"


def client(site, token, url=None):
    """Client pro web s [measurement]. token = CMS_MEASUREMENT_TOKEN, týž jako v nastavení měření na serveru, url = adresa
    PHP části, výchozí podle [deploy] site. None = web neměří, nebo editor token nemá."""
    m = ME.load(site.root, site.config)
    return Client(url or "%s/%s" % (m.url, m.path), token) if m is not None and token else None


def _version(raw):
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:16]


def _read(editor):
    m = ME.load(editor.root, editor.site.config)
    return m, (editor.root / m.file).read_text(encoding="utf-8")


def panel(editor):
    """Data panelu z repa. Konverze (server) a stav kontejneru si panel bere zvlášť, čekají na síť."""
    m, raw = _read(editor)
    pages = {s: editor.read_page(s) for s in sorted(editor.registry())}
    usage = m.usage(pages) if m.on else {"total": len(pages), "used": 0, "problems": [], "events": {}}
    return {"now": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "site": m.url, "on": m.on, "selling": m.selling, "v": _version(raw), "settings": m.settings,
            "pending": m.file in editor.journal.unpublished_files(),
            "purposes": m.purposes(), "platforms": m.platforms(), "plan": m.plan, "samples": m.samples(pages), "pages": usage,
            "ga4": TM.ga4_steps(m, usage["events"]), "ads": TM.ads_steps(m)}


# ── co je publikované u Googlu ──
def fetch(url):
    """Veřejný soubor Googlu. None = takový kontejner není, nebo nemá publikovanou verzi."""
    req = urllib.request.Request(url, headers={"Accept-Encoding": "gzip"})
    try:
        with urllib.request.urlopen(req, timeout=8) as r:
            raw = r.read()
            return (gzip.decompress(raw) if r.headers.get("Content-Encoding") == "gzip" else raw).decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        with e:
            if e.code == 404:
                return None
        raise


def _public(url, fresh):
    """(kdy, text) souboru z paměti nebo ze sítě, None = Google neodpověděl."""
    with _lock:
        got = _live.get(url)
    if got and not fresh and time.time() - got[0] <= LIVE_S:
        return got
    try:
        got = time.time(), fetch(url)
    except (OSError, EOFError, ValueError):
        return None
    with _lock:
        _live[url] = got
    return got


def container(m, fresh=False):
    """{state, version, others, checked, checks, unknown}. state: ok, old (starší než nastavení webu), foreign (bez našich
    značek), missing (není publikovaný), unreachable (Google neodpověděl). checks a unknown viz tagmanager.google_checks.
    fresh = ptát se znovu hned."""
    if not m.on:
        return {"state": "off"}
    urls = {k: LIBRARY + v for k, v in m.platforms().items()}
    urls["container"] = GTM + m.settings["container"] + m.settings.get("environment", "")
    with ThreadPoolExecutor(len(urls)) as pool:
        got = dict(zip(urls, pool.map(lambda url: _public(url, fresh), urls.values())))
    main = got.pop("container")
    if main is None:
        return {"state": "unreachable"}
    out = {"state": "missing"} if main[1] is None else TM.published(m, main[1])
    return dict(out, checked=time.strftime("%Y-%m-%dT%H:%M:%S%z", time.localtime(main[0])),
                **TM.google_checks(m, {k: x[1] for k, x in got.items() if x}))


# ── uložení ──
def _merged(old, d, again):
    """Nastavení s hodnotami z panelu, ostatní klíče beze změny. Přibude-li účel, souhlasy se starým zněním přestanou platit.
    Zapnutí po přestávce se bere stejně: vypnuté nastavení si nepamatuje, na co se web ptal."""
    clean = lambda v: v.strip() if isinstance(v, str) else v                                    # noqa: E731
    ads = d.get("google_ads") or {}
    form = {"container": clean(d.get("container")), "ga4": clean(d.get("ga4")), "google_ads": None, "lead_value": d.get("lead_value")}
    if clean(ads.get("id")):
        form["google_ads"] = {"id": clean(ads["id"]), "labels": {k: clean(v) for k, v in (ads.get("labels") or {}).items() if clean(v)}}
    new = {k: v for k, v in form.items() if v not in (None, "")}
    new.update({k: copy.deepcopy(v) for k, v in old.items() if k not in form})
    consent = new["consent"] = dict(old.get("consent") or {})
    consent["mode"] = d.get("mode") or consent.get("mode") or ME.CONSENT["mode"]
    before, after = ({ME.PURPOSES[k] for k in ME.PURPOSES if x.get(k)} for x in (old, new))
    consent["revision"] = consent.get("revision", ME.CONSENT["revision"]) + bool(again or (old.get("consent") and after - before))
    return new


def _title(page):
    m = re.search(r"<title>(.*?)</title>", page, re.S)
    return re.split(r"\s+[|·–]\s+", unescape(m.group(1)).strip())[0] if m else ""


def _say(key, s):
    """Hodnota nastavení slovy, prázdná = není vyplněná."""
    ads, v = s.get("google_ads") or {}, s.get(key)
    if key in ME.LABELS:
        return ads.get("labels", {}).get(key, "")
    if key == "google_ads":
        return ads.get("id", "")
    if key == "mode":
        return MODES[s["consent"]["mode"]]
    if key == "revision":
        return str(s["consent"]["revision"])
    if key == "lead_value" and v:
        return "{:,.2f}".format(v).removesuffix(".00").replace(",", NB).replace(".", ",") + NB + "Kč"
    return v or ""


def save(editor, d):
    """Uloží nastavení z panelu a přestaví stránky, které blok měření nesou. d: v = otisk dat, která panel ukázal, settings,
    again = zeptat se všech znovu. První volání vrací souhrn s tokenem, zápis až s confirm; zamčené stránky s owners."""
    if A.actor()["role"] != "admin":
        raise Fail("Nastavení měření smí měnit jen role admin.", code="role", status=403)
    m, raw = _read(editor)
    if d.get("v") != _version(raw):
        raise Fail("Nastavení se mezitím změnilo. Panel načtu znovu.", code="stale", status=409)
    old = json.loads(raw)
    new = _merged(old, d["settings"], d.get("again") is True)
    text = json.dumps(new, ensure_ascii=False, indent=2) + "\n"
    try:
        after = ME.load(editor.root, editor.site.config, {m.file: text})
    except ME.MeasurementError as e:
        raise Fail(str(e).replace(m.file + ": ", "", 1), code="invalid", status=422) from None
    changes = [{"key": k, "label": label, "old": _say(k, m.settings), "new": _say(k, after.settings)} for k, label in LABELS]
    changes = [c for c in changes if c["old"] != c["new"]]
    if not changes:
        return {"ok": True, "unchanged": True}
    token = _version(raw + text)
    key = (str(editor.root), token)
    plan = editor._cached_plan(key, {m.file: text}, reach=sorted(editor.registry()))
    # zastaví jen to, co by změna pokazila; co na stránce nesedělo už dřív, ukazuje panel a zúžit měření musí jít i tak
    bad = []
    for p in plan["pages"]:
        page, before = plan["writes"][editor.page_rel(p)], m.check(editor.read_page(p))
        bad += ["%s: %s" % (_title(page) or p, t) for t in after.check(page) if t not in before]
    if bad:
        raise Fail("S tímhle nastavením by měření na webu nesedělo, nic jsem neuložil.", code="verify", status=422, details=bad[:6])
    reg = editor.registry()
    own = [p for p in plan["pages"] if reg[p]["kind"] == "owner"]
    if d.get("confirm") != token:
        return {"confirm": token, "changes": changes, "pages": len(plan["pages"]), "owners": own,
                "container": TM.fingerprint(after) != TM.fingerprint(m) if m.on and after.on else after.on}
    if own and d.get("owners") is not True:
        raise Fail("Změna mění i zamčené stránky (%s), potvrďte je v dialogu." % ", ".join("/" + p for p in own), code="owners", status=403)
    with A.write_lock(editor.root):
        if not editor._fresh(plan["state"]):
            raise Fail("Stránky nebo nastavení se mezitím změnily. Panel načtu znovu.", code="stale", status=409)
        entry = editor.journal.write({k: v.encode("utf-8") for k, v in plan["writes"].items()}, slug=None, kind="replace", pages=plan["pages"],
                                     block=None, part=m.file, label="Měření · nastavení",
                                     before=" · ".join("%s: %s" % (c["label"], c["old"] or "nic") for c in changes)[:300],
                                     after=" · ".join("%s: %s" % (c["label"], c["new"] or "nic") for c in changes)[:300])
    return dict(panel(editor), ok=True, entry=entry["id"], pages_changed=plan["pages"])
