# -*- coding: utf-8 -*-
"""Kolekce položek z dat webu (0.3.0): položky s poli, fotkami a stavem, které editor spravuje v panelu.

Kolekci popisuje cms.toml v sekci [collections.<klíč>]:

  label  = "Kousky"                      název panelu
  item   = "kousek"                      „Přidat kousek“, „Smazat kousek“
  file   = "<data>/kusy.json"            data kolekce: objekt s klíčem "polozky", zbytek souboru zůstane
  media  = "<složka stránek>/foto/kusy"  sem editor ukládá fotky (pod složkou stránek, [deploy] source),
                                         bez media je kolekce bez fotek
  page   = "<složka stránek>/kusy/{id}.html"   stránka položky (generovaná), nepovinné
  source = "<skript generátoru>"         skript, který stránky položek píše (povinné s page)
  states = [["k-mani", "K mání"], ["prodano", "Prodané"]]
  photos = { max = 8, sizes = [1600, 800] }
  fields = [{ key = "nazev", label = "Název", type = "text", required = true }, …]
           type: text, textarea, choice (options = [[hodnota, popisek]]), number (unit = "Kč",
           decimals = 0 až 3), size (tři rozměry v cm); hint = nápověda pod polem; první pole je název
           položky
  tool   = false                         kolekce bez vlastní části v rámu editoru (otevírá ji odkaz
                                         #kolekce-<klíč>)
  icon   = "shirt"                       ikona části (jméno ze static/icons.svg), bez ní ji vybere frame.py
  color  = "amber"                       barva části (frame.COLORS), bez ní podle pořadí kolekcí
  mark   = "data-kus"                    atribut, kterým web značí místa kolekce ve stránkách: na stránce položky
                                         nese klíč pole (nebo „fotky“), ve výpisech id položky. Editor podle něj
                                         ukáže, kde na stránce pole je, a otevře položku vedle její stránky.

Číslo (type number) je v datech text s tečkou a bez mezer („2390“, „3.2“), rozměry (type size) tři taková čísla
s křížkem („62 × 22.5 × 20“), prázdné pole je prázdný text.

Položka v datech: {"id", "stav", "stav_od" (datum přesunu), "pridano", <pole>, "fotky": [{src, src_male,
w, h, alt}]}. src jsou cesty vůči složce stránek (foto/kusy/<otisk>-1600.webp), první fotka je hlavní.
Pořadí v poli polozky je pořadí na webu. Smazaná položka, jejíž stránka už je v HEAD (publikovaná),
zůstane v datech se "smazano": datum: deploy nic nemaže, takže generátor ji vykreslí jako stránku „už není
v nabídce“ s noindex a vynechá ji z výpisů a sitemapy; panel ji nevidí. Nepublikovaná položka zmizí celá,
i se stránkou, řádkem manifestu a fotkami, které nikde jinde nejsou.

Jak web položky vykreslí (výpis podle stavu, detail), dělá generátor webu, ne motor. Motor zapíše data,
řádek manifestu a fotky, zkušebním buildem generátoru (adapter.Site.generate) přestaví stránky, kterých se
změna týká (adapter.Site.collection_reach), a všechno uloží jedním záznamem journalu (kind replace): Vrátit,
panel Změny i Publikovat fungují jako u textů.

Fotky zmenšuje prohlížeč (canvas, motor je jen standardní knihovna): editor dostane dvě velikosti, z hlavičky
WebP nebo JPEG ověří typ a rozměr a uloží je pod jménem z otisku obsahu do čekárny v journalu (upload/).
Uložení položky je odtud přesune do repa.
"""
import base64
import datetime
import hashlib
import html
import json
import re
import subprocess
import unicodedata
from collections import Counter
from pathlib import Path

import jsonsource as J
from fail import Fail

LIST = "polozky"
FIELD_TYPES = ("text", "textarea", "choice", "number", "size")
TIMES = " × "                             # mezi rozměry v datech
MAX_FIELD = 20000                         # znaků v jednom poli
FORMATS = {"webp": ".webp", "jpeg": ".jpg"}
PHOTO_KEYS = ("src", "src_male", "w", "h", "alt")
_NAME = re.compile(r"[0-9a-f]{16}-\d+\.(?:webp|jpg)\Z")
_WORD = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
_MARK = re.compile(r"data-[a-z0-9]+(?:-[a-z0-9]+)*")


class CollectionError(ValueError):
    pass


