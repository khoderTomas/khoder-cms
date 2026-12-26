# Převzetí a aktualizace

V repu webu je motor složka `cms/`, převzatá z vydané verze jako `git subtree`. Ve webu se `cms/`
neupravuje, další aktualizace by takovou úpravu přepsala. Co je specifické pro web, patří do adaptéru
(`[editor] adapter` v `cms.toml`) a do buildu webu. Chybu motoru nahlaste v repu Khoder CMS.

Příkazy se pouštějí z kořene repa webu s čistým pracovním stromem. Tag se píše celým jménem.

## První převzetí

```
git subtree add --prefix=cms https://github.com/khoderTomas/khoder-cms.git v0.9.0 --squash
```

Web podle ukázky pak nastaví skill `nastaveni-webu` (`example/.claude/skills/`).

## Aktualizace na novou verzi

1. Vaše verze je první nadpis v `cms/CHANGELOG.md`. Přečtěte si v `CHANGELOG.md` nové verze a níž
   v tomhle souboru jejich oddíly.
2. Stáhněte novou verzi:
   ```
   git subtree pull --prefix=cms https://github.com/khoderTomas/khoder-cms.git v0.9.0 --squash
   ```
3. Upravte adaptér podle oddílů verzí. Pak musí projít `python build/build.py` (končí `BUILD OK`)
   a `python cms/coverage.py`.
4. Commit a push do `main`. Editor na serveru si novou verzi stáhne sám a restartuje se. Změnil-li se
   `cms/bin/cms-deploy`, zkopírujte ho na server ručně (`INSTALACE.md` § Provoz).

## Rozhraní adaptéru

Adaptér uvádí ve třídě `Site` číslo rozhraní motoru, pro které je napsaný:

```python
class Site(CA.Site):
    rules = Rules()
    contract = 1
```

Editor a `coverage.py` ho při startu porovnají s číslem motoru (`CONTRACT` v `cms/adapter.py`).
Když nesedí, skončí chybou „Adaptér … je napsaný pro rozhraní …“. Upravte adaptér podle oddílů
verzí níž a teprve potom číslo zvyšte. Číslo bez úpravy adaptéru nepřepisujte, kontrola by pak nic
nechránila.

## 0.9.0

Rozhraní 1 beze změny, adaptér ani `cms.toml` se neupravují. Kdo přechází z verze 0.7.0 nebo starší, postupuje podle oddílů
0.8.0 a 0.8.2.

Připojení Claude a ChatGPT je po aktualizaci vypnuté a editor funguje jako dřív. Zapíná ho `CMS_MCP=1` ve službě editoru,
postup je v `INSTALACE.md` § 9. Vhost nginx, který si `/.well-known` nechává pro certifikáty, potřebuje i jeho řádky.
Hostitele editoru s vlastním serverem (`app.Web` bez `editor.py`) se změna netýká.

Web s prodejem, poptávkami nebo měřením i tady po aktualizaci pustí `python build/build.py`, commit a plný deploy,
`web.php` modulů nese verzi motoru.

## 0.8.3

Rozhraní 1 beze změny, adaptér ani `cms.toml` se neupravují. Kdo přechází z verze 0.7.0 nebo starší, vezme rovnou `v0.8.3`
a postupuje podle oddílů 0.8.0 a 0.8.2.

Web s měřením po aktualizaci pustí `python build/build.py`, commit a plný deploy, Publikovat z editoru skripty ani PHP
nenasadí. Web s prodejem nebo poptávkami taky, `web.php` modulů nese verzi motoru.

Rozhodnutí, která už v přehledu jsou, se zpětně nepřepočítají: evidence u nich neví, od koho přišla. Když v ní máte
z prvních dnů hlavně vlastní zkoušky, smažte jejich dny v tabulce `days` evidence měření (soubor `database` v nastavení na
serveru), doklady v tabulce `consents` nechte.

## 0.8.2

Rozhraní 1 beze změny, adaptér se neupravuje. Kdo přechází z verze 0.7.0 nebo starší, postupuje podle oddílu 0.8.0.

Barvy má editor na každém webu stejné. `[editor] color` a `color` v `[collections.<klíč>]` motor nečte, oba klíče
z `cms.toml` smažte. Zapomenutý klíč ničemu nevadí.

Web s prodejem, poptávkami nebo měřením i tady po aktualizaci pustí `python build/build.py`, commit a plný deploy,
`web.php` modulů nese verzi motoru.

