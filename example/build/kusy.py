# -*- coding: utf-8 -*-
"""Generátor stránek kolekce Hotové kusy (Khoder CMS, cms.toml [collections.kusy]): výpis
www/hotove-kusy.html a stránka každého kusu www/kusy/<id>.html z content/kusy.json.

Kusy spravuje správce webu v editoru (panel Hotové kusy): přidá kus s fotkami, upraví ho, přesune mezi
K mání a Prodané nebo smaže. Editor zapíše data, řádek manifestu a fotky do www/foto/kusy/ a stránky
přestaví tímhle generátorem. Smazaný kus, který už byl na webu, zůstane v datech se "smazano": jeho
stránka řekne, že už není v nabídce (noindex), z výpisu i sitemapy zmizí.

Kus K mání s cenou jde koupit (cms.toml [shop], motor shop.py): stránka ukáže cenu, dopravu a Koupit a nese
blok data-prodej="product", ze kterého si cenu čte server. Kus bez ceny zůstane na poptávku.

Atribut data-kus ([collections.kusy] mark) říká editoru, co kde na stránce je: ve výpisu id kusu, na stránce kusu
klíč pole nebo „fotky“. Klik do stránky pak otevře kus v panelu a pole v panelu se ukáže na stránce.

Stránky mají sloty hlavičky a patičky prázdné, vyplní je build (build/web.py render) jako u ručních
stránek. Texty kusů se do HTML zapisují tak, jak jsou v datech (jen escapované), aby je editor našel
a klik do textu na stránce kusu zapsal zpět do content/kusy.json.

  python build/kusy.py        vypíše, které stránky by napsal (zapisuje build/build.py)
"""
import html
import sys
import urllib.parse
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import web as W  # noqa: E402

SCRIPT = "build/kusy.py"
DATA = "content/kusy.json"
LIST = "hotove-kusy"
STATES = (("k-mani", "K mání", "Hotové kusy, které si můžete odvézt hned. Každý existuje jen jednou."),
          ("prodano", "Prodané", "Tyhle kusy už slouží jinde. Podobný vám uděláme na míru."))
SITE_NAME = "Truhlářství Habr"


def esc(s):
    return html.escape(s or "", quote=False)


def attr(s):
    return html.escape(s or "", quote=True)


def items(data):
    try:
        raw = data.json(DATA)
    except FileNotFoundError:
        return []
    out = raw.get("polozky") if isinstance(raw, dict) else None
    if not isinstance(out, list):
        raise W.BuildError("%s: chybí pole polozky" % DATA)
    return out


def page(slug, data, title, description, body, noindex=False, event=""):
    url = W.page_url(slug, data)
    head = ['<!doctype html>', '<html lang="cs">', '<head>', '<meta charset="utf-8">',
            '<meta name="viewport" content="width=device-width, initial-scale=1">',
            '<title>%s | %s</title>' % (esc(title), SITE_NAME),
            '<meta name="description" content="%s">' % attr(description)]
    if noindex:
        head.append('<meta name="robots" content="noindex">')
    else:
        head += ['<link rel="canonical" href="%s">' % url, '<meta property="og:type" content="website">',
                 '<meta property="og:url" content="%s">' % url, '<meta property="og:title" content="%s">' % attr(title),
                 '<meta property="og:description" content="%s">' % attr(description),
                 '<meta property="og:locale" content="cs_CZ">']
    head += ['<link rel="icon" href="/assets/favicon.svg" type="image/svg+xml">',
             '<link rel="stylesheet" href="/assets/style.css">'] + ([event] if event else []) + ['</head>', '<body>',
             '<!-- PARTIAL:consent -->', '<!-- /PARTIAL:consent -->', '<!-- PARTIAL:header -->', '<!-- /PARTIAL:header -->', '<main>']
    tail = ['</main>', '<!-- PARTIAL:footer -->', '<!-- /PARTIAL:footer -->', '<script src="/assets/menu.js" defer></script>']
    tail += ['<script src="/prodej/prodej.js" defer></script>'] if any("data-prodej=" in x for x in body) else []
    return "\n".join(head + body + tail + ['</body>', '</html>', ''])