# ── nastavení ──
class Collection:
    def __init__(self, key, d, source):
        def need(k):
            v = d.get(k)
            if not isinstance(v, str) or not v.strip():
                raise CollectionError("cms.toml [collections.%s]: chybí %s." % (key, k))
            return v.strip().strip("/")

        self.key = key
        self.label = d.get("label") or key
        self.item = d.get("item") or "položka"
        self.file = need("file")
        self.media = need("media") if "media" in d or d.get("photos") else None
        if self.media and (not self.media.startswith(source + "/") or self.media == source):
            raise CollectionError("cms.toml [collections.%s]: media musí být podsložka %s/." % (key, source))
        self.tool = d.get("tool", True) is not False
        self.icon, self.color, self.mark = (d.get(k) or None for k in ("icon", "color", "mark"))
        if self.icon and not _WORD.fullmatch(str(self.icon)):
            raise CollectionError("cms.toml [collections.%s]: icon je jméno ikony ze static/icons.svg, ne %r." % (key, self.icon))
        if self.mark and not _MARK.fullmatch(str(self.mark)):
            raise CollectionError("cms.toml [collections.%s]: mark je atribut data-…, ne %r." % (key, self.mark))
        self.page = (d.get("page") or "").strip("/") or None
        self.source = (d.get("source") or "").strip("/") or None
        if self.page:
            if "{id}" not in self.page or not self.page.startswith(source + "/") or not self.page.endswith(".html"):
                raise CollectionError("cms.toml [collections.%s]: page musí být %s/….html s {id}." % (key, source))
            if not self.source:
                raise CollectionError("cms.toml [collections.%s]: page potřebuje source (skript generátoru)." % key)
        states = d.get("states") or []
        if not states or not all(isinstance(s, list) and len(s) == 2 and all(isinstance(x, str) for x in s)
                                 for s in states):
            raise CollectionError("cms.toml [collections.%s]: states = [[hodnota, popisek], …]." % key)
        self.states = [(k, label) for k, label in states]
        ph = d.get("photos") or {}
        sizes = ph.get("sizes") or [1600, 800]
        if len(sizes) != 2 or not all(isinstance(x, int) and 100 <= x <= 4000 for x in sizes) or sizes[1] > sizes[0]:
            raise CollectionError("cms.toml [collections.%s]: photos.sizes = [velká, malá] v px." % key)
        self.sizes = sizes
        self.max_photos = int(ph.get("max", 8)) if self.media else 0
        fields = d.get("fields") or []
        if not fields:
            raise CollectionError("cms.toml [collections.%s]: chybí fields." % key)
        self.fields = []
        for f in fields:
            k = f.get("key")
            if not isinstance(k, str) or not re.fullmatch(r"[a-z][a-z0-9_]*", k) or k in RESERVED:
                raise CollectionError("cms.toml [collections.%s]: pole %r má neplatný key." % (key, k))
            t = f.get("type", "text")
            if t not in FIELD_TYPES:
                raise CollectionError("cms.toml [collections.%s]: pole %s má neznámý type %r." % (key, k, t))
            opts = [(o[0], o[1]) for o in f.get("options") or []] if t == "choice" else []
            if t == "choice" and not opts:
                raise CollectionError("cms.toml [collections.%s]: pole %s typu choice potřebuje options." % (key, k))
            rec = {"key": k, "label": f.get("label") or k, "type": t,
                   "required": bool(f.get("required")), "options": opts}
            if f.get("hint"):
                rec["hint"] = str(f["hint"])
            if t == "number":
                rec["unit"], rec["decimals"] = str(f.get("unit") or ""), f.get("decimals", 0)
                if rec["decimals"] not in (0, 1, 2, 3):
                    raise CollectionError("cms.toml [collections.%s]: pole %s má decimals 0 až 3." % (key, k))
            self.fields.append(rec)
        self.title = self.fields[0]["key"]
        self.prefix = self.media[len(source) + 1:] if self.media else None   # foto/kusy: vůči složce stránek
        self.source_dir = source

    def page_rel(self, iid):
        return self.page.replace("{id}", iid) if self.page else None

    def state_label(self, st):
        return dict(self.states).get(st, st)

    def meta(self):
        """Nastavení pro panel editoru."""
        return {"key": self.key, "label": self.label, "item": self.item, "states": self.states,
                "fields": self.fields, "page": bool(self.page), "mark": self.mark,
                "photos": {"max": self.max_photos, "sizes": self.sizes} if self.media else None}


RESERVED = {"id", "stav", "stav_od", "pridano", "smazano", "fotky"}


def collections(site):
    """{klíč: Collection} z cms.toml webu (prázdné = web kolekci nemá)."""
    cache = getattr(site, "_collections", None)
    if cache is None:
        conf = site.config.get("collections") or {}
        if not isinstance(conf, dict):
            raise CollectionError("cms.toml [collections] musí být tabulka kolekcí.")
        cache = {k: Collection(k, v, site.source) for k, v in conf.items()}
        site._collections = cache
    return cache


