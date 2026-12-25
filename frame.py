# -*- coding: utf-8 -*-
"""Rám editoru: části webu s vlastní ikonou, mezi kterými se dá přejít z každé obrazovky.

cms.toml:
  [collections.<klíč>] icon             ikona části kolekce (collection.py), bez ní ji vybere motor

Části webu jsou Stránky, kolekce (kromě tool = false), Objednávky, Poptávky a Měření, každá jen když ji web má.
Levý sloupec (na telefonu spodní lišta) kreslí rail() pro přehledové stránky samostatného editoru i pro úpravu
stránky. Hostitel, který má vlastní rám (host.frame není pravda), dostane místo něj řádek odkazů links() nad obsah.

Vzhled je ve static/frame.css. Barvy jsou pro všechny weby stejné, žlutá a inkoust: sadě je předává
brand_css() a s nimi rozměry, o které je editor větší.
"""
import html
import re
from collections import namedtuple

import collection as CO

ORDERS, INQUIRIES, MEASURING = "/_objednavky", "/_poptavky", "/_mereni"          # cesty přehledů pod base
# široké okno s myší: rám po stranách a stránka na plátně. Jinak hlavička a spodní lišta. Totéž má static/frame.css a editor.js.
WIDE = "(min-width: 1100px) and (pointer: fine)"
# ikona kolekce bez icon: se stránkou položky, jen s fotkami, bez obojího
COLL_ICONS = {"page": ("package", "shopping-bag", "layers", "book-open"), "photos": ("images", "camera", "layout-grid"),
              "": ("list-checks", "layers", "blocks")}

# count = API s počtem, co čeká na člověka (/api/<count>/count)
Part = namedtuple("Part", "key label icon href count")


# ── části webu ──
def icons(site):
    """{klíč kolekce: ikona}. Kolekce bez icon dostane podle pořadí takovou, která se neopakuje; kolekce bez vlastní
    části webu (tool = false) až nakonec."""
    colls = CO.collections(site)
    used, out = {c.icon for c in colls.values()}, {}
    for key, c in sorted(colls.items(), key=lambda x: not x[1].tool):
        choice = COLL_ICONS["page" if c.page else "photos" if c.media else ""]
        out[key] = c.icon or next((x for x in choice if x not in used), choice[0])
        used.add(out[key])
    return out


def parts(web):
    """Části webu v pořadí, v jakém stojí v rámu. Klíč kolekce je kolekce-<klíč>, stejně jako v odkazu na ni."""
    icon = icons(web.editor.site)
    out = [Part("stranky", "Stránky", "file-text", web.base + "/", "")]
    for key, c in CO.collections(web.editor.site).items():
        if c.tool:
            out.append(Part("kolekce-" + key, c.label, icon[key], collection_href(web, c), ""))
    if web.selling:
        out.append(Part("objednavky", "Objednávky", "receipt-text", web.base + ORDERS, "orders" if web.shop else ""))
    if web.has_inquiries and web._sees_inquiries():
        out.append(Part("poptavky", "Poptávky", "inbox", web.base + INQUIRIES, "inquiries" if web.inquiries else ""))
    if web.measured():
        out.append(Part("mereni", "Měření", "chart-column", web.base + MEASURING, ""))
    return out


def collection_href(web, coll):
    return "%s/%s?e=1#kolekce-%s" % (web.base, CO.home(web.editor, coll), coll.key)


def page_marks(web):
    """{slug: (fotka nebo None, ikona)} stránek kolekcí: položka má v seznamu stránek svou fotku, výpis kolekce
    a položka bez fotky ikonu své části."""
    icon, out = icons(web.editor.site), {}
    for key, c in CO.collections(web.editor.site).items():
        if c.tool and c.page:
            out[CO.home(web.editor, c)] = (None, icon[key])
            out.update((slug, (photo, icon[key])) for slug, photo in CO.page_photos(web.editor, c).items())
    return out


