# -*- coding: utf-8 -*-
"""Kontejner Google Tag Manageru z plánu měření (measurement.py): soubor pro import (Správce, Importovat kontejner).

Kontejner je pro všechny weby stejný. Identifikátory, parametry stránky i události čte z datové vrstvy, takže se po změně
ID nebo textu na webu nemusí nic publikovat znovu. Značky, pro které web nemá ID, v něm nejsou.

  Google tag            zobrazení stránky, spouští se při inicializaci
  GA4 - prodej          události s objektem ecommerce, jméno i obsah bere z datové vrstvy
  GA4 - ostatní         události s event_params. Zvlášť proto, že prázdný parametr value nebo currency by u prodeje přepsal
                        hodnotu z ecommerce
  Google Ads - …        konverze s hodnotou, číslem objednávky a otiskem kontaktu (rozšířené konverze)

Otisk kontejneru nese výjimka „Kontejner“ na značce Google: jméno události, která nikdy nenastane. Panel Měření podle něj
pozná, jestli publikovaná verze odpovídá webu (published). Do kontejneru se propisuje plán, režim souhlasu a Google Ads.

Nákup posílá do GA4 server. Prohlížeč ho hlásí jen reklamám a značku GA4 u něj blokuje výjimka podle server_side.ga4.
Souhlas nastavuje stránka před kontejnerem, v kontejneru žádná značka souhlasu není. V základním režimu má každá značka
i dodatečnou kontrolu souhlasu: kdo povolí jen měření návštěvnosti, tomu se značky Google Ads vůbec nespustí. Bez ní by
Googlu odeslaly zprávu bez cookies. Pokročilý režim tyhle zprávy naopak chce, po jeho zapnutí se kontejner importuje znovu.
"""
import hashlib
import json
import re
import time

NAME = "Khoder CMS"
INIT, ALL_PAGES = "2147479573", "2147479553"            # vestavěné spouštěče Inicializace a Všechny stránky
MARK_RE = re.compile(r"khoder-cms:(\d+)-([0-9a-f]{8})")
# ID, které je v kontejneru napsané natvrdo: naše značky ho berou z datové vrstvy, takže patří cizí značce
FOREIGN_RE = re.compile(r'"(G-[A-Z0-9]{6,14}|AW-\d{6,14})"')
# souhlas, bez kterého se značka v základním režimu nespustí
NEEDS = {"analytics": ("analytics_storage",), "marketing": ("ad_storage", "ad_user_data")}
# hodnota, měna a číslo konverze pro Google Ads
VALUES = {"purchase": ("ecommerce.value", "ecommerce.currency", "ecommerce.transaction_id"),
          "other": ("event_params.value", "event_params.currency", "event_id")}


def _t(key, value):
    return {"type": "TEMPLATE", "key": key, "value": value}


def _b(key, value):
    return {"type": "BOOLEAN", "key": key, "value": "true" if value else "false"}


def _table(key, rows):
    return {"type": "LIST", "key": key, "list": [
        {"type": "MAP", "map": [_t("parameter", k), _t("parameterValue", v)]} for k, v in rows]}