def get(site, key):
    c = collections(site).get(key)
    if c is None:
        raise Fail("Web nemá kolekci %s." % key, status=404)
    return c


# ── data ──
def read(root, coll):
    """(text souboru, data). Chybějící soubor = prázdná kolekce."""
    p = Path(root) / coll.file
    if not p.exists():
        return None, {LIST: []}
    raw = p.read_text(encoding="utf-8")
    data = json.loads(raw)
    if not isinstance(data, dict) or not isinstance(data.get(LIST, []), list):
        raise Fail("%s: data kolekce musí být objekt s polem %s." % (coll.file, LIST), status=500)
    data.setdefault(LIST, [])
    return raw, data


def text_with(raw, items):
    """Text souboru kolekce s novým polem položek, zbytek souboru beze změny."""
    if raw is None:
        return json.dumps({LIST: items}, ensure_ascii=False, indent=2) + "\n"
    if LIST not in json.loads(raw):
        data = json.loads(raw)
        data[LIST] = items
        return J.replace(raw, (), data)
    return J.replace(raw, (LIST,), items)


def version(raw):
    """Otisk dat kolekce, který panel posílá zpět (souběžná úprava)."""
    return hashlib.sha1((raw or "").encode("utf-8")).hexdigest()[:16]


def slugify(text):
    s = unicodedata.normalize("NFKD", text or "").encode("ascii", "ignore").decode("ascii").lower()
    s = re.sub(r"[^a-z0-9]+", "-", s).strip("-")
    return s[:60].strip("-") or "polozka"


def new_id(title, taken):
    base = slugify(title)
    iid, n = base, 2
    while iid in taken:
        iid, n = "%s-%d" % (base, n), n + 1
    return iid


def live(items):
    return [x for x in items if not x.get("smazano")]


def shown_items(editor, coll, gone=False):
    """Položky pro rám editoru a seznam stránek, gone = i smazané, jejichž stránka na webu ještě stojí. Nečitelný
    soubor kolekce rám neshodí, chybu řekne až její panel."""
    try:
        items = read(editor.root, coll)[1][LIST]
    except (OSError, ValueError, Fail):
        return []
    return items if gone else live(items)


def today():
    return datetime.date.today().isoformat()


# ── fotky ──
def image_info(data):
    """(formát, šířka, výška) z hlavičky WebP nebo JPEG, jinak CollectionError."""
    if len(data) >= 30 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        chunk = data[12:16]
        if chunk == b"VP8 " and data[23:26] == b"\x9d\x01\x2a":
            return "webp", int.from_bytes(data[26:28], "little") & 0x3FFF, int.from_bytes(data[28:30], "little") & 0x3FFF
        if chunk == b"VP8L" and data[20] == 0x2F:
            b = int.from_bytes(data[21:25], "little")
            return "webp", (b & 0x3FFF) + 1, ((b >> 14) & 0x3FFF) + 1
        if chunk == b"VP8X":
            return "webp", int.from_bytes(data[24:27], "little") + 1, int.from_bytes(data[27:30], "little") + 1
        raise CollectionError("Soubor WebP má neznámou hlavičku.")
    if data[:3] == b"\xff\xd8\xff":
        i = 2
        while i + 9 < len(data):
            if data[i] != 0xFF:
                raise CollectionError("Soubor JPEG je poškozený.")
            m = data[i + 1]
            if m in (0xD8, 0x01) or 0xD0 <= m <= 0xD7:
                i += 2
                continue
            size = int.from_bytes(data[i + 2:i + 4], "big")
            if 0xC0 <= m <= 0xCF and m not in (0xC4, 0xC8, 0xCC):
                return "jpeg", int.from_bytes(data[i + 7:i + 9], "big"), int.from_bytes(data[i + 5:i + 7], "big")
            i += 2 + size
        raise CollectionError("Soubor JPEG nemá rozměr.")
    raise CollectionError("Fotka musí být WebP nebo JPEG.")


def _check_photo(data, limit):
    fmt, w, h = image_info(data)
    if not w or not h:
        raise CollectionError("Fotka nemá rozměr.")
    if max(w, h) > limit:
        raise CollectionError("Fotka má %d × %d px, editor bere nejvýš %d px na delší straně." % (w, h, limit))
    return fmt, w, h


def upload_dir(editor):
    d = editor.journal.dir / "upload"
    d.mkdir(exist_ok=True)
    return d


