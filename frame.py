# -*- coding: utf-8 -*-
"""Rám editoru: části webu s vlastní barvou a ikonou, mezi kterými se dá přejít z každé obrazovky,
a barvy celého editoru odvozené z jedné barvy webu.

cms.toml:
  [editor] color = "#5B2C86"            barva webu: rám, hlavní tlačítka a jemný tón ploch. Bez ní grafit.
  [collections.<klíč>] icon, color      ikona a barva části kolekce (collection.py), bez nich je vybere motor

Části webu jsou Stránky, kolekce (kromě tool = false), Objednávky, Poptávky a Měření, každá jen když ji web má.
Levý sloupec (na telefonu spodní lišta) kreslí rail() pro přehledové stránky samostatného editoru i pro úpravu
stránky. Hostitel, který má vlastní rám (host.frame není pravda), dostane místo něj řádek odkazů links() nad obsah.

Vzhled je ve static/frame.css: --ke-c je plná barva části (text na ní --ke-on), --ke-s její sytý tón na bílé.
Odstíny z barvy webu počítá colors() a podává je brand_css(), CSS žádnou barvu webu nezná.
"""
import html
import math
import re
from collections import namedtuple

import collection as CO

ORDERS, INQUIRIES, MEASURING = "/_objednavky", "/_poptavky", "/_mereni"          # cesty přehledů pod base
COLORS = ("blue", "amber", "mint", "coral", "pink", "lime", "violet", "cyan")      # třídy .ke-c--* ve static/frame.css
NEUTRAL = "#302E26"                   # web bez [editor] color
# široké okno s myší: rám po stranách a stránka na plátně. Jinak hlavička a spodní lišta. Totéž má static/frame.css a editor.js.
WIDE = "(min-width: 1100px) and (pointer: fine)"
MODULE_COLORS = (("pink", "shop"), ("coral", "inquiries"), ("lime", "measurement"))
COLL_COLORS = ("amber", "mint", "violet", "cyan", "lime", "pink", "coral", "blue")
# ikona kolekce bez icon: se stránkou položky, jen s fotkami, bez obojího
COLL_ICONS = {"page": ("package", "shopping-bag", "layers", "book-open"), "photos": ("images", "camera", "layout-grid"),
              "": ("list-checks", "layers", "blocks")}

# count = API s počtem, co čeká na člověka (/api/<count>/count), color = jméno z COLORS
Part = namedtuple("Part", "key label icon color href count")


# ── části webu ──
def looks(site):
    """{klíč kolekce: (ikona, barva)}. Co kolekce neříká, dostane podle pořadí tak, aby se nic neopakovalo; kolekce
    bez vlastní části webu (tool = false) až nakonec."""
    colls = CO.collections(site)
    icons, colors = {c.icon for c in colls.values()}, {c.color for c in colls.values()}
    taken = {"blue"} | {c for c, module in MODULE_COLORS if site.config.get(module)}
    out = {}
    for key, c in sorted(colls.items(), key=lambda x: not x[1].tool):
        if c.color and c.color not in COLORS:
            raise CO.CollectionError("cms.toml [collections.%s]: color je jedna z barev %s, ne %r."
                                     % (key, ", ".join(COLORS), c.color))
        icon, color = c.icon, c.color
        if not icon:
            choice = COLL_ICONS["page" if c.page else "photos" if c.media else ""]
            icon = next((x for x in choice if x not in icons), choice[0])
        if not color:
            color = next((x for x in COLL_COLORS if x not in colors | taken), COLL_COLORS[0])
        icons.add(icon)
        colors.add(color)
        out[key] = (icon, color)
    return out


def parts(web):
    """Části webu v pořadí, v jakém stojí v rámu. Klíč kolekce je kolekce-<klíč>, stejně jako v odkazu na ni."""
    look = looks(web.editor.site)
    out = [Part("stranky", "Stránky", "file-text", "blue", web.base + "/", "")]
    for key, c in CO.collections(web.editor.site).items():
        if c.tool:
            out.append(Part("kolekce-" + key, c.label, look[key][0], look[key][1], collection_href(web, c), ""))
    if web.selling:
        out.append(Part("objednavky", "Objednávky", "receipt-text", "pink", web.base + ORDERS, "orders" if web.shop else ""))
    if web.has_inquiries and web._sees_inquiries():
        out.append(Part("poptavky", "Poptávky", "inbox", "coral", web.base + INQUIRIES, "inquiries" if web.inquiries else ""))
    if web.measured():
        out.append(Part("mereni", "Měření", "chart-column", "lime", web.base + MEASURING, ""))
    return out