def photo(ph, sizes, lazy=True, mark=""):
    return ('<figure class="photo"%s><img src="/%s" srcset="/%s 800w, /%s 1600w" sizes="%s" alt="%s" width="%d" '
            'height="%d"%s></figure>' % (mark, attr(ph["src"]), attr(ph["src_male"]), attr(ph["src"]), sizes, attr(ph.get("alt")),
                                         ph.get("w") or 800, ph.get("h") or 600, ' loading="lazy"' if lazy else ""))


def measured(data, it):
    """Kus jako položka datové vrstvy: kód je id kusu, stejný v adrese, objednávce i reklamách."""
    shop, sale = data.shop(), data.for_sale(it)
    state = "in_stock" if sale else "sold" if it.get("stav") == "prodano" else "on_request"
    return data.measurement().item(it["id"], it.get("nazev") or it["id"], shop.amount(it) if sale else None,
                                   shop.vat_rate if shop else 0, ("Hotové kusy", it.get("material")), availability=state)


def card(data, it, st, label, i):
    ph = (it.get("fotky") or [None])[0]
    m = data.measurement()
    out = ['        <article class="item" data-kus="%s"%s>' % (it["id"], m.card(measured(data, it), st, "Hotové kusy, " + label, i) if m else "")]
    if ph:
        out.append('          <a href="/kusy/%s">%s</a>' % (it["id"], photo(ph, "(max-width: 760px) 100vw, 33vw")))
    out.append('          <h3><a href="/kusy/%s">%s</a></h3>' % (it["id"], esc(it.get("nazev"))))
    if it.get("material"):
        out.append('          <p>%s</p>' % esc(it["material"]))
    if data.for_sale(it):
        out.append('          <p class="price" data-shop="cena">%s</p>' % W.shop_text(data.shop().money(data.shop().amount(it))))
    out.append('        </article>')
    return out


def listing(data, live):
    body = ['  <section class="page-head">', '    <div class="wrap">', '      <h1>Hotové kusy</h1>',
            '      <p class="lead">Mezi zakázkami vyrábíme i&nbsp;kusy do zásoby. Co je k&nbsp;mání, můžete si '
            'prohlédnout v&nbsp;dílně.</p>', '    </div>', '  </section>']
    for st, label, lead in STATES:
        mine = [x for x in live if x.get("stav") == st]
        body += ['  <section class="section section--rule" id="%s">' % st, '    <div class="wrap">',
                 '      <div class="section-head">', '        <h2>%s</h2>' % label, '        <p>%s</p>' % lead,
                 '      </div>']
        if mine:
            body.append('      <div class="materials">')
            for i, it in enumerate(mine):
                body += card(data, it, st, label, i)
            body.append('      </div>')
        else:
            body.append('      <p>Teď tu nic není.</p>')
        body += ['    </div>', '  </section>']
    return page(LIST, data, "Hotové kusy z dílny", "Hotové kusy nábytku z truhlářství Habr: co je k mání a co už "
                "slouží jinde.", body)


def ask(it, similar=False):
    """Odkaz na formulář poptávky, kus v něm bude předvyplněný. similar = zákazník chce podobný na míru.
    plain() z názvu vyndá značky zkušebního buildu, v zakódované adrese by je editor nenašel."""
    q = {"zajem": "nabytek" if similar else "kus", "kus": W.SH.plain(it.get("nazev"))}
    return "/kontakt?%s#poptavka" % esc(urllib.parse.urlencode(q))


def buy(data, it):
    """Cena, Koupit a doprava na stránce kusu. Co platí právě teď (někdo ho kupuje, prodal se), přepíná prodej.js."""
    shop = data.shop()
    out = ['        <div class="buy" data-prodej="buy" data-code="%s">' % it["id"],
           '          <p class="buy__price" data-shop="cena" data-kus="cena">%s</p>' % W.shop_text(shop.money(shop.amount(it))),
           '          <p class="buy__action" data-prodej-state="free"><a class="button" href="%s">Koupit</a></p>' % shop.order_url(it),
           '          <p class="note" data-prodej-state="claimed" hidden>Právě ho někdo kupuje. Když nezaplatí do '
           '<span data-prodej-text="until"></span>, bude zase volný.</p>',
           '          <p class="note" data-prodej-state="sold" hidden>Tenhle kus se právě prodal. '
           '<a href="%s">Podobný vyrobíme na míru.</a></p>' % ask(it, True),
           '          <ul class="buy__delivery" data-prodej-state="free claimed">']
    for m in data.shipping_methods():
        if shop.fits(m, it):
            note = '<span class="buy__note" data-shop="doprava">%s</span>' % W.shop_text(m["description"]) if m["description"] else ""
            out.append('            <li><span data-shop="doprava">%s</span><strong data-shop="doprava">%s</strong>%s</li>'
                       % (W.shop_text(m["name"]), W.shipping_price(shop, m), note))
    return out + ['          </ul>', '        </div>', shop.product_block(it)]


