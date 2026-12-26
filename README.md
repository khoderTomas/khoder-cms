# Khoder CMS

Obecný balíček pro statický web v gitu: editor textů, deploy, sloučení s `main`, nepovinný prodej, poptávky a měření. Nic
v něm není o konkrétním webu: nastavení webu je v `cms.toml` v kořeni repa a vše ostatní dodá adaptér
webu (§ Adaptér webu). Do repa webu patří jako složka `cms/`, příkazy v tomhle README se pouštějí
z kořene repa webu. Šev hlídá `tests/test_seam.py`: moduly importují jen standardní knihovnu a sebe
navzájem, kód nemá cesty webu a v balíčku není jméno konkrétního webu.

## Stav

Verze 0.9.0 (`CHANGELOG.md`), rozhraní adaptéru 1. Do repa webu se motor převezme a aktualizuje jako
`git subtree` z tagu, postup a co při nové verzi upravit v adaptéru je v `UPGRADING.md`:

```
git subtree add --prefix=cms https://github.com/khoderTomas/khoder-cms.git v0.9.0 --squash
```

Ukázkový web je v `example/`: šablona
pro vlastní web a zároveň testovací web motoru (`example/README.md`). Nese i návod pro Claude Code
zájemce: `example/CLAUDE.md` (pravidla, aby texty zůstaly editovatelné) a skilly
`example/.claude/skills/` (stránky a texty, nastavení adaptéru a deploye). Editor běží lokálně, nebo
jako služba na vlastním serveru s přihlášením (§ Editor jako server, návod `INSTALACE.md`). Do verze
1.0 může vedlejší verze (0.x.0) změnit rozhraní adaptéru i `cms.toml`, opravná verze ne.

Testy v tomhle repu: `python -m unittest discover -s tests -t tests` (Python 3.12+, jen standardní
knihovna; samotný `deploy.py` stačí s 3.11). Část testů běží jen na Linuxu (práva souborů, rsync, procesy jiného uživatele).
`tests/test_example.py` pouští nad kopií ukázkového webu build, kontroly, deploy, pokrytí a úpravy v editoru.
Zkoušky prodeje, poptávek a měření (`tests/test_shop.py`, `tests/test_inquiries.py`, `tests/test_measurement.py`)
potřebují PHP 8.3+ (§ Prodej), bez něj se přeskočí.

Licence MIT, viz `LICENSE`. Editor si podává písmo Geist (licence OFL, `static/fonts/OFL-Geist.txt`) a ikony Lucide
(licence ISC, `static/icons.svg`).

## Adaptér webu

Motor zná tři druhy stránek z manifestu stránek (`[deploy] pages`): ruční (zdrojem je soubor
stránky), owner (ruční, zamčená do odemčení adminem) a generované (zdrojem jsou textové literály
skriptů generátoru, pole `source`). Ostatní dodá modul z `[editor] adapter` (rozhraní
`adapter.py`):

- `Rules`: oblasti, které plní build (zamčené s důvodem), zámky podle id a třídy, pevné prvky
  podle atributu, počítané texty a citace (report pokrytí), typografie, odvození og:title
  generátorem, úseky stránky ze sdílené části (`partial_spans`), panel SEO: texty JSON-LD, které
  admin mění (`ld_allow`, `ld_label`), co plní build (`ld_fixed`), proč je robots jen ke čtení
  a sdílený objekt JSON-LD v datech webu, třeba autor webu (`entity`: soubor, typ, texty, kontakty,
  témata), texty z dat: značkovací vzory v prostém textu hodnot (`value_markup`: zástupný symbol
  jako pevný prvek, párové značky kolem textu odkazu) a rodiny oblastí, jejichž bloky jdou upravit
  v datech (`unlocked`, `region_family`). V procesu jsou jedny, `adapter.load()` je nainstaluje.
- `Site`: manifest stránek, build stránky v paměti (`inject`) a kontrola (`check`), stránky, které
  přebírají obsah jiné stránky (`followers`), sdílené části stránek ve vlastních souborech, třeba
  hlavička a patička (`partial_files`, `partial_pages`, `overlay`: Najít a nahradit v nich hledá
  a přestaví jejich stránky), zkušební build generátoru do tempu (`generate`, `scripts`,
  `shared_files`), datové soubory s texty stránek (`data_files`), zkušební build celého webu
  (`build_site`: generátor a všechny stránky pod overlay, výchozí implementace stačí), data
  sdíleného objektu JSON-LD (`entity_data`, `entity_text`, `entity_block`) a stránky, kterým jeho
  změna změní výstup (`entity_reach`), a úklid prostředí pro build při publikaci. Třída uvádí
  `contract`, číslo rozhraní motoru, pro které je adaptér napsaný. `adapter.load()` s jiným číslem
  než `CONTRACT` skončí chybou `ContractError` s odkazem na `UPGRADING.md`.

Hodnotu v JSON (blok JSON-LD na stránce, data webu) mění `jsonsource.py` jen na cestě, zbytek textu
zůstává v původním formátu; řetězec z dat (`write_string`) i v původním escapování tokenu.

## Proveniance