## 0.8.1

Rozhraní 1 beze změny, adaptér ani `cms.toml` se neupravují. Web s prodejem, poptávkami nebo měřením i tady po aktualizaci
pustí `python build/build.py`, commit a plný deploy.

## 0.8.0

Rozhraní 1 beze změny, adaptér se neupravuje. Po `git subtree pull` má editor novou podobu hned a kolekce dostanou
ikonu podle pořadí.

**Web s prodejem, poptávkami nebo měřením** musí po aktualizaci pustit `python build/build.py`, commit a plný deploy:
`web.php` modulů nese verzi motoru a kontrola buildu by hlásila starou kopii. Nastavení na serveru se nemění.

Co nastavit v `cms.toml`, vzor je `cms/example/cms.toml` a popis README § Rám editoru:

1. **Ikona kolekce:** `icon` v `[collections.<klíč>]`, nepovinná.
2. **Místa na stránce:** `mark = "data-kus"` a stejný atribut v generátoru (`example/build/kusy.py`). Na stránce položky
   nese klíč pole nebo `fotky`, na kartě ve výpisu id položky. Po úpravě generátoru pusťte build, commit a plný deploy.

**Styl editačního pohledu** (`[editor] css`): na počítači leží štítky a rámy editoru v `#keRoot`, ne přímo v `<body>`.
Pravidlo `body > .ke-region` proto přepište na `body .ke-region`. Stránka tam začíná hned pod adresou, `--ke-top` je 0.

**Kdo hostí editor ve vlastním serveru** (`app.Web`):

- `host.page()` se nemění. Obsah stránky začíná řádkem částí webu a nese si styly i ikony, které hostitel nemá. Kopii
  tříd `w-*` ve vlastním CSS smažte, styl seznamu stránek je v `static/pages.css`.
- Náhled se otevírá v `<iframe>` uvnitř editoru. Hlavičku `X-Frame-Options` proto posílejte `SAMEORIGIN`, ne `DENY`,
  a `Content-Security-Policy` nechte tu, kterou vrátí `Web.handle()`.
- Když na stránku v tomhle rámu nedorazí přihlášení (`Sec-Fetch-Dest: iframe`), pošlete místo přesměrování odpověď
  `app.frame_login()`. Náhled běží v sandboxu, a když web přejde na další stránku skriptem, prohlížeč cookie nepošle.
- Statika má v adrese otisk obsahu (`_admin/editor.js?v=…`). Testy, které porovnávají celou značku `<script>`, upravte.
  Odpověď na adresu s `v` jde uložit do cache natrvalo.
- Úprava stránky, která v editoru není (`?e=1`, `?src=1`), vrací `303` na výpis její kolekce nebo na seznam stránek, dosud
  `404`. Hlavičku `Location` z `Web.handle()` proto předejte prohlížeči.

Po nasazení ověřte na telefonu: spodní lišta přepíná mezi částmi webu, stránka pod otevřeným panelem stojí a položka
kolekce má záložky Formulář a Na stránce.

## 0.7.0

Rozhraní 1 beze změny. Web, který neměří, se neupravuje: stačí `git subtree pull` na `v0.7.0`. Kdo hostí editor ve
vlastním serveru (`app.Web`), nemusí nic, nový parametr `measure` je nepovinný.

**Web s prodejem nebo poptávkami** musí po aktualizaci pustit `python build/build.py`, commit a plný deploy: společné
třídy v `php/` přibyly a build je zkopíruje do `prodej/lib/` a `poptavky/lib/`. Nastavení na serveru, adresy ani evidence
se nemění.

Měření na stávajícím webu, vzor je ukázka v `cms/example/`:

1. **Motor a server.** Nejdřív dostaňte na server novou verzi motoru, ještě bez měření, a projděte `INSTALACE.md` § 8,
   kroky 1 až 3.
2. **`cms.toml`:** `mereni/*.php` a `mereni/lib/*.php` do `[deploy] php` a sekce `[measurement]` se souborem nastavení
   (klíče popisuje hlavička `cms/measurement.py`). Soubor založte s obsahem `{}`, identifikátory vyplní správce v panelu.
3. **Build.** `Measurement.sync()` kopíruje skripty do složky webu, `Measurement.stale()` hlásí starou kopii,
   `Measurement.inject()` píše blok do hlavičky podle typu stránky a `Measurement.for_purposes()` nechá v liště jen účely,
   které web používá (`PAGE_TYPES`, `render_measurement` a `render_partials` v `example/build/web.py`).