def detail(data, it):
    slug = "kusy/" + it["id"]
    name = it.get("nazev") or it["id"]
    if it.get("smazano"):
        body = ['  <section class="page-head">', '    <div class="wrap">',
                '      <h1>%s</h1>' % esc(name), '      <p class="lead">Tenhle kus už v&nbsp;nabídce není.</p>',
                '      <p><a class="button" href="/%s">Hotové kusy</a></p>' % LIST, '    </div>', '  </section>']
        return slug, page(slug, data, "%s: už není v nabídce" % name, "%s už v nabídce dílny není." % name, body,
                          noindex=True)
    sold = it.get("stav") == "prodano"
    facts = [(k, it.get(k)) for k in ("material", "rozmer") if it.get(k)]
    photos = it.get("fotky") or []
    body = ['  <section class="piece">', '    <div class="wrap piece__grid">']
    if photos:
        body.append('      <div class="piece__photos">')
        body += ['        %s' % photo(ph, "(max-width: 960px) 100vw, 58vw", lazy=i > 0, mark=' data-kus="fotky"') for i, ph in enumerate(photos)]
        body.append('      </div>')
    body += ['      <div class="piece__head">',
             '        <p><a href="/%s#%s">%s</a></p>' % (LIST, it.get("stav"), "Prodané kusy" if sold else "Kusy k mání"),
             '        <h1 data-kus="nazev">%s</h1>' % esc(name)]
    if sold:
        body.append('        <p class="lead">Prodáno. Podobný kus vám vyrobíme na míru.</p>')
    if facts:
        body.append('        <ul class="facts">')
        body += ['          <li data-kus="%s">%s</li>' % (k, esc(v)) for k, v in facts]
        body.append('        </ul>')
    if data.for_sale(it):
        body += buy(data, it)
    else:
        body.append('        <p><a class="button" href="%s">%s</a></p>' % (ask(it, sold), "Chci podobný" if sold else "Poptat kus"))
    body += ['      </div>', '      <div class="piece__text">']
    for par in [p.strip() for p in (it.get("popis") or "").split("\n\n") if p.strip()]:
        body.append('        <p data-kus="popis">%s</p>' % esc(" ".join(par.split())))
    if data.for_sale(it):
        # nabídka na dálku musí říct, kdo zboží vyrobil a jak ho najít (nařízení 2023/988, čl. 19)
        body.append('        <p class="piece__maker">Výrobce: <span data-site="legalName"></span>, <span data-site="name"></span>, '
                    '<span data-site="address"></span>, <a data-site="email" href="mailto:"></a></p>')
    body += ['      </div>', '    </div>', '  </section>']
    m = data.measurement()
    event = m.event_block("view_item", m.ecommerce([measured(data, it)], data.shop().currency if data.shop() else "CZK")) if m else ""
    desc = ", ".join(x for x in [name] + [v for _, v in facts] if x)
    return slug, page(slug, data, name[:48], "%s. Hotový kus z truhlářství Habr." % desc[:140], body, event=event)


def pages(data=None):
    """{slug: html} všech stránek kolekce (před buildem: sloty hlavičky a patičky prázdné)."""
    data = data or W.Data()
    all_items = items(data)
    for it in all_items:
        if not isinstance(it, dict) or not isinstance(it.get("id"), str):
            raise W.BuildError("%s: položka bez id" % DATA)
    out = {LIST: listing(data, [x for x in all_items if not x.get("smazano")])}
    for it in all_items:
        slug, text = detail(data, it)
        out[slug] = text
    return out


if __name__ == "__main__":
    for s in sorted(pages()):
        print(s)
