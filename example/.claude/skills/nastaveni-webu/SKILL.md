---
name: nastaveni-webu
description: Vlastní web z ukázkového webu Khoder CMS a jeho nastavení – požadavky (Python 3.12+), adresa webu a cms.toml, údaje firmy v content/site.json, adaptér build/cms_adapter.py (TITLE_SUFFIX, panel SEO, menu), deploy z gitu do složky, přes rsync nebo sftp, editor lokálně i jako služba na serveru, prodej kusů (Stripe, Zásilkovna, doprava), poptávky z formuláře a měření (Google Tag Manager, Google Analytics, Google Ads, lišta souhlasu) nebo jejich odebrání. Použij při zakládání webu z ukázky, změně domény, názvu webu nebo struktury hlavičky a při nastavení či ladění deploye, editoru, prodeje, poptávek a měření.
---

# Nastavení webu s Khoder CMS

Postup od ukázky k vlastnímu webu. Po každém kroku musí `python build/build.py` skončit `BUILD OK`.

## Požadavky

- **Python 3.12 nebo novější**, jen standardní knihovna, nic se neinstaluje. Ověření: `python --version`
  (na Linuxu a macOS `python3 --version`). Na 3.11 motor nepřečte části f-stringů (PEP 701), proto
  Debian 12 nestačí, Debian 13 nebo Ubuntu 24.04 ano. Samotný `cms/deploy.py` jede i na 3.11.
- git a repo webu na GitHubu, GitLabu nebo jiném gitovém serveru: deploy nasazuje commit z `origin`.
- Pro deploy na server klient `rsync` nebo `sftp` se ssh klíčem. Windows má `sftp` v OpenSSH, `rsync`
  ne (použijte sftp nebo WSL).

## 1. Repo z ukázky

1. Obsah složky ukázky zkopírujte do kořene repa webu i se skrytými soubory (`.claude/`,
   `.gitattributes`, `.gitignore`) a commitněte. Větev webu je `main` (`[deploy] branch` v `cms.toml`,
   deploy nasazuje jen commit z `origin/main`). Klon prázdného repa může mít jinou výchozí větev,
   proto po prvním commitu `git branch -M main` a `git push -u origin main`.
2. Motor převezměte do složky `cms/` z vydané verze (`git subtree add` chce aspoň jeden commit):
   ```
   git subtree add --prefix=cms https://github.com/khoderTomas/khoder-cms.git v0.8.1 --squash
   ```
   Ve webu se `cms/` neupravuje. Novou verzi stáhne `git subtree pull` podle `cms/UPGRADING.md`.
3. `python build/build.py` a `python cms/coverage.py` musí projít ještě před první změnou. Od teď
   se každá změna dá vrátit.
4. Obsah `content/mereni.json` nahraďte prázdným objektem `{}` a pusťte build. Identifikátory v ukázce jsou
   smyšlené. S prázdným nastavením web neměří a lištu souhlasu neukazuje, dokud správce nevyplní vlastní (oddíl Měření).

## 2. Adresa webu

1. V `cms.toml` nastavte `[deploy] site` na adresu webu bez lomítka na konci, třeba
   `https://www.mojedilna.cz`.
2. Starou adresu `https://www.example.com` nahraďte novou ve `www/*.html` (canonical, `og:url`,
   `@id` a `url` v JSON-LD), v `content/site.json` a ve `www/robots.txt`.
3. `python build/build.py` a `python build/sitemap.py`. Kontrola ohlásí každý canonical, který na
   adresu nesedí.
4. `[editor] color` je barva webu, ze které editor skládá svůj vzhled. Dejte tam hlavní barvu nového webu jako
   `#rrggbb`. Ikonu a barvu kolekce určují `icon` a `color` v `[collections.<klíč>]` (`cms/README.md`, Rám editoru).

## 3. Údaje firmy

`content/site.json`, objekt `business` (schema.org `LocalBusiness`):

- `name`, `description`, `url`, `address` (`streetAddress`, `addressLocality`, `postalCode`,
  `addressCountry`), `openingHours` ve formátu schema.org (`Mo-Fr 07:00-16:00`) a `knowsAbout` (témata).