class Builder:
    """Skládá containerVersion. ID jsou místní a drží pořadí, takže stejný plán dá stejný soubor."""

    def __init__(self, strict=True):
        self.n, self.strict = 0, strict
        self.folders, self.tags, self.triggers, self.variables = [], [], [], []

    def _id(self):
        self.n += 1
        return str(self.n)

    def folder(self, name):
        self.folders.append({"accountId": "0", "containerId": "0", "folderId": self._id(), "name": name})
        return self.folders[-1]["folderId"]

    def _add(self, where, key, name, kind, folder, **more):
        x = {"accountId": "0", "containerId": "0", key: self._id(), "name": name, "type": kind}
        x.update({k: v for k, v in more.items() if v not in (None, [], "")})
        x["parentFolderId"] = folder
        where.append(x)
        return x

    def data(self, path, folder):
        """Proměnná datové vrstvy, na jméno i cestu jen jednou. Vrací odkaz {{…}}."""
        name = "DLV - " + path
        if not any(v["name"] == name for v in self.variables):
            self._add(self.variables, "variableId", name, "v", folder, parameter=[
                {"type": "INTEGER", "key": "dataLayerVersion", "value": "2"}, _b("setDefaultValue", False), _t("name", path)])
        return "{{%s}}" % name

    def variable(self, name, kind, folder, parameter, notes=None):
        self._add(self.variables, "variableId", name, kind, folder, parameter=parameter, notes=notes)
        return "{{%s}}" % name

    def event(self, name, pattern, folder, filters=None):
        """Spouštěč na událost datové vrstvy: přesné jméno, nebo ukotvený výčet. Nikdy .*, chytil by i příkazy gtag."""
        regex = isinstance(pattern, (list, tuple))
        value = "^(%s)$" % "|".join(pattern) if regex else pattern
        x = self._add(self.triggers, "triggerId", name, "CUSTOM_EVENT", folder, customEventFilter=[
            {"type": "MATCH_REGEX" if regex else "EQUALS", "parameter": [_t("arg0", "{{_event}}"), _t("arg1", value)]}],
            filter=[{"type": "EQUALS", "parameter": [_t("arg0", a), _t("arg1", b)]} for a, b in filters or []])
        return x["triggerId"]

    def tag(self, name, kind, folder, purpose, parameter, fire, block=None, notes=None):
        needs = {"consentStatus": "NEEDED", "consentType": {"type": "LIST", "list": [
            {"type": "TEMPLATE", "value": x} for x in NEEDS[purpose]]}} if self.strict else {"consentStatus": "NOT_NEEDED"}
        self._add(self.tags, "tagId", name, kind, folder, parameter=parameter, firingTriggerId=fire, blockingTriggerId=block,
                  tagFiringOption="ONCE_PER_EVENT", notes=notes,
                  consentSettings=needs, monitoringMetadata={"type": "MAP"})


def events(m):
    """Události, které hlásí prohlížeč, v pořadí plánu. Bez prodeje a formuláře web jejich události nemá."""
    return [k for k, v in m.plan["events"].items() if v["source"] != "server" or k == "purchase"]