4. **Kolekce.** Karta ve výpisu nese položku (`Measurement.card()`), stránka položky událost `view_item`
   (`Measurement.event_block()`), obojí v `example/build/kusy.py`.
5. **Lišta souhlasu** je sdílená část `consent` na začátku `<body>` každé stránky (`example/content/partials/consent.html`)
   a v patičce stojí odkaz `data-mereni="consent-open"`. Styl a texty má web, tlačítka Povolit a Odmítnout musí být
   stejně výrazná.
6. **Zásady ochrany osobních údajů** popisují cookies, příjemce a lhůty. Odstavce s `data-mereni-for` zapíná build podle
   toho, co web opravdu měří. Věty o tom, že web cookies nepoužívá, smažte.
7. **Formulář** nese `data-mereni-form="<název>"` a skript webu po odpovědi serveru pošle událost `form:sent`, při chybě
   `form:error` (`example/www/assets/poptavka.js`). Číslo poptávky bere z `lead_id` v odpovědi.
8. **Adaptér.** `overlay` přijme soubor nastavení měření (`example/build/cms_adapter.py`).
9. **Vlastní Tag Manager, `gtag.js` a jiné měřicí kódy** ze stránek odeberte, build druhé vložení odmítne. Kód Tag
   Manageru v komentářích od Googlu nahradí blok měření sám, až správce vyplní identifikátory, do té doby web měří po
   staru. Když web už měří, publikujte nový kontejner a nový web krátce po sobě a starší značky, které měří totéž,
   v kontejneru smažte.
10. **Plný deploy**, identifikátory, kontejner a zkouška (`INSTALACE.md` § 8, kroky 6 až 8). Publikovat z editoru skripty
    ani PHP nenasadí.

## 0.6.0

Rozhraní 1 beze změny. Web bez poptávek se neupravuje: stačí `git subtree pull` na `v0.6.0`. Kdo hostí editor ve
vlastním serveru (`app.Web`), nemusí nic, nový parametr `inquiries` je nepovinný.

**Web s prodejem** musí po aktualizaci pustit `python build/build.py`, commit a plný deploy: PHP část prodeje se
rozdělila na `shop/lib/` a společné `php/`, build zkopíruje obojí do `prodej/lib/`. Nastavení na serveru, adresy
ani evidence se nemění. Vlastní build, který PHP kopíruje přes `Shop.sync()`, se neupravuje.

Poptávky na stávajícím webu, vzor je ukázka v `cms/example/`:

1. **Motor a server.** Nejdřív dostaňte na server novou verzi motoru, ještě bez poptávek, a projděte
   `INSTALACE.md` § 7, kroky 1 až 4.
2. **`cms.toml`:** `poptavky/*.php` a `poptavky/lib/*.php` do `[deploy] php` a sekce `[inquiries]` s poli formuláře
   (klíče popisuje hlavička `cms/inquiries.py`).
3. **Build.** `Inquiries.sync()` kopíruje PHP část do složky webu a `Inquiries.stale()` hlásí starou kopii (`parts`
   v `example/build/web.py` a `example/build/build.py`).
4. **Formulář** míří na `/poptavky/api.php` a má pole modulu `pole_x`, `page_path`, `page_title` a `vyplneni`
   (README § Poptávky). Všechny hlášky stojí v HTML, skript je jen ukazuje.
5. **Odkaz s názvem položky** v adrese (`?kus=…`) skládejte v generátoru přes `shop.plain()`, jinak se do adresy
   dostanou značky zkušebního buildu a editor stránku položky zamkne (`ask` v `example/build/kusy.py`).
6. **Ochrana osobních údajů:** že se poptávky ukládají a jak dlouho (`keep_months`).
7. **Plný deploy**, cron a zkouška (`INSTALACE.md` § 7, kroky 5 a 6). Publikovat z editoru PHP ani skripty
   nenasadí.

## 0.5.0

Rozhraní 1 beze změny. Web, který neprodává, se neupravuje: stačí `git subtree pull` na `v0.5.0`. Editor se
chová stejně a PHP web nepotřebuje. Kdo hostí editor ve vlastním serveru (`app.Web`), nemusí nic, nový
parametr `shop` je nepovinný.