def stage_photo(editor, coll, big_b64, small_b64):
    """Dvě velikosti fotky (base64) do čekárny journalu. Vrací záznam fotky {src, src_male, w, h, alt}."""
    try:
        big, small = base64.b64decode(big_b64, validate=True), base64.b64decode(small_b64, validate=True)
    except (ValueError, TypeError):
        raise Fail("Fotka nepřišla celá, zkuste ji nahrát znovu.", status=400)
    try:
        fmt, w, h = _check_photo(big, coll.sizes[0])
        fmt2, _, _ = _check_photo(small, coll.sizes[1])
    except CollectionError as e:
        raise Fail(str(e), code="photo", status=422)
    if fmt != fmt2:
        raise Fail("Obě velikosti fotky musí mít stejný formát.", code="photo", status=422)
    name = hashlib.sha1(big).hexdigest()[:16]
    ext = FORMATS[fmt]
    d = upload_dir(editor)
    rec = {"src": "%s/%s-%d%s" % (coll.prefix, name, coll.sizes[0], ext),
           "src_male": "%s/%s-%d%s" % (coll.prefix, name, coll.sizes[1], ext), "w": w, "h": h, "alt": ""}
    for key, data in (("src", big), ("src_male", small)):
        (d / rec[key].rsplit("/", 1)[1]).write_bytes(data)
    return rec


def _rel(src):
    """Cesta fotky vůči složce stránek; data webu ji smí psát i s úvodním lomítkem (/foto/kusy/x.webp)."""
    return src.lstrip("/")


def _photo_bytes(editor, coll, src):
    """Bajty fotky z čekárny (nová) nebo None, když už je v repu. Fotka v repu smí mít libovolné jméno
    (kolekce převzatá z dat webu), musí jen ležet ve složce kolekce. Jméno z otisku se vyžaduje jen
    u nové fotky z čekárny. Jiná cesta = Fail."""
    rel = _rel(src)
    name = rel.rsplit("/", 1)[-1]
    if not coll.media or not rel.startswith(coll.prefix + "/") or "\\" in rel or any(x in ("", ".", "..") for x in rel.split("/")):
        raise Fail("Fotka %s nepatří do kolekce." % src, status=400)
    if (editor.root / coll.source_dir / rel).is_file():
        return None
    if rel != "%s/%s" % (coll.prefix, name) or not _NAME.match(name):
        raise Fail("Fotka %s nepatří do kolekce." % src, status=400)
    f = upload_dir(editor) / name
    if not f.is_file():
        raise Fail("Fotka %s se ztratila, nahrajte ji znovu." % name, code="photo", status=409)
    return f.read_bytes()