Odkud je text bloku, který na stránce nestojí ve zdrojovém HTML, zjistí `provenance.py` jednou
sondou celého webu (`probe_site`). Kandidáti: editovatelné bloky generovaných stránek (hledají se
v literálech skriptu stránky a sdílených souborů generátoru) a bloky oblastí odemčené rodiny
(`Block.region`, hledají se v řetězcích `data_files`). Na konec každého výskytu textu úseku se vloží
značka jen ze znaků pro soukromé použití (U+E000, číslice z U+E040–U+E07F, U+E001), výskyt uprostřed
slova se nepočítá. Zkušební build (`build_site`) ukáže, kam značky dopadly; výstup bez značek se musí
rovnat stránce, jinak jde stránka do druhého kola jen se svými značkami a pak je neprověřená (bloky
jdou jen ručním přepisem, § Úprava se neodmítá). Build webu musí značky z délek textů vynechat (zalamování titulků, šířka štítků).

`apply.Editor` drží poslední sondu (`site_prov`) a výsledek stránky použije, dokud sedí ona a soubory,
ze kterých má texty (`PageProv.key`); po zápisu sondu dohřeje na pozadí (`warm`, i při startu
serveru). Uložení (`_save_mapped`) zapíše změněné úseky do literálů nebo hodnot, přestaví dotčené
stránky (u dat všechny) a zapíše zdroje i stránky jedním záznamem journalu. Hodnota z dat bez tagů
a entit je prostý text: vložený text se do ní dekóduje z HTML a pevné mezery do ní jdou, jen když
je měla celá hodnota (`needs_strip`). Co do zdroje zapsat nejde (nové formátování v prostém textu,
úsek, který proveniance nenašla, smazaný pevný prvek), uloží editor ručním přepisem. Zahodit (`publish.discard`)
vrací literály i hodnoty z dat, které úpravy stránky změnily (`_discard_sources`).

Publikace slučuje soubory z journalu přes `git merge-file`; u `.json`, kde po řádcích vyjde konflikt
(dvě hodnoty na jednom řádku), ještě po cestách (`gitsync.merge`, `jsonsource.merge3`).

## Úprava se neodmítá

O textu rozhoduje majitel webu. Editor textovou úpravu neodmítne kvůli obsahu: pevný prvek (číslo
z dat, ikona, obrázek) jde smazat i zdvojit, pole SEO, údaje o vás i Další texty jdou vyprázdnit,
znaky `<` a `>` se uloží jako text. Kontrola webu (`Site.check`) jen varuje: úprava se uloží a toast
řekne, co kontrola hlásí. Kontrola na webu po deployi ověřuje jen, že stránky z úprav vrací 200,
text neporovnává.

Text, který bere build z dat nebo ze skriptu a editor ho tam zapsat neumí (zamčená oblast, prvek
zamčený adaptérem, text, který build skládá), uloží editor **ručním přepisem**: přímo do stránky
a prvek dostane atribut `data-cms-pin` (`adapter.PIN`). Build webu obsah takového prvku nemění, jinak
by úpravu přepsal zpět. Poprvé se přepis potvrzuje, protože prvek se tím od zdroje odpojí. Když build
přepis přesto přepíše, editor nic nezapíše (`code="pin"`): to je úkol pro adaptér webu, ne zákaz.

Odmítne se jen to, co by poškodilo soubory nebo bezpečnost: stránka se mezitím změnila, build spadl
(`SiteError`), úprava rozbila strukturu stránky, odkaz na `javascript:`, vložený komentář (značky slotů
buildu), zamčená owner stránka bez odemčení a cizí role.

Bez adaptéru je web čisté ruční HTML bez buildu a generátoru.

```toml
[editor]
adapter = "web/cms_adapter.py"     # modul adaptéru (cesta v repu)
journal = ".cms/journal"           # journal úprav (na serveru mimo checkout, CMS_JOURNAL)
css = "editor-site.css"            # styly editačního pohledu pro prvky webu (/_admin/site.css)

[publish]
build = ["build.py"]               # Python skript buildu a kontroly ve worktree publikace
sitemap = ["sitemap.py"]           # Python skript sitemapy
sitemap_file = "www/sitemap.xml"
deploy_ssh = "web@127.0.0.1"       # ssh cíl s vynuceným příkazem cms-deploy cms (CMS_DEPLOY_SSH přebíjí)
# deploy = "direct"                # bez ssh: deploy.py z checkoutu editoru rovnou na [deploy.target]
```

## Rám editoru

Každá obrazovka editoru má stejný rám s částmi webu (`frame.py`, `static/frame.css`): Stránky, kolekce, Objednávky,
Poptávky a Měření, každá jen když ji web má. Z každé jde přejít na kteroukoli jinou. Část má svou ikonu, stejnou
v rámu, v hlavičce panelu, v seznamu stránek i ve Změnách.

| Okno | Kde co je |
|---|---|
| od 1100 px s myší | části webu vlevo, nástroje nahoře, stránka webu jako okno vedle panelu |
| užší nebo dotykové | části webu, Změny a Publikovat ve spodní liště, žlutá hlavička, stránka přes celou šířku |

V okně vedle panelu si stránka drží šířku celého okna prohlížeče a jen se zmenší, její pravidla podle šířky proto
platí jako na webu.