- `telephone` bez mezer s předvolbou (`+420123456789`), na stránce ho build ukáže s mezerami.
- `email`.
- `pages` přepisuje údaje pro jednotlivé stránky: `{"kontakt": {"description": "…"}}`.

Build údaje doplní do JSON-LD a do prvků s `data-site`. Název, popis, ulici a město pak správce mění
v panelu SEO (oddíl O vás), kontakty, PSČ a otevírací dobu mění Claude Code tady.

Web pro jinou entitu než firmu (osobní web, `Person`): `ENTITY_KEY` a `ENTITY_TYPE` v `build/web.py`,
stejný klíč v `content/site.json` a pole v `Rules.entity` v adaptéru.

## 4. Adaptér: build/cms_adapter.py

Adaptér říká editoru, co o webu neví sám. Na novém webu se mění:

- **`TITLE_SUFFIX`**: regulární výraz konce title s názvem webu, třeba
  `r"\s+\|\s+Moje dílna\s*$"`. Editor podle něj odvozuje `og:title` (title bez názvu webu).
- **`LD_ALLOW` a `LD_TYPES`**: texty JSON-LD, které smí správce měnit v panelu SEO
  (`(@type, klíč): popisek`), a názvy skupin podle `@type`. Co v seznamu není, je v panelu zamčené.
- **`Rules.menu`**: selektory menu na telefonu (`toggle` tlačítko, `nav` navigace, `open` třída
  otevřeného menu, `narrow` šířka okna v px, do které je navigace za tlačítkem, stejná jako v
  `@media (max-width: …)` ve `www/assets/style.css`) a `frame`, prvky, podle kterých editor kreslí rám
  hlavičky a patičky. Při změně tříd v `content/partials/` nebo CSS změňte i tady.
- **`Rules.entity`**: které údaje firmy ukazuje panel SEO, `text` k úpravě, `contacts` jen ke čtení.
- **`Rules.lock_classes`, `Rules.lock_ids`**: prvky, které správce měnit nemá, s důvodem
  (`{"cenik": "Ceník plní build z content/cenik.json."}`). Výchozí ukázka žádné nemá.

Třída `Site` (build v paměti, kontrola, šablony) se na běžném webu nemění. Pouští `build/web.py`,
takže editor i `build/build.py` stavějí stejně.

## 5. Deploy

`cms/deploy.py` nasadí složku `www/` z commitu na `origin/main` do cíle z `[deploy.target]`
v `cms.toml`:

- nasazuje obsah commitu, ne pracovní složku: necommitnutá ani nepushnutá změna se nenasadí;
- zapisuje jen změněné soubory a nic nemaže (starý soubor na serveru smažte ručně);
- odmítne HTML mimo `content/pages.json`, PHP mimo `[deploy] php` a skryté soubory mimo
  `[deploy] dotfiles` (třeba `dotfiles = [".htaccess"]`);
- odkazům na CSS a JS přidá `?v=<otisk obsahu>`, prohlížeč tak po změně nevezme starou verzi.

Cíle:

```toml
[deploy.target]
kind = "local"                          # repo je na serveru webu
path = "/var/www/mojedilna"

[deploy.target]
kind = "rsync"
dest = "web@server.cz:/var/www/mojedilna"
ssh = "ssh -p 22"                       # volitelné: port, klíč

[deploy.target]
kind = "sftp"                           # hosting bez shellu
host = "web@server.cz"
path = "/www/mojedilna"
args = ["-P", "22"]                     # volitelné argumenty sftp
```

Postup:

```
git push origin main
python cms/deploy.py deploy --dry-run                 # co by se nasadilo, nic nezapíše
python cms/deploy.py deploy                           # nasazení, končí řádkem OK: Deployed version …
python cms/deploy.py status                           # co je nasazené a kolik commitů čeká
python cms/deploy.py deploy --target-path ./zkouska   # zkušební kopie do existující složky
```