def in_head(root, rels):
    """Které cesty už jsou v HEAD (publikované). Bez gitu žádná."""
    rels = [r for r in rels if r]
    if not rels or not (Path(root) / ".git").exists():
        return set()
    try:
        # -z a quotePath=false: jména s diakritikou bez uvozovek a escapů, jinak by nesedla na cesty v kódu
        p = subprocess.run(["git", "-c", "core.quotePath=false", "ls-tree", "-r", "-z", "--name-only", "HEAD",
                            "--", *rels], cwd=root, capture_output=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return set()
    return {x for x in p.stdout.decode("utf-8", "replace").split("\0") if x} if p.returncode == 0 else set()


# ── vstup z panelu ──
def number(text, decimals=0, unit=""):
    """Číslo z panelu jako text do dat: „2 390 Kč“ → 2390, „3,20“ → 3.2. None = není to číslo, má víc
    desetinných míst nebo nejde poznat, co znamená (2.390 u pole s desetinami: tisíce, nebo zlomek?)."""
    s = "".join(text.split())
    if unit and s.lower().endswith(unit.lower()):
        s = s[:-len(unit)]
    if re.fullmatch(r"\d{1,3}(?:\.\d{3})+", s):
        if decimals:
            return None
        s = s.replace(".", "")
    m = re.fullmatch(r"(\d{1,9})(?:[.,](\d+))?", s)
    if not m:
        return None
    frac = (m.group(2) or "").rstrip("0")
    if len(frac) > decimals:
        return None
    return str(int(m.group(1))) + ("." + frac if frac else "")


def size(text):
    """Tři rozměry v cm z panelu jako text do dat: „62x22,5x20 cm“ i „62 22 20“ → „62 × 22 × 20“. None = nejsou to
    tři rozměry."""
    parts = [number(p, 1, "cm") for p in (re.split("[x×*]", text.lower()) if re.search("[x×*]", text.lower()) else text.split())]
    return TIMES.join(parts) if len(parts) == 3 and all(p and float(p) for p in parts) else None


def clean_item(coll, src, old=None):
    """Pole a fotky položky z panelu, ověřené proti nastavení. Vrací novou položku (bez id a stavu)."""
    out = {}
    fields = src.get("fields") or {}
    if not isinstance(fields, dict):
        raise Fail("Pole položky přišla v neplatném tvaru.", status=400)
    for f in coll.fields:
        v = fields.get(f["key"], (old or {}).get(f["key"], ""))
        if not isinstance(v, str):
            raise Fail("Pole %s musí být text." % f["label"], status=400)
        v = v.replace(chr(13) + chr(10), chr(10)).strip()
        if f["type"] != "textarea":
            v = " ".join(v.split())
        if len(v) > MAX_FIELD:
            raise Fail("Pole %s je příliš dlouhé." % f["label"], status=422)
        if f["type"] == "choice" and v and v not in dict(f["options"]):
            raise Fail("Pole %s nemá volbu %r." % (f["label"], v), status=422)
        if f["required"] and not v:
            raise Fail("Vyplňte pole %s." % f["label"], code="required", status=422)
        if f["type"] == "number" and v:
            n = number(v, f["decimals"], f["unit"])
            if n is None:
                raise Fail("Pole %s musí být číslo, třeba %s." % (f["label"], "3,2" if f["decimals"] else "2390"),
                           code="number", status=422)
            v = n
        if f["type"] == "size" and v:
            v = size(v)
            if v is None:
                raise Fail("Pole %s potřebuje délku, šířku a výšku v centimetrech, třeba 62 × 22 × 20." % f["label"],
                           code="size", status=422)
        out[f["key"]] = v
    if not coll.media:
        return out
    photos = src.get("fotky", (old or {}).get("fotky", []))
    if not isinstance(photos, list) or len(photos) > coll.max_photos:
        raise Fail("Položka může mít nejvýš %d fotek." % coll.max_photos, code="photo", status=422)
    clean = []
    for i, ph in enumerate(photos):
        if not isinstance(ph, dict) or not isinstance(ph.get("src"), str) or not isinstance(ph.get("src_male"), str):
            raise Fail("Fotka %d přišla v neplatném tvaru." % (i + 1), status=400)
        alt = ph.get("alt")
        alt = " ".join(alt.split()) if isinstance(alt, str) else ""
        title = out.get(coll.title) or ""
        rec = {"src": ph["src"], "src_male": ph["src_male"], "w": int(ph.get("w") or 0), "h": int(ph.get("h") or 0),
               "alt": alt or ("%s, fotka %d" % (title, i + 1) if i else title)}
        clean.append(rec)
    out["fotky"] = clean
    return out


def _photo_files(coll, items):
    return {coll.source_dir + "/" + _rel(ph[k]) for x in items for ph in x.get("fotky") or [] for k in ("src", "src_male")}


# ── panel ──
def panel(editor, key):
    coll = get(editor.site, key)
    raw, data = read(editor.root, coll)
    items = live(data[LIST])
    counts = {st: sum(1 for x in items if x.get("stav") == st) for st, _ in coll.states}
    return {"collection": coll.meta(), "v": version(raw), "items": items, "counts": counts,
            "home": home(editor, coll), "where": pages_of(editor, coll, items)}


# ── kde web kolekci ukazuje ──
_MARKS = {}


def marks(editor, coll):
    """{slug: Counter hodnot atributu mark} stránek, které kolekci ukazují. Stránka se čte znovu jen po změně."""
    out = {}
    if not coll.mark:
        return out
    rx = re.compile(r'\s%s="([^"]*)"' % re.escape(coll.mark))
    for slug in editor.registry():
        f = editor.root / editor.page_rel(slug)
        try:
            stamp = f.stat().st_mtime_ns
        except OSError:
            continue
        key = (str(f), coll.mark)
        if key not in _MARKS or _MARKS[key][0] != stamp:
            _MARKS[key] = (stamp, Counter(html.unescape(v) for v in rx.findall(f.read_text(encoding="utf-8"))))
        if _MARKS[key][1]:
            out[slug] = _MARKS[key][1]
    return out


def home(editor, coll):
    """Stránka, vedle které se otevírá seznam kolekce: ta, co jich ukazuje nejvíc, jinak úvodní. Položky, které má
    každá stránka (menu), se nepočítají a při shodě má samostatný výpis přednost před úvodní stránkou."""
    reg, shown = editor.registry(), marks(editor, coll)
    ids = {x["id"] for x in shown_items(editor, coll)}
    least = {i: min(m[i] for m in shown.values()) for i in ids} if len(shown) > 1 else {}
    own = {slug: sum(m[i] > least.get(i, 0) for i in ids) for slug, m in shown.items()}
    if ids and len(shown) == 2 and not any(own.values()):       # dvě stránky s týmiž položkami: menu to není
        own = dict.fromkeys(own, 1)
    best = min(((-n, slug == "index", len(slug), slug) for slug, n in own.items() if n), default=None)
    return best[3] if best else "index" if "index" in reg else (sorted(reg) or [""])[0]


def pages_of(editor, coll, items):
    """{id položky: slug stránky, na které je vidět}: vlastní stránka, jinak výpis, který ji ukazuje."""
    reg, out = editor.registry(), {}
    shown = {} if coll.page else marks(editor, coll)
    first = home(editor, coll) if shown else None
    for x in items:
        if coll.page:
            slug = editor.site.page_slug(coll.page_rel(x["id"]))
        else:
            on = [s for s, m in shown.items() if x["id"] in m]
            slug = first if first in on else on[0] if on else None
        if slug in reg:
            out[x["id"]] = slug
    return out


def page_photos(editor, coll):
    """{slug stránky položky: malá verze její hlavní fotky, nebo None}, náhledy v seznamu stránek."""
    return {editor.site.page_slug(coll.page_rel(x["id"])): _rel(x["fotky"][0]["src_male"]) if x.get("fotky") and not x.get("smazano") else None
            for x in shown_items(editor, coll, gone=True)}


def of_page(editor, slug):
    """[(kolekce, id položky)] podle adresy stránky. Položka sama už být nemusí (smazaná, vrácené přidání)."""
    found = ((c, re.fullmatch(re.escape(c.page).replace(r"\{id\}", "([^/]+)"), editor.page_rel(slug)))
             for c in collections(editor.site).values() if c.page)
    return [(c, m.group(1)) for c, m in found if m]


def item_of(editor, slug):
    """(klíč kolekce, id, název) položky, které stránka patří, jinak None. Smazaná položka v panelu není."""
    for coll, iid in of_page(editor, slug):
        for x in shown_items(editor, coll):
            if x["id"] == iid:
                return coll.key, iid, x.get(coll.title) or ""
    return None


# ── uložení ──
def save(editor, key, op, d):
    """Akce panelu nad kolekcí: add, update, state, order, delete. d = tělo požadavku (v = otisk dat
    z panelu). Data, manifest, stránky a fotky jdou jedním záznamem journalu."""
    import apply as A
    site = editor.site
    coll = get(site, key)
    raw, data = read(editor.root, coll)
    if d.get("v") != version(raw):
        raise Fail("%s: data se mezitím změnila." % coll.label, code="stale", status=409)
    items = [dict(x) for x in data[LIST]]
    by_id = {x.get("id"): x for x in items}
    reg = site.registry()
    old_items = [dict(x) for x in items]

    def find(iid):
        x = by_id.get(iid)
        if x is None or x.get("smazano"):
            raise Fail("%s už v kolekci není." % coll.item.capitalize(), code="stale", status=409)
        return x

    def state_ok(st):
        if st not in dict(coll.states):
            raise Fail("Neznámý stav %r." % st, status=400)
        return st

    def top_of(st, it):
        """Položka it na začátek svého stavu (nová, přesunutá)."""
        if it in items:
            items.remove(it)
        at = next((i for i, x in enumerate(items) if x.get("stav") == st and not x.get("smazano")), None)
        items.insert(len(items) if at is None else at, it)

    label_item = None
    removed_page = None
    diffs = None
    if op == "add":
        st = state_ok(d.get("stav") or coll.states[0][0])
        it = clean_item(coll, d.get("item") or {})
        taken = set(by_id) | {s.rsplit("/", 1)[-1] for s in reg}
        iid = new_id(it[coll.title], taken)
        if coll.page and site.page_slug(coll.page_rel(iid)) in reg:
            iid = new_id(it[coll.title] + "-2", taken)
        new = {"id": iid, "stav": st, "stav_od": today(), "pridano": today()}
        new.update(it)
        top_of(st, new)
        label_item, what = new, "přidání"
    elif op == "update":
        it = find(d.get("id"))
        upd = clean_item(coll, d.get("item") or {}, it)
        st = d.get("stav")
        it.update(upd)
        if st and st != it.get("stav"):
            it["stav"], it["stav_od"] = state_ok(st), today()
            top_of(st, it)
        label_item, what = it, "úprava"
    elif op == "state":
        it = find(d.get("id"))
        st = state_ok(d.get("stav"))
        if st == it.get("stav"):
            return {"ok": True, "unchanged": True}
        it["stav"], it["stav_od"] = st, today()
        top_of(st, it)
        label_item, what = it, "přesun do %s" % coll.state_label(st)
    elif op == "order":
        st = state_ok(d.get("stav"))
        ids = d.get("ids")
        cur = [x for x in items if x.get("stav") == st and not x.get("smazano")]
        if not isinstance(ids, list) or sorted(ids) != sorted(x["id"] for x in cur):
            raise Fail("Pořadí se mezitím změnilo.", code="stale", status=409)
        slots = [i for i, x in enumerate(items) if x in cur]
        for i, iid in zip(slots, ids):
            items[i] = by_id[iid]
        label_item, what = None, "Pořadí %s" % coll.state_label(st)
    elif op == "delete":
        it = find(d.get("id"))
        page = coll.page_rel(it["id"])
        if page and in_head(editor.root, [page]):
            it["smazano"] = today()             # stránka zůstane na webu jako „už není v nabídce“
        else:
            items.remove(it)
            removed_page = page
        label_item, what = it, "smazání"
    else:
        raise Fail("Neznámá akce %r." % op, status=400)

    if items == old_items:
        return {"ok": True, "unchanged": True}
    if op in ("update", "state"):
        diffs = _diffs(coll, next(x for x in old_items if x["id"] == it["id"]), it)

    # zápisy: data, manifest, fotky
    new_raw = text_with(raw, items)
    texts = {coll.file: new_raw}
    mrel = site.pages_rel
    mraw = (editor.root / mrel).read_text(encoding="utf-8")
    manifest = json.loads(mraw)
    want = dict(manifest)
    if coll.page:
        for x in items:
            rel = coll.page_rel(x["id"])
            slug = site.page_slug(rel)
            if slug not in want:
                want[slug] = {"kind": "generated", "output": rel, "source": coll.source}
        if removed_page:
            want.pop(site.page_slug(removed_page), None)
    if want != manifest:
        texts[mrel] = _manifest_text(mraw, manifest, want)
    writes = {k: v.encode("utf-8") for k, v in texts.items()}
    used_new = _photo_files(coll, items)
    for x in items:
        for ph in x.get("fotky") or []:
            for k in ("src", "src_male"):
                b = _photo_bytes(editor, coll, ph[k])
                if b is not None:
                    writes[coll.source_dir + "/" + _rel(ph[k])] = b
    gone = _photo_files(coll, old_items) - used_new
    published = in_head(editor.root, sorted(gone))
    for rel in sorted(gone - published):
        if (editor.root / rel).exists():
            writes[rel] = None                  # nepublikovaná fotka, kterou už nic nenese

    # stránky: zkušební build generátoru s novými daty a manifestem, stránky z collection_reach
    pages, warnings = _rebuild(editor, coll, texts, removed_page)
    # kontrola webu hledá soubory a stránky na disku: odkaz na fotku nebo stránku, kterou tenhle záznam
    # teprve zapíše, není chyba
    pending = [rel[len(coll.source_dir) + 1:] for rel, b in writes.items()
               if b is not None and coll.media and rel.startswith(coll.media + "/")
               and not (editor.root / rel).exists()]
    pending += [s for s, h in pages.items() if h is not None and not (editor.root / site.page_rel(s)).exists()]
    if pending:
        new = re.compile(r"(?<![\w-])/?(?:%s)(?:\.html)?(?![\w.-])" % "|".join(re.escape(x) for x in pending))
        warnings = [w for w in warnings if not new.search(w)]
    for slug, html in pages.items():
        rel = site.page_rel(slug)
        writes[rel] = None if html is None else html.encode("utf-8")

    title = (label_item or {}).get(coll.title) or ""
    label = "%s · %s (%s)" % (coll.label, title, what) if title else "%s · %s" % (coll.label, what)
    before = _summary(coll, old_items, (label_item or {}).get("id"))
    after = _summary(coll, items, (label_item or {}).get("id"))
    with A.write_lock(editor.root):
        cur, _ = read(editor.root, coll)
        if version(cur) != d.get("v"):
            raise Fail("%s: data se mezitím změnila." % coll.label, code="stale", status=409)
        entry = editor.journal.write(writes, slug=None, kind="replace", pages=sorted(s for s in pages),
                                     block=None, part=coll.file, collection=coll.key,
                                     label=label[:200], before=before, after=after, diffs=diffs)
    for x in list(upload_dir(editor).iterdir()) if coll.media else []:
        if coll.media + "/" + x.name in writes:
            x.unlink()
    out = panel(editor, key)
    out.update(ok=True, entry=entry["id"], pages=sorted(pages), warnings=warnings,
               id=(label_item or {}).get("id"))
    return out


def _summary(coll, items, iid):
    x = next((i for i in items if i.get("id") == iid), None)
    if x is None:
        return "" if iid else ", ".join(i.get(coll.title, "") for i in live(items))[:300]
    if x.get("smazano"):
        return "smazáno"
    parts = [x.get(coll.title, ""), coll.state_label(x.get("stav"))]
    parts += ["%s %s" % (x[f["key"]].replace(".", ","), f["unit"]) for f in coll.fields
              if f["type"] == "number" and x.get(f["key"])]
    if coll.media:
        parts.append(_photo_count(x.get("fotky") or []))
    return " · ".join(p.strip() for p in parts if p)[:300]


def _photo_count(photos):
    n = len(photos)
    return "%d %s" % (n, "fotka" if n == 1 else "fotky" if 1 < n < 5 else "fotek")


def _diffs(coll, old, new):
    """Co úprava na položce změnila: [{label, before, after}] po polích, pro panel Změny."""
    def shown(f, x):
        v = x.get(f["key"]) or ""
        if f["type"] == "choice":
            return dict(f["options"]).get(v, v)
        return ("%s %s" % (v.replace(".", ","), f["unit"])).strip() if f["type"] == "number" and v else v
    out = [{"label": f["label"], "before": shown(f, old), "after": shown(f, new)} for f in coll.fields]
    out.append({"label": "Stav", "before": coll.state_label(old.get("stav")), "after": coll.state_label(new.get("stav"))})
    a, b = old.get("fotky") or [], new.get("fotky") or []
    if a != b:
        was, now = [p["src"] for p in a], [p["src"] for p in b]
        how = ("jiné popisky" if was == now else "jiné pořadí" if sorted(was) == sorted(now)
               else "vyměněné" if len(was) == len(now) else "")
        out.append({"label": "Fotky", "before": "" if how else _photo_count(a), "after": how or _photo_count(b)})
    return [d for d in out if d["before"] != d["after"]]


def _manifest_text(raw, old, want):
    """Manifest s přidanými a odebranými stránkami; seřazený manifest zůstane seřazený."""
    if list(old) == sorted(old):
        want = dict(sorted(want.items()))
    text = json.dumps(want, ensure_ascii=False, indent=2) + "\n"
    if json.dumps(old, ensure_ascii=False, indent=2) + "\n" != raw:
        text = J.replace(raw, (), want)
    return text


def _rebuild(editor, coll, texts, removed_page):
    """{slug: nové html, None = stránku smazat} stránek, které se se změnou kolekce mění, a varování
    kontroly webu. Generátor dostane nová data i manifest (stránky nových položek)."""
    site = editor.site
    reg = site.registry()
    out, warnings = {}, []
    reach = site.collection_reach(coll.key)
    if site.scripts():
        ok, err, outputs = site.generate(texts, None)
        if not ok:
            raise Fail("Build s novými daty kolekce selhal, nic jsem nezapsal.", code="verify",
                       details=[x for x in err.strip().splitlines() if x.strip()][-6:])
        want = json.loads(texts.get(site.pages_rel) or (editor.root / site.pages_rel).read_text(encoding="utf-8"))
        for slug in sorted(outputs):
            if slug not in want:
                continue
            if reach is not None and slug not in reach and slug in reg:
                continue
            p = editor.root / site.page_rel(slug)
            cur = p.read_text(encoding="utf-8") if p.exists() else None
            cand = editor.inject(outputs[slug], slug)
            if cand != cur:
                warnings += editor.check(slug, cand)
                out[slug] = cand
    hand = [s for s in (reach or []) if s in reg and reg[s]["kind"] != "generated"]
    if hand:
        gen = set(site.generator_files())
        with site.overlay({k: v for k, v in texts.items() if k not in gen and k != site.pages_rel}):
            for s in hand:
                cur = editor.read_page(s)
                cand = editor.inject(cur, s)
                if cand != cur:
                    warnings += editor.check(s, cand)
                    out[s] = cand
    if removed_page:
        slug = site.page_slug(removed_page)
        if (editor.root / removed_page).exists():
            out[slug] = None
    return out, list(dict.fromkeys(warnings))


def config_metas(site):
    """Kolekce webu pro editační pohled (meta ke-collections): {klíč: {label, item, tool, mark, places}}.
    places = hodnoty atributu mark, které na stránce položky značí její pole a fotky (jiná hodnota je id položky)."""
    return {k: {"label": c.label, "item": c.item, "tool": c.tool, "mark": c.mark,
                "places": [f["key"] for f in c.fields] + (["fotky"] if c.media else [])}
            for k, c in collections(site).items()}