def container(m, now=None):
    """Export kontejneru (exportFormatVersion 2) pro měření m."""
    p, s = m.plan, m.settings
    b = Builder(s["consent"]["mode"] == "basic")
    base, ga4 = b.folder("%s - základ" % NAME), b.folder("%s - GA4" % NAME)
    ga4_id = b.data("platforms.ga4", base)

    # Parametry stránky jdou ke každé události; prázdné GTM vynechá. Kromě přepínačů: z prázdného ignore_referrer udělá
    # značka Google false a GA4 ho bere s jakoukoli hodnotou, takže by přestalo rozlišovat zdroje. Do plánu nepatří.
    shared = [(k, b.data("page." + k, base)) for k in p["page"]]
    shared += [("traffic_type", b.data("traffic_type", base)), ("debug_mode", b.data("debug_mode", base))]
    common = b.variable("GA4 - parametry stránky", "gtes", ga4, [_table("eventSettingsTable", shared)],
                        "Typ stránky, skupina obsahu, čistá adresa a interní provoz u každé události.")
    # Návštěvník rozšířil volbu na stránce, která už běží. Nastavení „jednou za načtení stránky“ na to nestačí: značku, kterou
    # napoprvé zastavil chybějící souhlas, má Tag Manager za spuštěnou. V pokročilém režimu značky běží od začátku.
    later = lambda purpose, title: [b.event("Událost - povolené %s" % title, "consent_" + purpose, base)] if b.strict else []      # noqa: E731
    # Bez tohohle Google ukládá _ga na dva roky a s každou návštěvou je prodlouží; zásady webu slibují 13 měsíců od první návštěvy
    life = _table("configSettingsTable", [("cookie_expires", str(395 * 86400)), ("cookie_update", "false")])
    b.tag("Google tag", "googtag", ga4, "analytics", [_t("tagId", ga4_id), life, _t("eventSettingsVariable", common)],
          [INIT] + later("analytics", "měření"), notes="Zobrazení stránky. Souhlas nastavuje web před kontejnerem.")
    google = b.tags[-1]

    names = events(m)
    event_id = [("event_id", b.data("event_id", ga4))]
    base_params = [_t("eventName", "{{Event}}"), _t("measurementIdOverride", ga4_id), _t("eventSettingsVariable", common)]
    sale, other = ([n for n in names if bool(p["events"][n].get("ecommerce")) is kind] for kind in (True, False))
    if sale:
        server = b.event("Výjimka - nákup hlásí server", "purchase", ga4, [(b.data("server_side.ga4", ga4), "true")])
        b.tag("GA4 - prodej", "gaawe", ga4, "analytics", base_params + [
            _b("sendEcommerceData", True), _t("getEcommerceDataFrom", "dataLayer"), _table("eventSettingsTable", event_id)],
            [b.event("Událost - nabídka a prodej", sale, ga4)], [server],
            notes="Události s objektem ecommerce. Novou událost přidá motor do spouštěče.")
    own = sorted({k for n in other for part in (p["events"][n].get("params") or {}).values() for k in part})
    b.tag("GA4 - ostatní", "gaawe", ga4, "analytics", base_params + [
        _b("sendEcommerceData", False), _table("eventSettingsTable", [(k, b.data("event_params." + k, ga4)) for k in own] + event_id)],
        [b.event("Událost - poptávka, kontakt a obsah", other, ga4)],
        notes="Události s parametry v event_params. Novou událost přidá motor do spouštěče.")

    ads = s.get("google_ads")
    if ads:
        f = b.folder("%s - Google Ads" % NAME)
        ads_id = b.data("platforms.google_ads", base)
        person = b.variable("Google Ads - otisk kontaktu", "awec", f, [_t("mode", "CODE"), _t("dataSource", b.data("user_data", f))],
                            "Rozšířené konverze: SHA-256 e-mailu a telefonu, který do datové vrstvy dá web jen se souhlasem.")
        clean = _table("configSettingsTable", [(k, b.data("page." + k, base)) for k in ("page_location", "page_referrer")])
        b.tag("Google Ads - Google tag", "googtag", f, "marketing", [_t("tagId", ads_id), clean], [INIT] + later("marketing", "reklamy"),
              notes="Remarketing a uložení gclid. Bez souhlasu s reklamou se neuloží nic. Adresa stránky je bez čísla objednávky a kontaktů.")
        for name, label in sorted(ads["labels"].items()):
            title = {"purchase": "nákup", "generate_lead": "poptávka", "contact_click": "kontakt"}[name]
            paths = VALUES["purchase" if name == "purchase" else "other"]
            value, currency, order = (b.data(k, ga4) for k in paths)
            b.tag("Google Ads - %s" % title, "awct", f, "marketing", [
                _t("conversionId", re.sub(r"^AW-", "", ads["id"])), _t("conversionLabel", label), _t("conversionValue", value),
                _t("currencyCode", currency), _t("orderId", order), _b("enableConversionLinker", True),
                _b("enableEnhancedConversion", True), _t("cssProvidedEnhancedConversionValue", person), _b("rdp", False)],
                [b.event("Událost - %s" % name, name, f)])

    parts = json.dumps([b.tags, b.triggers, b.variables], ensure_ascii=False, sort_keys=True).encode("utf-8")
    mark = b.event("Kontejner - otisk (nikdy nenastane)", "khoder-cms:%d-%s" % (p["version"], hashlib.sha1(parts).hexdigest()[:8]), base)
    google["blockingTriggerId"] = [mark]
    t = time.strftime("%Y-%m-%d %H:%M:%S", now or time.gmtime())
    return {"exportFormatVersion": 2, "exportTime": t, "containerVersion": {
        "accountId": "0", "containerId": "0", "containerVersionId": "0", "name": "%s, plán %d" % (NAME, p["version"]),
        "container": {"accountId": "0", "containerId": "0", "name": m.host, "publicId": s.get("container", ""), "usageContext": ["WEB"]},
        "tag": b.tags, "trigger": b.triggers, "variable": b.variables, "folder": b.folders,
        "builtInVariable": [{"accountId": "0", "containerId": "0", "type": k, "name": n} for k, n in
                            (("EVENT", "Event"), ("PAGE_URL", "Page URL"), ("PAGE_HOSTNAME", "Page Hostname"), ("PAGE_PATH", "Page Path"))]}}


def fingerprint(m):
    """Otisk kontejneru, který patří k dnešnímu nastavení webu: „<verze plánu>-<8 znaků>“."""
    x = next(t for t in container(m)["containerVersion"]["trigger"] if MARK_RE.search(str(t)))
    return "-".join(MARK_RE.search(str(x)).groups())