Cílová složka musí existovat. Stav posledního deploye je v `~/.local/state/cms/deploy-<host>.json`
(jinde přes `--state`), podle něj sftp pozná změněné soubory a deploy kontroluje, že commit navazuje
na nasazený. Starší commit nasadí jen `--rollback`.

Volitelně `[deploy.indexnow]` pošle vyhledávačům změněné adresy ze sitemapy: `key_file` je soubor
s klíčem IndexNow ve `www/` (výchozí `indexnow-key.txt`), `sitemap` cesta sitemapy ve `www/`.

## 6. Editor

- **Lokálně:** `python cms/editor.py` z kořene repa, http://127.0.0.1:8765 bez přihlášení. Publikovat
  udělá build, commit a push s gitem toho, kdo editor pustil, a commit nasadí. S
  `deploy = "direct"` v sekci `[publish]` ho nasadí `cms/deploy.py` rovnou na `[deploy.target]`.
  Má-li web editor na serveru, patří do `cms.toml` `[editor] local_publish = false` a `publish_url`
  s jeho adresou, lokální editor pak nepublikuje.
- **Na serveru:** služba s přihlášením, HTTPS, deploy key se zápisem a nasazením přes `cms-deploy`.
  Postup krok za krokem je v `cms/INSTALACE.md`, soubory služby a proxy v `cms/install/`.

## 7. Prodej

Kus K mání s cenou jde na webu koupit. Jak to funguje, popisuje `cms/README.md` v oddílu Prodej.

1. **Údaje prodejce** v `content/site.json`: v `business` `name`, `legalName` (jméno a příjmení nebo firma),
   `taxID` (IČO), adresa, e-mail a telefon, v `prodejce` `zapis` zápis v rejstříku. Zákazník je dostane
   v potvrzení objednávky.
2. **Doprava** v `content/doprava.json`: název, způsob, cena a nejvyšší hmotnost. Později ji mění správce
   v přehledu Objednávky.
3. **`[shop]` v `cms.toml`.** Všechny klíče popisuje hlavička `cms/shop.py`. Plátce DPH přidá `vat = 21`
   a do `business` `vatID` (DIČ), ceny jsou pak s daní.
4. **Texty.** Obchodní podmínky (`www/obchodni-podminky.html`), odstoupení a zásady ochrany osobních údajů
   jsou vzor pro neplátce, který posílá Zásilkovnou a platby bere přes Stripe. Upravte je podle skutečnosti
   a nechte zkontrolovat.
5. **Zkouška u sebe:** `python cms/tests/shop_world.py --root .` (PHP 8.3+), nákup projděte až po přehled
   objednávek.
6. **Server:** PHP, klíče Stripe a Zásilkovny, pošta a zkušební platba podle `cms/INSTALACE.md` § 6. Klíče
   a hesla nepatří do repa.

**Web bez prodeje.** Odeberte:

- z `cms.toml` sekce `[shop]` a `[collections.doprava]`, cesty `prodej/` v `[deploy] php` a pole `cena`, `hmotnost`
  a `balik` u kolekce;
- `content/doprava.json`, složku `www/prodej/` a stránky `objednavka`, `objednavka-prijata`,
  `obchodni-podminky` a `odstoupeni-od-smlouvy` i s řádky v `content/pages.json`;
- oba odkazy v `content/partials/footer.html`, nákup v `www/ochrana-osobnich-udaju.html` a `prodejce`
  v `content/site.json`.

Kód v `build/` nechte, bez `[shop]` nic nedělá. Pak `python build/build.py` a `python build/sitemap.py`.

## 8. Poptávky

Formulář na stránce Kontakt ukládá poptávky na server a správce je vyřizuje v editoru. Jak to funguje, popisuje
`cms/README.md` v oddílu Poptávky.

1. **`[inquiries]` v `cms.toml`:** pole formuláře, kotva a za kolik měsíců se poptávka smaže. Klíče popisuje
   hlavička `cms/inquiries.py`. Pole ve formuláři (`name`) a v `cms.toml` (`key`) musí sedět, jiné server zahodí.