```toml
[collections.kusy]
icon = "package"                   # ikona části, jméno ze static/icons.svg
mark = "data-kus"                  # atribut, kterým generátor značí místa kolekce ve stránkách
```

Oba klíče jsou nepovinné, kolekce bez `icon` dostane volnou ikonu. V rohu rámu je ikona webu z hlavičky úvodní stránky,
bez ní první písmeno adresy.

Barvy má editor na každém webu stejné, žlutou a inkoustovou, a web je nenastavuje. Hodnoty jsou na začátku
`static/frame.css`, značku sady na ně převádí `frame.brand_css()`.

**Položka vedle své stránky.** Kolekce, která má stránky položek, se upravuje na nich. S atributem `mark` editor ukáže
i to, kde které pole na stránce je, a klik do stránky otevře pole v panelu. Atribut píše generátor webu:

| Kde | Hodnota atributu |
|---|---|
| stránka položky | klíč pole, u fotek `fotky` |
| karta ve výpisu a místo položky bez vlastní stránky | id položky |

Seznam kolekce se otevírá vedle stránky, na které je jejích položek nejvíc. Bez `mark` je to úvodní stránka a místa na
stránce se nezvýrazní. Vzor je `example/build/kusy.py`.

**Hostitel s vlastním rámem** (`app.Web` v jiné aplikaci) dostane obsah stránky přes `host.page(title, body, crumbs, metas)`,
nad ním řádek částí webu a k němu styly a ikony, které v jeho sadě chybí. Kdo chce kreslit rám editoru sám, nastaví na
hostiteli `frame = True`. Jeho `page()` pak dostane jako pátý parametr `web` a části webu vypíše `frame.rail()`
a `frame.top()`, vzor je `editor.py`.

## Kolekce

Sekce `[collections.<klíč>]` v `cms.toml` popisuje kolekci položek z dat webu (soubor JSON s polem
`polozky`): pole formuláře, stavy, fotky a stránku položky. Editor ji spravuje v panelu: přidání
s fotkami, úprava, přesun mezi stavy, pořadí, smazání. Fotky zmenší prohlížeč, `collection.py` ověří
hlavičku WebP nebo JPEG a rozměr a uloží je pod složku `media`. Uložení zapíše data, řádek manifestu,
fotky a stránky přestavěné generátorem (`Site.generate`, `Site.collection_reach`) jedním záznamem
journalu. Smazaná publikovaná položka zůstane se `smazano` jako stránka s `noindex`, protože deploy
nic nemaže. Stránka položky smí ležet v podsložce (`kusy/<id>.html`). Klíče popisuje hlavička
`collection.py`, vzor je `example/cms.toml` a generátor `example/build/kusy.py`.

Pole typu `number` hlídá číslo a jednotku, `size` tři rozměry v centimetrech, `hint` je nápověda pod
polem. Kolekce bez `media` nemá fotky. S `tool = false` nemá vlastní část v rámu editoru a otevírá ji odkaz,
v ukázce takhle správce mění způsoby dopravy z přehledu objednávek. Ikonu a místa na stránce (`icon`, `mark`)
popisuje § Rám editoru.

```toml
[collections.kusy]
label = "Hotové kusy"
item = "kus"
file = "content/kusy.json"
media = "www/foto/kusy"            # pod [deploy] source
page = "www/kusy/{id}.html"        # generovaná stránka položky (nepovinné)
source = "build/kusy.py"           # generátor, povinný s page
states = [["k-mani", "K mání"], ["prodano", "Prodané"]]
photos = { max = 6, sizes = [1600, 800] }
fields = [{ key = "nazev", label = "Název", type = "text", required = true },
          { key = "popis", label = "Popis", type = "textarea" }]
```

## Prodej

Kus z kolekce jde koupit přímo na webu: zákazník vybere dopravu, zaplatí kartou a prodejce vidí
objednávku v editoru. Modul zapíná sekce `[shop]` v `cms.toml`. Web bez ní zůstává čistě statický a PHP
nepotřebuje.

```
editor ── cena, doprava ──> stránky HTML ── deploy ──> web <── zákazník (prodej.js)
   │                                                    │
   │                                                    v
   └── přehled Objednávky ── token ────────────> PHP část prodej/ ──> evidence (SQLite mimo web)
                                                        ├──> platební brána (Stripe)
                                                        ├──> dopravce (Zásilkovna)
                                                        └──> e-maily zákazníkovi a prodejci
```

Motor i editor jsou dál v Pythonu. PHP (8.3+, bez knihoven) dělá jen to, co musí běžet na veřejném
webu: přijme objednávku a oznámení o platbě.

| Soubor | Co dělá |
|---|---|
| `shop.py` | čte `[shop]`, vyrábí bloky dat do stránek, kopíruje PHP část do složky webu a volá její správu |
| `shop/api.php` | objednávka, stav po platbě a odstoupení, volá ji `shop/prodej.js` ze stránek webu |
| `shop/oznameni.php` | oznámení platební brány, jen s platným podpisem |
| `shop/sprava.php` | objednávky pro editor, jen s tokenem |
| `shop/uklid.php` | opakuje, co se napoprvé nepovedlo, uvolní propadlé rezervace a maže staré údaje (cron) |
| `static/orders.js` | přehled Objednávky v editoru, `/_objednavky`, nad společným základem `static/overview.js` |
| `php/` | společné třídy PHP pro prodej, poptávky i měření: evidence, fronta, pošta, odpovědi |