def published(m, js):
    """Co je v publikovaném kontejneru (js = text veřejného gtm.js) proti nastavení webu: {state, version, others}.
    ok = týž kontejner, old = z tohoto webu, ale starší než nastavení, foreign = bez jeho značek. others = cizí značky: ID napsaná
    natvrdo a konverze Google Ads, které nastavení webu nezná. Měří-li totéž co web, počítá se dvakrát. Patří mezi ně
    i značka konverze, kterou správce na webu zrušil: import ji v kontejneru nechá."""
    found, number = MARK_RE.search(js), re.search(r'"version":"(\d+)"', js)
    state = "foreign" if not found else "ok" if "-".join(found.groups()) == fingerprint(m) else "old"
    ads = m.settings.get("google_ads") if found else None
    ours = ["%s/%s" % (ads["id"], x) for x in ads["labels"].values()] if ads else []
    others = set(FOREIGN_RE.findall(js))
    for x in _conversions(js):
        if x in ours:
            ours.remove(x)                       # druhá značka s týmž štítkem už naše není
        else:
            others.add(x)
    return {"state": state, "version": number.group(1) if number else None, "others": sorted(others)}


def _conversions(js):
    """["AW-…/štítek"] konverzních značek Google Ads v publikovaném kontejneru. Hodnotu, kterou značka bere z proměnné, jde
    zvenku přečíst jen u konstanty, u jiné zbývá říct, že tam taková značka je."""
    try:
        at = js.find('"macros":[')
        macros = json.JSONDecoder().raw_decode(js, at + len('"macros":'))[0] if at >= 0 else []
        out = []
        for tag in _parts(js, "awct"):
            got = []
            for v in (tag.get("vtp_conversionId"), tag.get("vtp_conversionLabel")):
                if isinstance(v, list) and v[:1] == ["macro"]:
                    v = macros[v[1]].get("vtp_value") if macros[v[1]].get("function") == "__c" else None
                got.append(str(v) if isinstance(v, (str, int)) else "")
            known = re.fullmatch(r"(?:AW-)?(\d+)", got[0])
            out.append("AW-%s/%s" % (known.group(1), got[1]) if known and got[1] else "Google Ads s ID z proměnné")
        return out
    except (ValueError, LookupError, TypeError, AttributeError):
        return []                                # Google tvar souboru nepopisuje, panel pak o konverzích nic netvrdí


# ── co se nastavuje v GA4 a v Google Ads ──
def ga4_steps(m, names):
    """Co nastavit v GA4, aby plán seděl; kontejner to nastavit neumí. names = události, které web opravdu má: dimenze
    navíc by v GA4 jen zabíraly místo. [{key, title, items: [[co, k čemu, klíč do google_checks]]}], klíč jen u kroku,
    který jde zvenku ověřit."""
    p, events = m.plan, {k: v for k, v in m.plan["events"].items() if k in names}
    rules = [v.get(part) or {} for v in events.values() for part in ("params", "ecommerce")]
    used = {k for r in rules for part in r.values() for k in part}
    dims = lambda part: [[k, v["label"]] for k, v in part.items() if v.get("dimension")]        # noqa: E731
    steps = [
        ("bigquery", "Propojení s BigQuery", [["denní export, umístění EU", "zapnout hned první den, starší data Google zpětně nedodá a umístění nejde změnit"],
                                              ["projekt s fakturací", "bez ní BigQuery tabulky po 60 dnech smaže"],
                                              ["platnost tabulek 14 měsíců", "stejná lhůta jako v GA4, déle nechat jen součty bez čísla prohlížeče"]]),
        ("event_dimensions", "Vlastní dimenze, rozsah událost", dims(p["page"]) + dims({k: v for k, v in p["params"].items() if k in used})),
        ("item_dimensions", "Vlastní dimenze, rozsah položka", dims(p["item"]) if "items" in used else []),
        ("key_events", "Klíčové události", [[k, "počítat jednou za událost", "key_events." + k] for k, v in events.items() if v.get("key_event")]),
        ("retention", "Uchování údajů", [["události", "14 měsíců"], ["uživatelé", "14 měsíců"]]),
        ("enhanced", "Rozšířené měření ve streamu", [["Změny stránky podle historie", "vypnout, menu a galerie by se počítaly jako zobrazení", "history"],
                                                     ["Interakce s formuláři", "vypnout, poptávku hlásí web až po přijetí serverem", "forms"]]),
        ("user_data", "Automatická detekce údajů uživatele", [["Stream, Nastavení značky", "vypnout, web posílá údaje sám a jen se souhlasem", "auto_data"]]),
        ("internal", "Filtry údajů", [["interní provoz, traffic_type = internal", "stav Aktivní"],
                                      ["provoz vývojářů, debug_mode = true", "stav Aktivní, zkoušky zůstanou vidět v DebugView"],
                                      ["vlastní prohlížeče", "v každém jednou otevřít %s/?mereni=interni, jeho návštěvy se pak do přehledů nepočítají" % m.url]]),
        ("funnel", "Cesta k nákupu", [["otevřený trychtýř", "web nemá košík, uzavřený by skončil u add_to_cart"]] if "purchase" in events else [])]
    return [{"key": k, "title": t, "items": i} for k, t, i in steps if i]