2. **Texty** formuláře a hlášek jsou ve `www/kontakt.html`, skript `www/assets/poptavka.js` je jen ukazuje.
   Lhůtu mazání slibuje i `www/ochrana-osobnich-udaju.html`, změňte ji na obou místech.
3. **Zkouška u sebe:** `python cms/tests/shop_world.py --root .` (PHP 8.3+), poptávku pošlete z webu a vyřiďte
   v editoru.
4. **Server:** nastavení, pošta a cron podle `cms/INSTALACE.md` § 7. Heslo k poště nepatří do repa.

**Web bez poptávek.** Odeberte sekci `[inquiries]` a cesty `poptavky/` v `[deploy] php` v `cms.toml`, složku
`www/poptavky/`, `www/assets/poptavka.js` a ve `www/kontakt.html` formulář i řádek s tím skriptem. Sekci s kotvou
`#poptavka` nechte, vede na ni hlavička a další stránky. Odkaz ze stránek kusů (`ask` v `build/kusy.py`) nasměrujte
na `/kontakt` a z Ochrany osobních údajů smažte větu o formuláři. Pak `python build/build.py`.

## 9. Měření

Web vypisuje datovou vrstvu, zeptá se na souhlas a události předá Google Tag Manageru. Identifikátory vyplní správce
v panelu Měření. Jak to funguje, popisuje `cms/README.md` v oddílu Měření.

1. **Typy stránek:** `PAGE_TYPES` v `build/web.py` říká, co stránka je a do které skupiny v přehledech patří, třeba
   `"cenik": ("content", "Ceník")`. Možné typy vyjmenovává `page_type` v `cms/measurement/plan.json`. Stránka bez řádku
   je `content` ve skupině Ostatní.
2. **Texty.** Lišta je v `content/partials/consent.html`, oddíl Cookies a měření ve `www/ochrana-osobnich-udaju.html`.
   Upravte je podle webu a nechte zkontrolovat. Odstavce s `data-mereni-for` přepíná build podle toho, co web opravdu
   měří, proto atributy nechte.
3. **Co má web navíc.** Vlastní událost popište v souboru, na který ukazuje `events` v sekci `[measurement]`, a ze skriptu
   webu ji pošlete přes `window.mereni.event()`. Tvar popisuje hlavička `cms/measurement.py`. Cizí doménu, ze které
   stránka načítá i bez souhlasu (písmo, obrázky), přidejte do `allowed`.
4. **Zkouška u sebe:** `python cms/tests/shop_world.py --root .` (PHP 8.3+), web otevřete s `?mereni=ladeni` za adresou
   a projděte ho. Panel u každé události ukáže, co na ní nesedí. Stránky proti plánu zkontroluje
   `python cms/measurement.py kontrola`.
5. **Server a účty Google** podle `cms/INSTALACE.md` § 8. Evidenci na serveru založte dřív, než správce vyplní
   identifikátory: od té chvíle web ukazuje lištu a rozhodnutí návštěvníků potřebuje kam zapsat.

**Web bez měření.** Nechte v `content/mereni.json` prázdný objekt `{}`, lišta, odkaz v patičce, měřicí kód i oddíl v Ochraně
osobních údajů se neukážou. Chcete-li měření odebrat úplně, nejdřív s prázdným nastavením pusťte build, ten bloky měření ze
stránek smaže. Potom odeberte:

- z `cms.toml` sekci `[measurement]` a cesty `mereni/` v `[deploy] php`, dál `content/mereni.json` a složku `www/mereni/`;
- lištu: `content/partials/consent.html`, `consent` v `PARTIALS` v `build/web.py`, značky `PARTIAL:consent` ve stránkách
  a v `build/kusy.py`;
- tlačítko Nastavení cookies v `content/partials/footer.html` a oddíl Cookies a měření ve `www/ochrana-osobnich-udaju.html`.

Atribut `data-mereni-form` na formuláři a kód v `build/` nechte, bez `[measurement]` nic nedělají. Pak
`python build/build.py`.
