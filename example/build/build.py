# -*- coding: utf-8 -*-
"""Build a kontrola ukázkového webu: stránky z content/pages.json projdou kroky buildu (build/web.py)
a zapíšou se na místě, jen když se změnily; pak kontrola celého webu. Chyba = exit 1, nic se nenasadí.

  python build/build.py            build + kontrola
  python build/build.py --verify   jen kontrola

Build drží zámek buildu Khoder CMS (cms/buildlock.py), když je motor vedle webu: build a uložení
z editoru se tak nepřekryjí.
"""
import contextlib
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import kusy as K  # noqa: E402
import web as W  # noqa: E402


def lock():
    if W.engine() is None:
        return contextlib.nullcontext()
    import buildlock
    return buildlock.hold("build/build.py")


def build(data):
    changed = sum(len(p.sync()) for p in data.parts())       # PHP části z motoru: www/prodej/, www/poptavky/ a www/mereni/
    manifest = data.manifest()
    generated = K.pages(data)
    for slug in sorted(manifest):
        path = data.root / data.source / (slug + ".html")
        if manifest[slug].get("kind") == W.GENERATED:
            if slug not in generated:
                continue                          # stránku bez dat ohlásí kontrola
            cur = path.read_text(encoding="utf-8") if path.is_file() else None
            src = generated[slug]
        else:
            if not path.is_file():
                continue                          # chybějící stránku ohlásí kontrola
            with open(path, encoding="utf-8", newline="") as f:
                cur = f.read()
            src = cur
        new = W.render(slug, src, data)
        if new != cur:
            path.parent.mkdir(parents=True, exist_ok=True)
            with open(path, "w", encoding="utf-8", newline="") as f:
                f.write(new)
            changed += 1
    print("build: %d stránek, %d souborů aktualizováno" % (len(manifest), changed))


def generated_drift(data):
    """Generované stránky, které neodpovídají datům kolekce (generátor by je napsal jinak)."""
    out = []
    manifest = data.manifest()
    pages = K.pages(data)
    for slug, it in sorted(manifest.items()):
        if it.get("kind") != W.GENERATED:
            continue
        if slug not in pages:
            out.append("%s/%s.html: generátor %s ji nepíše, stránka neodpovídá datům" % (data.source, slug, K.SCRIPT))
            continue
        path = data.root / data.source / (slug + ".html")
        if path.is_file() and path.read_text(encoding="utf-8") != W.render(slug, pages[slug], data):
            out.append("%s/%s.html: stránka neodpovídá datům %s (spusťte python build/build.py)" % (data.source, slug, K.DATA))
    for slug in sorted(set(pages) - set(manifest)):
        out.append("%s/%s.html: kus z %s nemá řádek v %s" % (data.source, slug, K.DATA, data.manifest_rel))
    return out


def parts_drift(data):
    """Soubory PHP částí, které neodpovídají motoru (po jeho aktualizaci je přepíše build)."""
    return ["%s: soubor z motoru neodpovídá datům a verzi motoru (spusťte python build/build.py)" % rel
            for p in data.parts() for rel in p.stale()]


def main(argv):
    with lock():
        try:
            if "--verify" not in argv:
                build(W.Data())
            data = W.Data()
            fails = W.verify(data) + generated_drift(data) + parts_drift(data)
        except W.BuildError as e:
            print("BUILD FAILED: %s" % e)
            return 1
    pages = len(list((data.root / data.source).rglob("*.html")))
    # obsahová hlášení kontroly webu publikaci nezastaví: o textu rozhoduje majitel webu (cms/README.md
    # § Úprava se neodmítá); zastaví ji build, který spadl (BuildError výš), a stránka, která
    # neodpovídá datům (build ji nepřestavěl)
    drift = [x for x in fails if "neodpovídá datům" in x or "nemá řádek" in x]
    print("verify: %d stránek | %d hlášení" % (pages, len(fails)))
    for x in fails:
        print("  - " + x)
    if drift:
        print("BUILD FAILED, nenasazovat.")
        return 1
    print("BUILD OK")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