def collection_metas(web):
    """Kolekce webu pro editační pohled (meta ke-collections). part = část, pod kterou patří kolekce bez vlastní."""
    icon, delivery = icons(web.editor.site), web.selling.delivery.key if web.selling else None
    return {k: dict(m, icon=icon[k],
                    part="objednavky" if k == delivery else "kolekce-" + k if m["tool"] else "stranky",
                    href=collection_href(web, CO.collections(web.editor.site)[k]))
            for k, m in CO.config_metas(web.editor.site).items()}


def _badge(count, kind="data-count"):
    return '<b class="ke-part__n" %s hidden></b>' % ('%s="%s"' % (kind, count) if count else kind)


def _part(ic, p, active):
    return ('<a class="ke-part" href="%s" data-part="%s"%s><span class="ke-part__i">%s%s</span><span class="ke-part__t">%s</span></a>'
            % (html.escape(p.href), html.escape(p.key), ' aria-current="page"' if p.key == active else "", ic(p.icon),
               _badge(p.count) if p.count else "", html.escape(p.label)))


def rail(web, active=None, logout=None):
    """Levý sloupec rámu, na telefonu a na dotyku spodní lišta. active = klíč části, logout = adresa odhlášení.
    Změny a Publikovat jsou v něm jen pro spodní lištu, na počítači stojí nahoře vpravo."""
    ic = web.host.ic
    logo = icon_href(web)
    name = web.site.split("//", 1)[-1] or "Editor webu"
    tool = ('<button class="ke-part ke-part--tool%s" type="button" data-tool="%s"><span class="ke-part__i">%s%s</span>'
            '<span class="ke-part__t">%s</span></button>')
    out = ('<a class="ke-rail__web" href="%s/" title="%s" aria-label="Seznam stránek, %s">%s</a>'
           % (web.base, html.escape(name), html.escape(name),
              '<img src="%s" alt="">' % html.escape(logo) if logo else "<b>%s</b>" % html.escape(initial(name))))
    out += "".join(_part(ic, p, active) for p in parts(web))
    out += '<span class="ke-rail__gap"></span>'
    out += tool % (" ke-part--dock", "keChanges", ic("history"), _badge("", "data-ke-count"), "Změny")
    if web.publish:
        out += tool % (" ke-part--dock ke-part--publish", "kePublish", ic("cloud-upload"), "", "Publikovat")
    if logout:
        out += ('<form class="ke-rail__end" method="post" action="%s"><button class="ke-part ke-part--tool" type="submit">'
                '<span class="ke-part__i">%s</span><span class="ke-part__t">Odhlásit se</span></button></form>'
                % (html.escape(logout), ic("log-out")))
    return '<div class="ke-rail" role="navigation" aria-label="Části editoru">%s</div>' % out


def top(web, who=""):
    """Horní lišta přehledových stránek na širokém okně: adresa webu, přihlášený a nástroje, které platí pro celý web."""
    ic, esc = web.host.ic, html.escape
    site = web.site.split("//", 1)[-1]
    tool = '<button class="ke-tool" type="button" id="%s">%s%s%s</button>'
    return ('<div class="ke-top" role="toolbar" aria-label="Nástroje editoru">%s<span class="ke-top__gap"></span>%s%s<span class="ke-top__line"></span>'
            '%s%s</div>'
            % ('<a class="ke-tool ke-top__site" href="%s/" target="_blank" rel="noopener" title="Otevřít web">%s%s</a>'
               % (esc(web.site), esc(site), ic("external-link")) if site else "",
               who, tool % ("keFind", ic("replace"), "Najít a nahradit", ""),
               tool % ("keChanges", ic("history"), "Změny", '<b class="ke-num" id="keCount" data-ke-count data-zero>0</b>'),
               '<button class="ke-tool ke-tool--main" type="button" id="kePublish">%sPublikovat</button>' % ic("cloud-upload")
               if web.publish else ""))


def logout(web):
    """Adresa odhlášení, když ho rám úpravy stránky nese (Host.logout), jinak None."""
    get = getattr(web.host, "logout", None)
    return get() if get else None