def color_of(web, key):
    """Barva části podle klíče; stránka, která k žádné nepatří, je u Stránek."""
    return next((p.color for p in parts(web) if p.key == key), "blue")


def collection_href(web, coll):
    return "%s/%s?e=1#kolekce-%s" % (web.base, CO.home(web.editor, coll), coll.key)


def page_marks(web):
    """{slug: (fotka nebo None, ikona, barva)} stránek kolekcí: položka má v seznamu stránek svou fotku,
    výpis kolekce a položka bez fotky ikonu a barvu své části."""
    look, out = looks(web.editor.site), {}
    for key, c in CO.collections(web.editor.site).items():
        if c.tool and c.page:
            out[CO.home(web.editor, c)] = (None,) + look[key]
            out.update((slug, (photo,) + look[key]) for slug, photo in CO.page_photos(web.editor, c).items())
    return out


def collection_metas(web):
    """Kolekce webu pro editační pohled (meta ke-collections). part = část, pod kterou patří kolekce bez vlastní."""
    look, delivery = looks(web.editor.site), web.selling.delivery.key if web.selling else None
    return {k: dict(m, icon=look[k][0], color="pink" if k == delivery else look[k][1],
                    part="objednavky" if k == delivery else "kolekce-" + k if m["tool"] else "stranky",
                    href=collection_href(web, CO.collections(web.editor.site)[k]))
            for k, m in CO.config_metas(web.editor.site).items()}


def _badge(count, kind="data-count"):
    return '<b class="ke-part__n" %s hidden></b>' % ('%s="%s"' % (kind, count) if count else kind)