V kolekcích jde nově použít pole typu `number` a `size`, nápovědu `hint`, kolekci bez `media` a `tool = false`
(hlavička `cms/collection.py`).

Prodej na stávajícím webu s kolekcí, vzor je ukázka v `cms/example/`:

1. **Motor a server.** Nejdřív dostaňte na server novou verzi motoru, ještě bez prodeje, a projděte
   `INSTALACE.md` § 6, kroky 1 až 6.
2. **`cms.toml`:** `[deploy] php = ["prodej/*.php", "prodej/lib/*.php"]`, u kolekce pole s cenou (`number`)
   a nepovinná hmotnost a rozměr balíku, sekce `[shop]` (klíče popisuje hlavička `cms/shop.py`) a kolekce
   způsobů dopravy s daty v `content/doprava.json`.
3. **Údaje prodejce** v datech webu: jméno nebo firma, IČO, adresa, e-mail, telefon a zápis v rejstříku.
   Tiskne je potvrzení objednávky (`seller` v `example/build/web.py`).
4. **Build.** `Shop.sync()` kopíruje PHP část do složky webu a `Shop.stale()` hlásí starou kopii
   (`example/build/build.py`). Stránka kusu nese cenu, Koupit a `Shop.product_block()` (`buy` v
   `example/build/kusy.py`), stránka objednávky dopravu a `Shop.eshop_block()` (`render_shop` ve `web.py`).
5. **Adaptér.** Ceny a doprava jsou pevné prvky s atributem `data-shop` (`atom_attrs`, `computed`), `overlay`
   přijme soubor způsobů dopravy a `collection_reach` pro ně vrátí stránku objednávky a stránky kusů.
6. **Stránky** `objednavka`, `objednavka-prijata`, `obchodni-podminky` a `odstoupeni-od-smlouvy` s vlastními
   styly, odkazy na podmínky a odstoupení v patičce a nákup v zásadách ochrany osobních údajů. Obchodní
   podmínky ukázky jsou vzor, pro svůj web si je nechte zkontrolovat.
7. **Plný deploy**, cron a zkouška (`INSTALACE.md` § 6, kroky 7 až 9). Publikovat z editoru PHP ani styly
   nenasadí.

## 0.4.3

Rozhraní 1 beze změny, adaptér ani `cms.toml` se neupravují: stačí `git subtree pull` na `v0.4.3`.
Mění se jen chování editoru na telefonu (`cms/static/editor.js`, `cms/static/editor.css`).

Na iPhonu ověřte po nasazení, nejlépe i v Chromu: lišta úprav je při psaní nahoře místo horní lišty a řádek
s kurzorem zůstává mezi ní a klávesnicí, i v patičce. V panelu (kolekce, SEO, Další texty) je pole, do kterého
píšete, celé nad tlačítky, která Chrome kreslí nad klávesnici, a mezi nimi neprosvítá web.

## 0.4.2

Rozhraní 1 beze změny, adaptér ani `cms.toml` se neupravují: stačí `git subtree pull` na `v0.4.2`.
Mění se jen chování editoru na telefonu (`cms/static/editor.js`, `cms/static/editor.css`).

Na iPhonu ověřte po nasazení: klepnutí do textu stránku nepřiblíží, řádek s kurzorem zůstává nad lištou
úprav a formulář položky kolekce jde s klávesnicí vyplnit celý.

## 0.4.1

Rozhraní 1 beze změny, adaptér ani `cms.toml` se neupravují: stačí `git subtree pull` na `v0.4.1`.
Mění se texty editoru. Testy webu, které porovnávají hlášky nebo názvy kroků publikace, upravte podle
nových textů. Klíče kroků (`git`, `build`, `sitemap`, `commit`, `deploy`, `smoke`) zůstávají.

## 0.4.0

Rozhraní 1 beze změny, adaptér ani `cms.toml` se neupravují: stačí `git subtree pull` na `v0.4.0`.
Mění se jen statika editoru (`cms/static/`), texty seznamu stránek a odpověď na `/favicon.ico`.
Editor statiku čte podle času změny souboru, restart služby kvůli ní netřeba.

Na telefonu ověřte po nasazení: lištu úprav nad klávesnicí, že B, I a Odkaz nechají kurzor v bloku,
a velikost nově nahrané fotky z iPhonu (cíl kolem 0,5 MB u 1920 px).

## 0.3.0