def root(web, active):
    """Rám úpravy stránky: kořen všech prvků editoru nad stránkou webu. Na širokém okně ho editor.js ukáže ve vrchní
    vrstvě prohlížeče (popover), protože stránka webu je pod ním zmenšená; jinak je to obal bez vlastního boxu."""
    return ('<div class="ke-ui ke-root" id="keRoot" popover="manual">%s</div>' % rail(web, active, logout(web))
            ).replace('href="#i-', 'href="#ke-i-')      # sprite nad stránkou webu má předponu ke-i- (Host.sprite)


def links(web, active=None):
    """Řádek částí webu nad obsahem stránky, kterou má v rámu hostitel. Jediná část se neukazuje."""
    ps = parts(web)
    if len(ps) < 2:
        return ""
    return ('<div class="ke-links" role="navigation" aria-label="Části webu">%s</div>\n'
            % "".join(_part(web.host.ic, p, active) for p in ps))


# ── znak webu do rohu rámu ──
_ICON = re.compile(r"<link\b[^>]*>", re.I)
_ICONS = {}


def initial(name):
    """Písmeno místo znaku webu: www.example.com → E."""
    m = re.search(r"\w", re.sub(r"^www\.", "", name))
    return m.group(0).upper() if m else "E"


def icon_href(web):
    """Ikona webu z hlavičky úvodní stránky (SVG, ikona pro telefon, jinak největší), nebo None. Jen soubor webu."""
    reg = web.editor.registry()
    if "index" not in reg:
        return None
    f = web.root / web.editor.page_rel("index")
    try:
        stamp = f.stat().st_mtime_ns
    except OSError:
        return None
    if _ICONS.get(f, (None,))[0] != stamp:
        best = (0, None)
        for tag in _ICON.findall(f.read_text(encoding="utf-8").split("</head>", 1)[0]):
            a = {k.lower(): html.unescape(v) for k, v in re.findall(r'([\w-]+)="([^"]*)"', tag)}
            rel, href = a.get("rel", "").lower().split(), a.get("href", "").split("?")[0]
            if not href or "//" in href or not {"icon", "apple-touch-icon"} & set(rel):
                continue
            size = re.match(r"\d+", a.get("sizes", ""))
            rank = 1000 if href.endswith(".svg") else 180 if "apple-touch-icon" in rel else int(size.group(0)) if size else 1
            if rank > best[0] and web.file(href.lstrip("/")) is not None:
                best = (rank, "/" + href.lstrip("/"))
        _ICONS[f] = (stamp, best[1])
    href = _ICONS[f][1]
    return web.base + href if href else None


# ── značka a rozměry sady ──
# značka sady (static/tokens.css) v barvách editoru, hodnoty jsou ve static/frame.css
BRAND = {"--accent": "var(--ke-yellow)", "--chrome": "var(--ke-ink)", "--chrome-deep": "var(--ke-graphite)", "--chrome-end": "var(--ke-ink)"}
# písmo a rozměry sady (static/tokens.css) o stupeň větší; na dotyku má výšky ovládání editor.css
SIZES = {"--f-sans": '"KE Geist", "Geist", -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, system-ui, sans-serif',
         "--text-11": "11.5px", "--text-11-5": "12px", "--text-12": "12.5px", "--text-12-5": "13px", "--text-13": "14px",
         "--text-13-5": "14px", "--text-14": "15px", "--text-15": "16px", "--radius-control": "10px", "--radius-control-inner": "8px",
         "--radius-card": "14px"}
HEIGHTS = {"--h-control": "38px", "--h-control-sm": "34px", "--h-control-xs": "28px"}


def brand_css(scope=":root"):
    """Značka a rozměry sady jako CSS (<base>/_admin/brand.css na stránkách editoru, brand-ui.css nad stránkou webu,
    kde platí jen v prvcích editoru .ke-ui)."""
    def block(values, pad):
        return "%s%s {\n%s\n%s}" % (pad, scope, "\n".join("%s  %s: %s;" % (pad, k, v) for k, v in values.items()), pad)
    return ("/* Značka a rozměry sady v editoru, skládá je frame.py motoru. */\n%s\n@media (pointer: fine) {\n%s\n}\n"
            % (block(dict(BRAND, **SIZES), ""), block(HEIGHTS, "  ")))
