# -*- coding: utf-8 -*-
"""Generátor stránek kolekce Hotové kusy (Khoder CMS, cms.toml [collections.kusy]): výpis
www/hotove-kusy.html a stránka každého kusu www/kusy/<id>.html z content/kusy.json.

Kusy spravuje správce webu v editoru (panel Hotové kusy): přidá kus s fotkami, upraví ho, přesune mezi
K mání a Prodané nebo smaže. Editor zapíše data, řádek manifestu a fotky do www/foto/kusy/ a stránky
přestaví tímhle generátorem. Smazaný kus, který už byl na webu, zůstane v datech se "smazano": jeho
stránka řekne, že už není v nabídce (noindex), z výpisu i sitemapy zmizí.

Stránky mají sloty hlavičky a patičky prázdné, vyplní je build (build/web.py render) jako u ručních
stránek. Texty kusů se do HTML zapisují tak, jak jsou v datech (jen escapované), aby je editor našel
a klik do textu na stránce kusu zapsal zpět do content/kusy.json.

  python build/kusy.py        vypíše, které stránky by napsal (zapisuje build/build.py)
"""
import html
import sys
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


def page(slug, data, title, description, body, noindex=False):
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
             '<link rel="stylesheet" href="/assets/style.css">', '</head>', '<body>',
             '<!-- PARTIAL:header -->', '<!-- /PARTIAL:header -->', '<main>']
    tail = ['</main>', '<!-- PARTIAL:footer -->', '<!-- /PARTIAL:footer -->', '<script src="/assets/menu.js" defer></script>',
            '</body>', '</html>', '']
    return "\n".join(head + body + tail)


def photo(ph, sizes):
    return ('<figure class="photo"><img src="/%s" srcset="/%s 800w, /%s 1600w" sizes="%s" alt="%s" width="%d" '
            'height="%d" loading="lazy"></figure>' % (attr(ph["src"]), attr(ph["src_male"]), attr(ph["src"]), sizes,
                                                      attr(ph.get("alt")), ph.get("w") or 800, ph.get("h") or 600))


def card(it):
    ph = (it.get("fotky") or [None])[0]
    out = ['        <article class="item">']
    if ph:
        out.append('          <a href="/kusy/%s">%s</a>' % (it["id"], photo(ph, "(max-width: 760px) 100vw, 33vw")))
    out.append('          <h3><a href="/kusy/%s">%s</a></h3>' % (it["id"], esc(it.get("nazev"))))
    if it.get("material"):
        out.append('          <p>%s</p>' % esc(it["material"]))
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
            for it in mine:
                body += card(it)
            body.append('      </div>')
        else:
            body.append('      <p>Teď tu nic není.</p>')
        body += ['    </div>', '  </section>']
    return page(LIST, data, "Hotové kusy z dílny", "Hotové kusy nábytku z truhlářství Habr: co je k mání a co už "
                "slouží jinde.", body)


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
    body = ['  <section class="page-head">', '    <div class="wrap">',
            '      <p><a href="/%s#%s">%s</a></p>' % (LIST, it.get("stav"), "Prodané kusy" if sold else "Kusy k mání"),
            '      <h1>%s</h1>' % esc(name)]
    if sold:
        body.append('      <p class="lead">Prodáno. Podobný kus vám vyrobíme na míru.</p>')
    if facts:
        body.append('      <ul>')
        body += ['        <li>%s</li>' % esc(v) for _, v in facts]
        body.append('      </ul>')
    for par in [p.strip() for p in (it.get("popis") or "").split("\n\n") if p.strip()]:
        body.append('      <p>%s</p>' % esc(" ".join(par.split())))
    body += ['      <p><a class="button" href="/kontakt#poptavka">%s</a></p>' % ("Chci podobný" if sold else "Poptat kus"),
             '    </div>', '  </section>']
    photos = it.get("fotky") or []
    if photos:
        body += ['  <section class="section">', '    <div class="wrap">', '      <div class="materials">']
        body += ['        %s' % photo(ph, "(max-width: 760px) 100vw, 33vw") for ph in photos]
        body += ['      </div>', '    </div>', '  </section>']
    desc = ", ".join(x for x in [name] + [v for _, v in facts] if x)
    return slug, page(slug, data, name[:48], "%s. Hotový kus z truhlářství Habr." % desc[:140], body)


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