ADS = {"purchase": ("Nákup", "primární akce, počítat každou, hodnota se u každé konverze liší"),
       "generate_lead": ("Poptávka", "primární akce, počítat jednu, "),
       "contact_click": ("Klik na kontakt", "sekundární akce bez hodnoty, klik ještě není hovor ani zpráva")}
# prázdnou hodnotu pošle šablona Tag Manageru jako nulu, výchozí hodnotu nastavenou v Google Ads by tím přebila
LEAD_VALUE = {True: "hodnota se u každé konverze liší", False: "u každé konverze stejná hodnota, nebo žádná"}


def ads_steps(m):
    """Co nastavit v Google Ads, týž tvar jako ga4_steps. [] = web konverze do reklam nehlásí."""
    ads = m.settings.get("google_ads")
    if not ads:
        return []
    actions = [[ADS[k][0], ADS[k][1] + (LEAD_VALUE["lead_value" in m.settings] if k == "generate_lead" else "")] for k in ADS if k in ads["labels"]]
    if {"purchase", "generate_lead"} & set(ads["labels"]):
        actions.append(["Dosavadní konverze téhož", "import z GA4 nebo starší značku přepnout na sekundární, jinak se nákup nebo poptávka započítá dvakrát"])
    steps = [
        ("ads_actions", "Konverzní akce", actions),
        ("ads_enhanced", "Rozšířené konverze", [["celý účet", "zapnout a odsouhlasit podmínky, reklamy pak poznají i objednávky, u kterých chybí cookie; "
                                                              "nabídne-li účet výběr způsobu, zvolit Google Tag Manager", "ads_enhanced"]]),
        ("ads_tag", "Nastavení značky Google", [["Automatická detekce údajů", "vypnout, Google by si e-mail bral z formuláře sám, ještě před odesláním", "ads_auto_data"],
                                                ["Interakce s formuláři", "vypnout, poptávku hlásí web až po přijetí serverem", "ads_forms"]]),
        ("ads_tagging", "Automatické označování", [["celý účet", "zapnout, bez čísla prokliku se konverze reklamě nepřipíše"]])]
    return [{"key": k, "title": t, "items": i} for k, t, i in steps if i]


def _parts(js, name):
    """Nastavení jednoho druhu ve veřejné knihovně Google."""
    read = json.JSONDecoder().raw_decode
    return [read(js, x.start())[0] for x in re.finditer(r'\{"function":"__%s"' % name, js)]