```toml
[deploy]
php = ["prodej/*.php", "prodej/lib/*.php"]        # jediné PHP, které smí na web

[shop]
collection = "kusy"                # ze které kolekce se prodává
state = "k-mani"                   # stav, ve kterém jde kus koupit
price = "cena"                     # pole typu number, kus bez ceny zůstane na poptávku
weight = "hmotnost"                # nepovinné: bez hmotnosti kus dopravce nevezme
size = "balik"                     # nepovinné: mapa nabídne jen místa, kam se balík vejde
delivery = "doprava"               # kolekce způsobů dopravy
```

Všechny klíče a tvar bloků popisuje hlavička `shop.py`, značky `data-prodej` ve stránkách hlavička
`shop/prodej.js`. Texty a vzhled má web, vzor je `example/`. Instalaci na server, klíče Stripe
a Zásilkovny a zkoušku popisuje `INSTALACE.md` § 6. Hesla jsou jen v nastavení na serveru.

**Cena jde na server stránkou kusu.** Build ji zapíše do bloku JSON v HTML a PHP ji čte z nasazeného
souboru, z prohlížeče ji nikdy nebere. Zákazník tak platí přesně to, co na stránce vidí, a novou cenu
pošle ven běžné Publikovat. Stejně se na server dostanou způsoby dopravy a údaje prodejce.

### Od objednávky k předání

1. Odesláním objednávky se kus na 40 minut zamluví a zákazník odejde na stránku brány. Když nezaplatí,
   kus se vrátí do prodeje.
2. Brána pošle podepsané oznámení, objednávka je zaplacená a kus prodaný. Zákazníkovi odejde potvrzení
   s obchodními podmínkami v příloze, prodejci e-mail a u Zásilkovny se založí zásilka.
3. Prodejce v Objednávkách vytiskne štítek a označí odeslání, zákazník dostane e-mail se sledováním. Pro
   vyzvednutí a vlastní dopravu má přehled vlastní kroky.
4. Odstoupení od smlouvy pošle zákazník formulářem (§ 1830a občanského zákoníku, účinný od 1. 1. 2027).
   Dostane potvrzení s datem a časem, prodejce e-mail a v přehledu lhůtu. Peníze vrací prodejce
   v administraci brány, objednávka se podle jejího oznámení stornuje sama.

Zásilka a e-maily se zapíšou jednou transakcí se zaplacením a dělají se až po odpovědi. Opakované
oznámení brány proto nic nezdvojí a výpadek pošty nebo dopravce objednávku nezastaví. Co nejde ani na
pošesté, ukáže přehled. Ve zkušebním režimu Stripe se zásilky u dopravce nezakládají.

| `status.id` | Stav | Kdy |
|---|---|---|
| -1 | Čeká na platbu | odeslaná, zatím nezaplacená |
| -2 | Vyřizuje se | zaplacená |
| 1 | Připravena k vyzvednutí | jen u vyzvednutí |
| 2 | Odeslána | jen s dopravcem |
| -3 | Vyřízena | zboží je u zákazníka |
| -4 | Stornována | nezaplacená, nebo vrácené peníze (`paid` pak zůstává `true`) |

### Schéma ze Shoptet API