Rozhraní 1 beze změny čísla. Web bez `[collections]` se neupravuje, editor i deploy běží jako dřív.
Kdo chce kolekci (vzor je ukázka: `example/cms.toml`, `example/build/kusy.py`,
`example/build/cms_adapter.py`):

1. **Nejdřív plný deploy.** Klíč `[deploy] media` zná až nový `deploy.py`. Připnutý starý `deploy.py`
   na serveru neznámý klíč odmítne, takže po `git subtree pull` pusťte plný deploy (`cms-deploy`
   z nového commitu připne nový `deploy.py` i `cms.toml`) a teprve potom přidejte `media`
   a `[collections]`.
2. **Sekce `[collections.<klíč>]`** v `cms.toml` (klíče popisuje hlavička `cms/collection.py`).
   Data jsou JSON s polem `polozky`, fotky leží pod složkou stránek (`media`, `src` vůči složce
   stránek, smí začínat `/`; stávající fotky si jména nechají, nové dostanou jméno z otisku), stránka položky
   `page = "<složka stránek>/<podsložka>/{id}.html"` je generovaná skriptem `source`.
3. **Generátor** vykreslí výpis a stránky položek z dat a manifestu. Položku se `smazano` vykreslí jako
   stránku „už není v nabídce“ s `<meta name="robots" content="noindex">` a vynechá ji z výpisů.
   Sitemapa stránky s `noindex` vynechává.
4. **Adaptér:** `generate(overrides)` bere data kolekce i manifest stránek z `overrides` (editor je
   předá před zápisem), `overlay` přijme soubor kolekce, `scripts()` vrací skript generátoru.
   Aby šel text položky upravit i klikem na její stránce, přidejte soubor kolekce do `data_files()`
   a do `page_sources(slug)`. Nová nepovinná metoda `collection_reach(key)` omezí, které stránky
   editor po změně kolekce přestaví (výchozí `None` = všechny, které generátor napíše jinak).
5. **Web server** obslouží stránku v podsložce bez `.html` (`/kusy/x` → `kusy/x.html`). Vzory
   v `install/Caddyfile` a v `INSTALACE.md` to umí.
6. **`[deploy] media`** = globy vůči `source`, třeba `["foto/kusy/*.webp", "foto/kusy/*.jpg"]`. Bez nich
   editor stránky s novou fotkou nenasadí (fotka by čekala na plný deploy).

## 0.2.0

Rozhraní 1 beze změny čísla, mění se, co editor od adaptéru čeká. Adaptér napsaný pro 0.1.x běží dál,
pro plnou funkci ale upravte dvě věci:

1. **`Site.check` jen varuje.** Hlášení kontroly webu už uložení nezastaví: editor úpravu zapíše a ukáže
   hlášení v toastu. Co musí uložení opravdu zastavit (stránku nejde sestavit), vyhoďte v `inject`
   jako `SiteError`. Obsahová pravidla (typografie, SEO, odkazy) nechte v `check`.
2. **Ruční přepis `data-cms-pin` (`adapter.PIN`).** Text, který editor neumí zapsat do zdroje (zamčená
   oblast, prvek zamčený adaptérem, text, který build skládá), uloží přímo do stránky s tímhle
   atributem. Injektory buildu (`inject`) i generátor musí obsah takového prvku nechat beze změny,
   včetně pevných prvků v něm (`atom_attrs`). Generovaná stránka s přepisem přijde do `generate`
   v `overrides` pod cestou stránky (`www/<slug>.html`). Dokud to adaptér neumí, editor takovou úpravu
   nezapíše a řekne proč (`code="pin"`). Ověřte uložením textu v zamčené oblasti v editoru.

Kontrola na webu po Publikovat porovnává jen stav 200 stránek z úprav, text ne. Kdo pouští vlastní
verify při publikaci (`[publish] build`), ať ho obsahová pravidla nezastaví (jinak jedna uložená úprava
zablokuje Publikovat všech ostatních): selhat má jen build, který spadl, a stránka, která neodpovídá
datům. Vzor je `example/build/build.py`. Generovaná stránka s ručním přepisem se při publikaci slučuje
jako zdroj, generátor ji ve worktree čte z disku.

## 0.1.1

Oprava, rozhraní 1 beze změny. Adaptér se neupravuje.

## 0.1.0

Rozhraní 1. První verze, není z čeho aktualizovat. Adaptér napsaný před 0.1.0 podle starší kopie
motoru dostane do třídy `Site` řádek `contract = 1`.