def google_state(js):
    """Co o nastavení účtu prozradí veřejná knihovna gtag/js?id=G-… nebo AW-…: {known, key_events, history, forms, auto_data,
    enhanced}. known = False je ID, které Google nezná: i na překlep vrátí knihovnu, jen v ní žádné ID není. None = knihovna
    vypadá jinak, než čekáme. Google její tvar nepopisuje, panel pak o nastavení raději nic netvrdí."""
    on = lambda x, *keys: all(x.get("vtp_" + k) is True for k in keys)                           # noqa: E731
    try:
        ids = [x.get("vtp_trackingId") or x["vtp_destinationId"] for x in _parts(js, "gct") or _parts(js, "dest_aw")]
        if not ids:
            return None
        rules = [y[2] for x in _parts(js, "ccd_conversion_marking") for y in x["vtp_conversionRules"][1:]]
        accept, detect = _parts(js, "ccd_add_1p_data"), _parts(js, "ogt_1p_data_v2")
        return {"known": all(isinstance(x, str) for x in ids),
                "key_events": [x["args"][0]["stringValue"] for x in map(json.loads, rules) if x.get("type") == 5],
                "history": any(on(x, "historyEvents") for x in _parts(js, "ccd_em_page_view")), "forms": bool(_parts(js, "ccd_em_form")),
                "enhanced": any(on(x, "acceptUserData", "acceptCode") for x in accept),
                "auto_data": any(on(x, "acceptAutomatic") for x in accept) and any(
                    on(x, "isEnabled", "isAutoEnabled") and any(on(x, "auto%sEnabled" % k) for k in ("Email", "Phone", "Address")) for x in detect)}
    except (ValueError, LookupError, TypeError, AttributeError):
        return None


def google_checks(m, libraries):
    """libraries = {platforma: text veřejné knihovny}. {checks: {klíč kroku: hotovo}, unknown: [platforma, jejíž ID Google nezná]}"""
    state = {k: google_state(js) for k, js in libraries.items() if js}
    ok = {k: x for k, x in state.items() if x and x["known"]}
    out = {}
    if "ga4" in ok:
        x = ok["ga4"]
        out.update({"key_events." + k: k in x["key_events"] for k, v in m.plan["events"].items() if v.get("key_event")})
        out.update({k: not x[k] for k in ("history", "forms", "auto_data")})
    if "google_ads" in ok:
        x = ok["google_ads"]
        out.update({"ads_enhanced": x["enhanced"], "ads_auto_data": not x["auto_data"], "ads_forms": not x["forms"]})
    return {"checks": out, "unknown": sorted(k for k, x in state.items() if x and not x["known"])}


def ga4_setup(m, names):
    """ga4_steps a ads_steps jako text pro toho, kdo účty nastavuje."""
    out = []
    for head, steps in (("GA4 %s" % m.settings.get("ga4", "(chybí ID)"), ga4_steps(m, names)),
                        ("Google Ads %s" % (m.settings.get("google_ads") or {}).get("id"), ads_steps(m))):
        if steps:
            out += ["", "%s, nastavení k plánu %d" % (head, m.plan["version"])]
        for s in steps:
            out += ["", s["title"]] + ["  %-30s %s" % tuple(x[:2]) for x in s["items"]]
    return "\n".join(out[1:])


# ── kontrola souboru ──
def lint(doc):
    """[co by v importu selhalo]: odkazy na neexistující spouštěče, proměnné a složky, dvojí jména, volný výraz."""
    v = doc["containerVersion"]
    out, builtin = [], {x["name"] for x in v["builtInVariable"]} | {"_event"}
    for kind in ("tag", "trigger", "variable", "folder"):
        names = [x["name"] for x in v[kind]]
        out += ["dvakrát %s %s" % (kind, n) for n in sorted({n for n in names if names.count(n) > 1})]
    triggers = {x["triggerId"] for x in v["trigger"]} | {INIT, ALL_PAGES}
    folders = {x["folderId"] for x in v["folder"]}
    known = {x["name"] for x in v["variable"]} | builtin
    for x in v["tag"] + v["trigger"] + v["variable"]:
        out += ["%s: spouštěč %s neexistuje" % (x["name"], t) for t in x.get("firingTriggerId", []) + x.get("blockingTriggerId", []) if t not in triggers]
        out += ["%s: složka %s neexistuje" % (x["name"], x["parentFolderId"])] if x["parentFolderId"] not in folders else []
        out += ["%s: proměnná %s neexistuje" % (x["name"], n) for n in _refs(x) if n not in known]
    out += ["%s: volný výraz .*" % x["name"] for x in v["trigger"] if ".*" in str(x)]
    used = {n for x in v["tag"] + v["trigger"] + v["variable"] for n in _refs(x)}
    return out + ["%s se nikde nepoužívá" % x["name"] for x in v["variable"] if x["name"] not in used]


def _refs(x):
    if isinstance(x, dict):
        return [n for v in x.values() for n in _refs(v)]
    if isinstance(x, list):
        return [n for v in x for n in _refs(v)]
    return re.findall(r"\{\{([^}]+)\}\}", x) if isinstance(x, str) else []