Produkt, objednávka, doprava, platba, poznámky, historie, zásilky i chyby mají názvy a tvar ze
[Shoptet API](https://api.docs.shoptet.com). Je to ozkoušené schéma a data z něj jde jednou převést
jinam. Objednávka v přehledu odpovídá `GET /api/orders/{code}` a nemá jediné pole navíc. Co Shoptet nezná
(odstoupení, lhůty, další krok), leží vedle ní. Vynechaná pole:

| Pole v Shoptetu | Proč tu nejsou |
|---|---|
| `customerGuid`, `clientIPAddress`, `birthDate`, `referer` | zákaznické účty modul nemá a osobní údaje navíc neukládá |
| `source`, `salesChannelGuid`, `marketplaceExternalOrderId`, `cashDeskOrder`, `externalCode`, `internalOrderNumber` | objednávka vzniká jen na webu a má jedno číslo |
| `stockId`, `completion`, u položky `amountCompleted`, `stockLocation`, `status` | kus existuje jednou, sklad se nevede |
| `language`, `exchangeRate`, `invoicingExchangeRate` | web má jeden jazyk a jednu měnu |
| `preAuthorization`, `partialPaymentAmount`, `partialPaymentType` | platí se hned a celá částka |
| u položky `priceRatio`, `displayPrices`, `itemPriceVatBreakdown` | slevy modul nemá, cena je jedna |
| u položky `variantName`, `surchargeParameters`, `brand`, `ean`, `purchasePrice`, `supplierName`, `productFlags`, `recyclingFee` a další údaje z karty zboží | kus nemá varianty ani příplatky a ostatní nese jeho stránka |
| u položky `nonReturnable` | kus z nabídky vrátit jde vždy, zboží na míru se tlačítkem Koupit neprodává |
| u adresy `additional`, `district`, `regionName`, `regionShortcut`, `taxId`, `vatIdValidationStatus` | česká adresa je nepotřebuje, DIČ se neověřuje |
| u výdejního místa `latitude`, `longitude`, `link`, `note`, `shippingServiceCode` | k zásilce stačí číslo místa |
| `notes.additionalFields` | formulář má jednu poznámku |

### Meze

Jedna objednávka je jeden kus. Košík, počty kusů, varianty, slevy, dopravu zdarma od částky, faktury
a sledování pohybu zásilky modul nemá. Vyzkoušený je s Českem a korunou: telefon bez předvolby bere jako
+420 a PSČ má 5 číslic. Evidence patří na místní disk, SQLite na síťovém disku zámky nehlídá.

**Další brána** je třída s rozhraním `shop/lib/Gateway.php` a řádek v `Shop::gateway()`. **Další dopravce**
je třída s rozhraním `shop/lib/Carrier.php`, řádek v `Shop::carrier()`, kód v `CARRIERS` v `shop.py` a výběr
výdejního místa v `shop/prodej.js`. Rozhraní počítají i s dobírkou (`billingMethod.id` 1), hotová zatím není.

**Měření.** Zaplacenou objednávku stránka jednou ohlásí událostí `prodej:paid` na `document`, objednávka je
v `detail.order` a `detail.test` říká, že šlo o zkušební platbu. Cestu k ní hlásí `prodej:checkout`,
`prodej:shipping`, `prodej:payment` a `prodej:error`. Modul měření (§ Měření) je poslouchá sám.

**Zkouška u sebe.** `python cms/tests/shop_world.py --root .` spustí kopii webu s falešným Stripem,
Zásilkovnou a poštou a k ní editor. Nákup jde projít v prohlížeči až po přehled objednávek a nic neodejde
ven. Potřebuje PHP 8.3+ s rozšířeními pdo_sqlite, curl, mbstring, dom a simplexml, cestu k němu jde zadat
v `CMS_TEST_PHP`. Bez `--root` běží ukázkový web.

## Poptávky

Formulář na webu uloží poptávku na server, pošle o ní e-mail a správce ji vyřídí v editoru. Modul zapíná
sekce `[inquiries]` v `cms.toml`, na prodeji nezávisí. Web bez ní se nemění.

```
návštěvník ── formulář na stránce ──> PHP část poptavky/ ──> evidence (SQLite mimo web)
                                         ^    └──> e-mail správci (SMTP)
                                         │
editor ── přehled Poptávky ── token ─────┘
```

| Soubor | Co dělá |
|---|---|
| `inquiries.py` | čte `[inquiries]`, kopíruje PHP část do složky webu a volá její správu |
| `inquiries/api.php` | přijme formulář, odmítne spam a poptávku uloží |
| `inquiries/sprava.php` | poptávky pro editor, jen s tokenem |
| `inquiries/uklid.php` | opakuje neodeslané e-maily a maže staré poptávky (cron) |
| `static/inquiries.js` | přehled Poptávky v editoru, `/_poptavky`, nad společným základem `static/overview.js` |

```toml
[deploy]
php = ["poptavky/*.php", "poptavky/lib/*.php"]

[inquiries]
anchor = "poptavka"                # kotva formuláře na stránce
subject = "kus"                    # pole, o co jde: sloupec přehledu a předmět e-mailu
collection = "kusy"                # editor k poptávce doplní fotku a odkaz položky
keep_months = 12                   # starší se smažou samy, 0 = nemazat
fields = [
  { key = "kus", label = "Kus", type = "text" },
  { key = "jmeno", label = "Jméno", type = "name", required = true },
  { key = "email", label = "E-mail", type = "email", required = true },
  { key = "zprava", label = "Zpráva", type = "message" },
]
```

Všechny klíče popisuje hlavička `inquiries.py`, instalaci na server `INSTALACE.md` § 7. Vzhled a texty má web.

**Formulář** je obyčejné HTML s `method="post"` a `action="/poptavky/api.php"`, jména polí jsou `key` z
`cms.toml`. K nim patří čtyři pole modulu: prázdná past na roboty `pole_x` ve skrytém prvku, `page_path`
a `page_title` (odkud poptávka přišla) a `vyplneni` (sekundy od načtení stránky). Skript webu ho pošle přes
`fetch` a podle odpovědi ukáže hlášku z HTML. Bez JavaScriptu vrátí server návštěvníka na stránku s
`?odeslano=1` nebo `?chyba=<důvod>`. Důvody vypisuje hlavička `inquiries/api.php`, vzor je `example/www/kontakt.html`
a `example/www/assets/poptavka.js`.

**Spam** se pozná podle pasti, rychlosti vyplnění, odkazů, písma, jednorázových adres a stránky, ze které
formulář přišel. Z jedné adresy se za hodinu uloží nejvýš 5 poptávek, místo IP adresy se na den ukládá jen její
otisk. Kde je pochyba (past vyplnil nejspíš prohlížeč), poptávka se uloží a správce to u ní uvidí.

**Nic se neztratí.** Poptávka se uloží dřív, než odejde e-mail, a nejde-li uložit, pošle se aspoň e-mailem.
Upozornění, které neodešlo, se během 15 hodin zkusí ještě pětkrát. Potom to ukáže přehled a jde poslat znovu. Když
server odmítne jen některého z příjemců, ostatním odejde a zůstane to v historii poptávky. Za hodinu odejde nejvýš
10 e-mailů a za den 30, zbytek počká.

**Vlastní zdroj.** Hostitel, který poptávky vede jinde, předá editoru místo modulu vlastní objekt
(`app.Web(…, inquiries=zdroj)`). Zdroj říká, jaké má poptávka stavy, co s ní jde dělat a kdo ji vidí. Rozhraní
popisuje hlavička `inquiries.py`.

**Zkouška u sebe.** `python cms/tests/shop_world.py --root .` spustí kopii webu s falešnou poštou a k ní editor.
Poptávka jde projít od formuláře po přehled a nic neodejde ven.

## Měření

Web vypisuje datovou vrstvu v názvech Google Analytics 4, zeptá se návštěvníka na souhlas a data předá Google Tag
Manageru. Správce vyplní v editoru jen identifikátory. Modul zapíná sekce `[measurement]` v `cms.toml`, na prodeji ani
na poptávkách nezávisí. Web bez ní se nemění.

```
návštěvník ── lišta souhlasu ──> mereni.js ──> Google Tag Manager ──> Google Analytics, Google Ads
                                    │                 ^                       ^
                                    v                 │                       │ nákup a vratka
                          PHP část mereni/ ───────────┼───────────────────────┘ (Measurement Protocol)
                              ^    └──> evidence      │
                              │ token   (SQLite       │ kontejner k importu
editor ── panel Měření ───────┴──────── mimo web) ────┘
   └── identifikátory, režim souhlasu ──> build ──> datová vrstva v HTML
```

| Soubor | Co dělá |
|---|---|
| `measurement.py` | čte `[measurement]` a nastavení webu, píše datovou vrstvu do stránek a kontroluje ji proti plánu |
| `measurement/plan.json` | plán měření: co web hlásí, kdy, proč a s jakými parametry |
| `measurement/mereni.js` | v prohlížeči: souhlas, události a načtení Tag Manageru |
| `measurement/ladeni.js` | panel s událostmi a požadavky, které opravdu odešly, jen na adrese s `?mereni=ladeni` |
| `measurement/api.php` | doklad o souhlasu a cookies, které by Safari po týdnu smazalo |
| `measurement/sprava.php` | konverze a rozhodnutí návštěvníků pro editor, jen s tokenem |
| `tagmanager.py` | kontejner k importu do Tag Manageru a kontrola toho, co je v něm publikované |
| `measuring.py`, `static/measurement.js` | panel Měření v editoru, `/_mereni` |

```toml
[deploy]
php = ["mereni/*.php", "mereni/lib/*.php"]

[measurement]
settings = "content/mereni.json"   # identifikátory a režim souhlasu, mění je panel Měření
events = "content/udalosti.json"   # nepovinné: události, které má web navíc
allowed = ["cdn.example.com"]      # nepovinné: cizí domény, ze kterých stránka načítá i bez souhlasu
```

Klíče a tvar nastavení popisuje hlavička `measurement.py`, atributy `data-mereni` ve stránkách hlavička
`measurement/mereni.js`. Texty lišty i zásad má web, vzor je `example/`. Server a účty Google popisuje `INSTALACE.md` § 8.

**Data stojí ve stránce.** Co stránka je a co ukazuje, ví build a zapíše to do hlavičky jako data. Kontejner nic nehledá
v textu ani ve vzhledu stránky, takže úprava textu měření nerozbije.

| Událost | Kdy odejde |
|---|---|
| `page_view` | stránka se zobrazila, nese její typ a skupinu obsahu |
| `view_item_list`, `select_item`, `view_item` | karta ve výpisu kolekce je vidět, klik na ni, stránka položky |
| `begin_checkout`, `add_shipping_info`, `add_payment_info` | formulář objednávky, vybraná doprava, odchod k platbě |
| `purchase`, `refund` | brána potvrdila zaplacení, vrácení peněz |
| `generate_lead` | server poptávku přijal, kliknutí na tlačítko nestačí |
| `form_start`, `form_error`, `checkout_error` | první vyplněné pole, neodeslaný formulář, objednávka, která neprošla |
| `contact_click`, `select_content` | telefon, e-mail, WhatsApp, označená výzva |

Kterou událost web opravdu má a na kolika stránkách, ukazuje panel. Vlastní událost web popíše v souboru `events` a skript
ji pošle přes `window.mereni.event('<název>', {…})`, kontejner, panel i kontrola s ní pak počítají jako s ostatními.

**Souhlas.** V režimu `basic` se do rozhodnutí nenačte nic od Googlu, nic neodejde ani se neuloží. Události čekají v paměti
stránky a odejdou, když je návštěvník povolí. V režimu `advanced` dostane Google hned zprávu bez cookies. Povolení platí
12 měsíců, po odmítnutí se web půl roku neptá a prohlížeče se signálem Global Privacy Control se neptá vůbec. Doklad
o souhlasu i se zněním lišty drží server 4 roky. Když návštěvník souhlas odvolá, web smaže měřicí cookies a panel ukáže
číslo, podle kterého ho správce smaže i v Google Analytics.

**Build skončí chybou**, když je na stránce druhý Tag Manager, chybí lišta nebo odkaz na změnu volby, stránka načítá
z cizí domény mimo `allowed` nebo zásady ochrany údajů tvrdí opak toho, co web dělá.

**Nákup hlásí server**, když má evidenci a klíč Measurement Protocolu. Počítá se tak i zákazník, který po zaplacení zavřel
okno, a vrácené peníze se odečtou. Bez klíče hlásí nákup prohlížeč na stránce po platbě. Poptávku a konverze Google Ads
hlásí vždy prohlížeč. Co neodešlo, zkouší server ještě pětkrát během 15 hodin a potom to ukáže panel.

**Odkud zákazník přišel**, se s povoleným měřením zapíše k objednávce i poptávce: zdroj, kampaň a vstupní stránka. Ukazuje
to detail v editoru i upozornění e-mailem.

**Kontejner** vyrobí panel z plánu a správce ho nahraje do Tag Manageru. Vlastní HTML v něm web zakazuje, povolit ho jde
klíčem `custom_html`. Z veřejné adresy kontejneru panel pozná, že publikovaná verze nesedí s webem nebo že v ní jsou
značky, které z tohoto webu nejsou.

**Formulář, který má web vlastní**, zavolá po přijetí `\Cms\Measurement\lead()` (hlavička `measurement/lib/boot.php`)
a číslo vrátí prohlížeči. Ten poptávku ohlásí událostí `form:sent`.

```
python cms/measurement.py kontrola                    # stránky proti plánu měření, nález = exit 1
python cms/measurement.py kontejner --out gtm.json    # kontejner k importu do Tag Manageru
python cms/measurement.py ga4                         # co nastavit v Google Analytics
```

**Zkouška.** `python cms/tests/shop_world.py --root .` spustí kopii webu a k ní editor, konverze v něm mají označení
zkušební. Mimo ostrou adresu webu server do Googlu nic neposílá a Tag Manager se načte jen v ladění. `?mereni=ladeni`
v adrese ukáže každou událost i požadavek, který kvůli ní odešel, `?mereni=konec` panel zavře. `?mereni=interni` označí
prohlížeč jako interní provoz, `?mereni=verejne` označení zruší. Interní provoz nejde do součtu konverzí ani do podílu
souhlasů, doklad o souhlasu se uloží i jemu. Do podílu souhlasů se nepočítá ani prohlížeč, který řídí program
(`navigator.webdriver`, třeba Playwright). Jeho návštěvu a konverze odliší jen `?mereni=interni`, automatická zkouška ostrého
webu proto začíná na téhle adrese.

**Meze.** Modul umí Google Analytics 4 a Google Ads. Vložené video, mapa a reCAPTCHA potřebují souhlas zvlášť, lišta za ně
neručí. Hodnota nákupu je bez DPH a bez dopravy. Kdo povolí měření až na druhé stránce a nepřišel z kampaně, má u konverze
neznámý zdroj. Bez klíče Measurement Protocolu ohlásí nákup každý prohlížeč s povoleným měřením, ve kterém se stránka po
platbě otevře.

## Editor jako server

`editor.py` (jen stdlib) hostí editor `app.py` sám. Bez `CMS_URL` běží lokálně na `127.0.0.1` bez
přihlášení. S `CMS_URL` je to služba za reverse proxy s HTTPS: přihlášení formulářem (`login.py`: soubor
uživatelů s hashem hesla a rolí, brzda hádání hesel, sezení v SQLite), zápis jen s `X-KE` a Origin
editoru, sync checkoutu na `origin/main` a restart kódem 10 po změně mimo složku stránek. Šasi a sada
prvků editoru jsou ve `static/`: `tokens.css`, `components.css`, rám `frame.css`, stránka jako okno vedle panelu
`canvas.css`, seznam stránek `pages.css`, vrstva `host.css` a ikony `icons.svg`. Proměnné prostředí popisuje
hlavička `editor.py`, instalaci na server `INSTALACE.md` a soubory `install/`.

```
python3 cms/editor.py                                    # lokálně, http://127.0.0.1:8765
python3 cms/editor.py user jana --users users.json --role admin --name "Jana Nováková" --email jana@example.cz
```

### Claude a ChatGPT

S `CMS_MCP=1` je editor na `<CMS_URL>/mcp` i serverem MCP (Streamable HTTP) a uživatel si k němu připojí Claude nebo ChatGPT.
Bez toho adresy neexistují. Zapnutí a nginx popisuje `INSTALACE.md` § 9.

- `oauth.py` je autorizační server OAuth 2.1: PKCE, registrace i dokument klienta, zpětné adresy jen Claude a ChatGPT. Přihlašuje
  uživatel editoru, v databázi sezení jsou jen otisky tokenů. Připojení končí 90 dní po posledním použití, změnou hesla,
  smazáním uživatele nebo tlačítkem Odpojit.
- `mcp.py` má dvanáct nástrojů: čtení (`stranky`, `stranka`, `najit`, `seo`, `kolekce`, `zmeny`), přípravu
  (`pripravit_text`, `pripravit_nahrazeni`, `pripravit_seo`, `pripravit_polozku`) a zápis do konceptu (`ulozit`, `vratit`).
  Nástroj na publikaci, zdroj stránky, fotky, mazání stránek a položek, objednávky, poptávky ani měření mezi nimi není.
- `assistant.py` drží hranici: asistent pracuje jménem uživatele a vždy s rolí editor. Menu, patičku, zamčené stránky, údaje o firmě
  a text, který by se musel od zdroje odpojit, nezmění ani admin. Příprava projde stejným buildem a kontrolou jako uložení
  z editoru, jen nic nezapíše. Uložení chce její kód i celé nové znění, a když se soubor mezitím změnil, neuloží nic.
  Vrátit jde jen úprava, kterou týž uživatel uložil přes asistenta.
- `connect.py` má adresy, stránku souhlasu a stránku Připojení. Každé volání nástroje má řádek v `audit.jsonl`, bez textů.

## Deploy z gitu

`deploy.py` (jen stdlib, Python 3.11+) nasadí složku `source` z commitu na větvi do cíle `local`,
`rsync` nebo `sftp`. Nic nemaže, zapisuje jen změněné soubory, odkazům na CSS a JS dává
`?v=<hash obsahu>` a před zápisem kontroluje stránky, PHP a skryté soubory. Pravidla jsou
v hlavičce `deploy.py`.

```
python3 cms/deploy.py deploy --dry-run                 # cms.toml z commitu, cíl z [deploy.target]
python3 cms/deploy.py deploy --target-path /tmp/www    # kopie do složky místo cíle
python3 cms/deploy.py status
```

Na serveru se spouští přes `bin/cms-deploy`: plný režim pouští `deploy.py` z nasazovaného commitu
a připne ho, režim `cms` (editor, vynucený příkaz klíče) pouští jen připnutou verzi a nasadí jen
HTML, sitemapy a nové soubory podle `media` (fotky kolekce).

`cms.toml`:

```toml
[deploy]
source = "dist"                    # co se nasazuje
branch = "main"
remote = "origin"
site = "https://www.example.cz"    # IndexNow a výpis
pages = "content/pages.json"       # manifest stránek: každé HTML v něm, každá položka v exportu
pages_field = "output"             # pole s cestou stránky v položce manifestu
php = ["send.php"]                 # povolené PHP, glob přes celou cestu (* nepřekročí /)
dotfiles = [".htaccess"]           # povolené skryté soubory
file_mode = "644"                  # režim nových souborů
media = ["foto/kusy/*.webp"]       # režim cms smí nasadit i tyto soubory, jen když na cíli ještě nejsou

[deploy.target]
kind = "local"                     # local: path · rsync: dest, ssh · sftp: host, path, args
path = "/var/www/example"

[deploy.indexnow]                  # bez sekce se IndexNow neposílá
key_file = "indexnow-key.txt"
sitemap = "sitemap.xml"
```

## Sladění checkoutu s větví

`gitsync.py` (jen stdlib) drží pracovní checkout editoru v souladu s větví bez tvrdého resetu,
protože v něm leží neodeslané úpravy:

- **Zámek publikace** `<git-common-dir>/cms-publish.lock` (flock, na Windows msvcrt). Publikace
  z editoru i sync ho najdou z repa samy, kdo přijde druhý, počká.
- **`merge_file`, `Worktree`, `Git.push`, `Git.clean`**: stavební kameny publikace. Editor sloučí
  své zdroje s větví (`git merge-file`), build a commit udělá v dočasném worktree mimo checkout,
  pushne a při ujeté větvi to jednou zopakuje.
- **`advance`**: posun checkoutu jen dopředu (`merge --ff-only`). Rozpracovaný soubor, který nový
  commit mění, posun zastaví, pokud nejde o právě publikované soubory nebo už nemá obsah z commitu.

```
python3 cms/gitsync.py --repo ~/app sync --restart-prefix build/ --restart-prefix cms/
```

Kódy: 0 beze změny nebo bez restartu, 10 posunuto a změnil se soubor pod `--restart-prefix`,
3 neodeslané úpravy se překrývají se změnami ve větvi (nic se nezměnilo), 1 chyba.

## Pokrytí textů

`coverage.py` projde všechny stránky z registru a skripty webu a pro každý text řekne, jak ho jde
v editoru upravit: klikem, sdíleně s dalšími stránkami, v panelu (SEO, Další texty), nebo vůbec
(počítá ho build, nebo je zamčený s důvodem). Počítá nad `classify(page)`, ze které bere zámky
i editační pohled (bloky a texty mimo bloky, `attr_nodes`), takže report a editor mluví stejně. Výsledek: odkud viditelný text pochází (podíl
unikátních znaků), jak jde upravit, důvody zámků a tabulka ostatních textů (atributy, title
a meta, JSON-LD, JSON pro skripty, texty ve skriptech).

```
python cms/coverage.py                   # report, owner stránky jako po odemčení adminem
python cms/coverage.py --pages           # i po stránkách
python cms/coverage.py --json out.json   # i strojově
```

Report i editor stojí na `classify`, `blocks` a pravidlech adaptéru.

Testy: `python -m unittest discover -s cms/tests -t cms/tests`.