def _part(ic, p, active):
    return ('<a class="ke-part ke-c--%s" href="%s" data-part="%s"%s><span class="ke-part__i">%s%s</span><span class="ke-part__t">%s</span></a>'
            % (p.color, html.escape(p.href), html.escape(p.key), ' aria-current="page"' if p.key == active else "", ic(p.icon),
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
               tool % ("keChanges", ic("history"), "Změny", '<b class="ke-num" id="keCount" data-ke-count>0</b>'),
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


# ── barvy z barvy webu ──
def _lin(c):
    return c / 12.92 if c <= .04045 else ((c + .055) / 1.055) ** 2.4


def _gam(c):
    c = min(1, max(0, c))
    return 12.92 * c if c <= .0031308 else 1.055 * c ** (1 / 2.4) - .055


def _channels(color):
    return [_lin(int(color[i:i + 2], 16) / 255) for i in (1, 3, 5)]


def oklch(color):
    """(světlost 0 až 1, sytost, odstín v radiánech) barvy #rrggbb."""
    r, g, b = _channels(color)
    x = (.4122214708 * r + .5363325363 * g + .0514459929 * b) ** (1 / 3)
    y = (.2119034982 * r + .6806995451 * g + .1073969566 * b) ** (1 / 3)
    z = (.0883024619 * r + .2817188376 * g + .6299787005 * b) ** (1 / 3)
    a = 1.9779984951 * x - 2.4285922050 * y + .4505937099 * z
    b = .0259040371 * x + .7827717662 * y - .8086757660 * z
    return .2104542553 * x + .7936177850 * y - .0040720468 * z, math.hypot(a, b), math.atan2(b, a)


def to_hex(light, chroma, hue):
    a, b = chroma * math.cos(hue), chroma * math.sin(hue)
    x = (light + .3963377774 * a + .2158037573 * b) ** 3
    y = (light - .1055613458 * a - .0638541728 * b) ** 3
    z = (light - .0894841775 * a - 1.2914855480 * b) ** 3
    rgb = (4.0767416621 * x - 3.3077115913 * y + .2309699292 * z, -1.2684380046 * x + 2.6097574011 * y - .3413193965 * z,
           -.0041960863 * x - .7034186147 * y + 1.7076147010 * z)
    return "#" + "".join("%02x" % round(255 * _gam(c)) for c in rgb)


def contrast(one, two):
    a, b = sorted((sum(k * c for k, c in zip((.2126, .7152, .0722), _channels(x))) for x in (one, two)), reverse=True)
    return (a + .05) / (b + .05)


def web_color(config):
    """[editor] color webu; bez něj grafit. Neplatná hodnota = ValueError."""
    color = (config.get("editor") or {}).get("color") or NEUTRAL
    if not isinstance(color, str) or not re.fullmatch(r"#[0-9a-fA-F]{6}", color):
        raise ValueError("cms.toml [editor] color: čekám barvu ve tvaru #rrggbb, ne %r." % (color,))
    return color


def colors(color):
    """Barvy editoru z barvy webu. Text na rámu a na hlavním tlačítku má kontrast aspoň 4,5 : 1 i u světlé
    barvy webu, plochy a šedé mají její odstín v pevné světlosti (web se žlutou proto nemá krémové pozadí)."""
    light, chroma, hue = oklch(color)

    def dark(start, ratio, c=chroma):                   # ztmaví barvu, až je na ní bílá čitelná
        x = start
        while x > .05 and contrast(to_hex(x, c, hue), "#ffffff") < ratio:
            x -= .01
        return x, to_hex(x, c, hue)

    yellow = .35 if 50 < math.degrees(hue) % 360 < 115 else 1         # žlutý odstín v ploše vypadá krémově

    def tone(x, share, cap):
        return to_hex(x, min(cap, chroma * share) * (yellow if x > .8 else 1), hue)
    main_l, main = dark(light, 4.5)
    if main_l == light:
        main = color
    frame = dark(light * .66 + .053, 7, chroma * .77)[1]
    return {
        "--ke-brand": main, "--ke-brand-deep": to_hex(max(.12, main_l - .07), chroma * .92, hue),
        "--ke-frame": frame, "--ke-canvas": tone(.922, .14, .02), "--ke-canvas-2": tone(.88, .2, .03), "--ke-on": tone(.232, .52, .076),
        # tokeny sady (static/tokens.css): značka, šedé a plochy v odstínu webu
        "--accent": main, "--chrome": main, "--chrome-deep": to_hex(max(.12, main_l - .07), chroma * .92, hue),
        "--chrome-end": main, "--chrome-surface": tone(.93, .14, .02), "--link-ink": main,
        "--ink": tone(.227, .28, .042), "--ink-2": tone(.458, .27, .042), "--muted": tone(.5, .24, .036), "--faint": tone(.735, .18, .028),
        "--line": tone(.884, .16, .024), "--line-2": tone(.934, .09, .014), "--line-3": tone(.795, .26, .038),
        "--bg": tone(.922, .14, .02), "--surface-2": tone(.98, .035, .006), "--surface-3": tone(.945, .08, .013),
    }


# písmo a rozměry sady (static/tokens.css) o stupeň větší; na dotyku má výšky ovládání editor.css
SIZES = {"--f-sans": '"KE Geist", "Geist", -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, system-ui, sans-serif',
         "--text-11": "11.5px", "--text-11-5": "12px", "--text-12": "12.5px", "--text-12-5": "13px", "--text-13": "14px",
         "--text-13-5": "14px", "--text-14": "15px", "--text-15": "16px", "--radius-control": "10px", "--radius-control-inner": "8px",
         "--radius-card": "14px"}
HEIGHTS = {"--h-control": "38px", "--h-control-sm": "34px", "--h-control-xs": "28px"}


def brand_css(config, scope=":root"):
    """Barvy webu jako CSS (<base>/_admin/brand.css na stránkách editoru, brand-ui.css nad stránkou webu, kde
    tokeny platí jen v prvcích editoru .ke-ui)."""
    def block(values, pad):
        return "%s%s {\n%s\n%s}" % (pad, scope, "\n".join("%s  %s: %s;" % (pad, k, v) for k, v in values.items()), pad)
    try:
        values = colors(web_color(config))
    except ValueError:
        values = colors(NEUTRAL)                        # chybu hlásí seznam stránek (app.Web), editor běží dál
    return ("/* Barvy editoru z barvy webu ([editor] color v cms.toml) a rozměry sady, skládá je frame.py motoru. */\n%s\n"
            "@media (pointer: fine) {\n%s\n}\n" % (block(dict(values, **SIZES), ""), block(HEIGHTS, "  ")))
