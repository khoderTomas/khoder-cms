# -*- coding: utf-8 -*-
"""Základ modulů, které mají na webu PHP část: prodej (shop.py), poptávky (inquiries.py) a měření (measurement.py).

Part    PHP část ve složce webu: soubory modulu, společné třídy z php/ a web.php s nastavením z cms.toml. Kopíruje
        je build webu, na web je pouští [deploy] php
Client  volá sprava.php modulu na webu s tokenem, který zná jen server editoru a PHP část, prohlížeč ne
"""
import json
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

import adapter as AD
from fail import Fail, for_admin

ENGINE = Path(__file__).resolve().parent
SHARED = ENGINE / "php"                              # třídy, které mají moduly společné, na webu leží v lib/ modulu
WEB_FILE = "web.php"
PATH = r"[a-z0-9_-]+(?:/[a-z0-9_-]+)*"                # jak smí vypadat složka PHP části


def php(v, indent=""):
    """Hodnota z cms.toml jako literál PHP."""
    if v is None or isinstance(v, bool):
        return {None: "null", True: "true", False: "false"}[v]
    if isinstance(v, int):
        return str(v)
    if isinstance(v, (list, tuple, dict)):
        if not v:
            return "[]"
        inner = indent + "    "
        rows = ["%s => %s" % (php(k), php(x, inner)) for k, x in v.items()] if isinstance(v, dict) else [php(x, inner) for x in v]
        return "[\n%s%s]" % ("".join("%s%s,\n" % (inner, x) for x in rows), indent)
    return "'%s'" % str(v).replace("\\", "\\\\").replace("'", "\\'")


def measured(config):
    """Kde má web měření ([measurement]), do web.php modulu, který mu předává objednávky nebo poptávky (php/Measured.php)."""
    m = config.get("measurement")
    return {"measurement": str(m.get("path") or "mereni").strip("/")} if m else {}


class Part:
    """Modul s PHP částí. Má root (kořen repa webu), source (složka stránek) a path (složka PHP části pod ní)."""

    SRC = ""                                         # složka modulu v motoru
    WHAT = ""                                        # „prodej“, do hlavičky web.php
    SUFFIXES = (".php", ".js")                       # co z ní patří na web

    def web_config(self):
        """Nastavení webu z cms.toml, které PHP část potřebuje. Tajné údaje sem nepatří."""
        raise NotImplementedError

    def web_file(self):
        """<path>/web.php."""
        config = dict({"root": "/".join([".."] * (self.path.count("/") + 1))}, **self.web_config())
        return ("<?php\n// Khoder CMS %s: nastavení webu pro %s. Píše ho build z cms.toml, ručně se neupravuje.\nreturn %s;\n"
                % (AD.VERSION, self.WHAT, php(config)))

    def files(self):
        """{cesta v repu: text} PHP části a skriptů do stránek, jak mají ležet ve složce webu."""
        base, src = "%s/%s/" % (self.source, self.path), ENGINE / self.SRC
        out = {base + f.relative_to(src).as_posix(): f.read_text(encoding="utf-8")
               for f in sorted(src.rglob("*")) if f.is_file() and f.suffix in self.SUFFIXES}
        out.update({base + "lib/" + f.name: f.read_text(encoding="utf-8") for f in sorted(SHARED.glob("*.php"))})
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
                if p.is_file() and p.suffix in self.SUFFIXES} if base.is_dir() else set()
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


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Přesměrování je chyba: token by odešel na cizí nebo nešifrovanou adresu a z POST by se stal GET."""

    def redirect_request(self, *args):
        return None


class Client:
    """Volá <web>/<path>/sprava.php s tokenem."""

    CODE = ""                                        # kód chyby pro editor
    HEADER = ""                                      # hlavičky X-<HEADER>-Token a X-<HEADER>-Kdo
    LIST = ""                                        # „objednávek“, do hlášek

    def __init__(self, url, token, timeout=35):
        u = urllib.parse.urlsplit(url)
        if u.scheme != "https" and u.hostname not in ("127.0.0.1", "localhost"):
            raise ValueError("Správa %s jde jen přes https://, ne %r." % (self.LIST, url))
        self.url, self.token, self.timeout = url.rstrip("/") + "/sprava.php", token, timeout
        self.open = urllib.request.build_opener(_NoRedirect).open

    def fail(self, detail, hint=""):
        return Fail(for_admin("Přehled %s teď nejde načíst%s." % (self.LIST, hint), detail), code=self.CODE, status=502)

    def send(self, action, params, data, user):
        """(typ, tělo) odpovědi."""
        url = "%s?%s" % (self.url, urllib.parse.urlencode(dict(params or {}, a=action)))
        req = urllib.request.Request(url, headers={"X-%s-Token" % self.HEADER: self.token, "Accept": "application/json",
                                                   "X-%s-Kdo" % self.HEADER: urllib.parse.quote(user or "")})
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
                raise self.fail("%s vrátil %d." % (self.url, e.code)) from None
            raise Fail(msg, code=self.CODE, status=e.code if e.code in (404, 409, 422) else 502) from None
        except (urllib.error.URLError, OSError) as e:
            raise self.fail("%s neodpovídá (%s)." % (self.url, getattr(e, "reason", e)), ", zkuste to za chvíli znovu") from None

    def call(self, action, params=None, data=None, user=""):
        """Zavolá akci správy a vrátí data odpovědi. data = tělo požadavku, None = čtení."""
        ct, raw = self.send(action, params, data, user)
        try:
            return json.loads(raw)["data"]
        except (ValueError, KeyError, TypeError):
            raise self.fail("%s nevrátil JSON (%s)." % (self.url, ct)) from None
