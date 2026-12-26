# Změny

Verze se řídí [sémantickým verzováním](https://semver.org/lang/cs/). Do verze 1.0 může nová vedlejší
verze (0.x.0) změnit rozhraní adaptéru nebo `cms.toml`. Co pak v adaptéru upravit, píše `UPGRADING.md`.
Opravná verze (0.x.y) rozhraní nemění.

## 0.9.0 (2026-12-26)

Úpravy webu z Claude a ChatGPT. Rozhraní adaptéru 1 beze změny, ve výchozím stavu vypnuté.

- Uživatel si k editoru na serveru připojí Claude nebo ChatGPT a texty, údaje pro vyhledávače a položky kolekcí pak upravuje
  i v chatu. Asistent ukáže znění před a po a dotčené stránky, po souhlasu uloží koncept do Změn. Publikuje dál jen člověk
  v editoru.
- Menu, patičku, zamčené stránky, údaje o firmě, fotky a zdroj stránek asistent nezmění nikomu, ani adminovi. K objednávkám,
  poptávkám a měření přístup nemá.
- Úprava je ve Změnách se jménem uživatele a aplikací, třeba „Jana Nováková (přes Claude)“, a uživatel ji z chatu může zase
  vrátit. Cizí úpravu ani úpravu z editoru asistent nevrátí.
- Nová stránka Připojení ukáže, kdo je připojený a kdy asistenta naposledy použil, a odpojí ho. Připojení skončí i po 90 dnech
  bez použití, po změně hesla a smazáním uživatele.
- Zapíná se proměnnou `CMS_MCP=1` ve službě editoru (`INSTALACE.md` § 9).

## 0.8.3 (2026-12-25)

Podíl souhlasů v panelu Měření ukazuje jen návštěvníky. Rozhraní adaptéru 1 beze změny.

- Do podílu souhlasů se nepočítá volba z prohlížeče označeného jako interní provoz (`?mereni=interni`) ani z prohlížeče,
  který řídí program. Dosud se počítaly obě, takže na webu s malou návštěvností panel ukazoval výsledek vlastních zkoušek.
  Doklad o souhlasu, cookies i výmaz v Google Analytics fungují u všech stejně jako dřív.
- Návod k instalaci označuje vlastní prohlížeče jako interní provoz už před první zkouškou, ne až po ní.

## 0.8.2 (2026-12-25)

Klidnější barvy editoru. Rozhraní adaptéru 1 beze změny, klíče `color` v `cms.toml` už motor nečte.

- Editor má na každém webu stejné barvy, žlutou a inkoustovou. Rám je žlutý, vybraná část a hlavní akce černé se žlutou
  ikonou, obsah v šedých a to, co čeká nebo se změnilo, světle žluté. Dosud měl rám odstín barvy webu a každá část barvu
  vlastní. Části teď rozlišuje ikona a název.
- Obrys textu na stránce má barvu toho textu, takže je vidět na světlé i na tmavé ploše. Text s vlastním pozadím, třeba
  tlačítko, ho má uvnitř. Právě upravovaný text ho má plnou čarou. Místa, která plní formulář, mají žlutý rám.
- Spodní lišta na telefonu zúží popisky i na webu se sedmi částmi, dosud to dělala jen s jiným počtem.

## 0.8.1 (2026-12-24)

Oprava serveru editoru. Rozhraní adaptéru 1 beze změny.

- Editor puštěný na Windows občas po načtení stránky zůstal bez skriptu, písma nebo obrázku a pomohlo až obnovení stránky:
  server přijímal nejvýš pět čekajících spojení a další odmítl. Fronta má teď 64 míst.

## 0.8.0 (2026-12-24)

Nová podoba editoru. Rozhraní adaptéru 1 beze změny, barvu webu a ikony kolekcí nastaví `cms.toml`.

- Každá obrazovka má stejný rám s částmi webu: Stránky, kolekce, Objednávky, Poptávky a Měření. Z každé jde přejít na
  kteroukoli jinou, na telefonu spodní lištou. Část má svou barvu a ikonu, rám má barvu webu (`[editor] color`).
- Položka kolekce se upravuje vedle své stránky, ne nad stránkou, ze které ji správce otevřel. Když generátor webu
  místa na stránce označí (`mark`), ukáže pole formuláře, kam se píše, a klik do stránky to pole otevře.
- Na počítači stojí stránka webu jako okno vedle panelu, takže je při úpravě pořád vidět celá její šířka. Ve stejném okně se
  otevře náhled i stránka ve velikosti telefonu.
- Na telefonu má položka kolekce záložky Formulář a Na stránce, panel Další texty záložky Texty a Na stránce. Ukázat na
  stránce tam opravdu ukáže prvek, dosud ho panel zakryl. Stránka pod otevřeným panelem se neposouvá.
- SEO, Další texty a Najít a nahradit jsou u stránky vidět rovnou, nabídka Další zmizela.
- Změny a Publikovat jdou otevřít na každé obrazovce. Změny jsou rozdělené podle částí webu a u položky kolekce
  vypíšou, která pole a fotky se změnily.
- Na neuložené změny ve formuláři, v SEO, v Dalších textech a ve zdroji stránky se editor zeptá, než panel zavře, přejde
  jinam nebo publikuje. Když položku nebo SEO mezitím uloží někdo jiný, rozepsaný text zůstane a jde uložit znovu.
  Zůstane i tehdy, když otevřenou stránku změní Vrátit, Zahodit nebo Nahradit: načte se až po uložení formuláře.
- Úprava stránky, která už v editoru není (vrácené přidání položky, smazal ji někdo jiný), otevře výpis její kolekce nebo
  seznam stránek a řekne to. Dosud zbylo jen „Nenalezeno.“ bez cesty zpět.
- Seznam stránek ukazuje u položek kolekcí jejich fotku, u ostatních stránek ikonu druhu, a co jde se stránkou udělat.
- Kartu objednávky a poptávky otevře klik kamkoli, nejen na jméno.
- Hostitel, který má vlastní rám, dostane od motoru řádek částí webu, ikony, které jeho sada nemá, a styl seznamu stránek.
- Editor má písmo Geist (licence OFL) a další ikony Lucide, obojí podává sám. Prohlížeč si statiku editoru
  pamatuje, dokud se nezmění.
- Opraveno: panel Měření psal „zná NaN % konverzí“, dokud do Google Analytics žádná neodešla. V náhledu se načtou i písma
  webu. Když prohlížeč odejde uprostřed odpovědi, server už do logu nepíše chybu.

## 0.7.0 (2026-12-24)

Měření webu, nepovinný modul. Rozhraní adaptéru 1 beze změny, web bez `[measurement]` se nemění a PHP nepotřebuje.

- Web vypisuje datovou vrstvu v názvech Google Analytics 4: typ stránky, výpisy a položky kolekce, cestu objednávkou,
  nákup, vratku, poptávku, chyby formulářů a kliknutí na kontakt. Co odejde, píše build, v kontejneru se nic nehledá
  podle textu ani vzhledu stránky.
- Lišta souhlasu s vlastními texty webu, Consent Mode v2, doklad o souhlasu a změna volby kdykoli. Do rozhodnutí se nenačte
  nic od Googlu, režim se zprávou bez cookies jde zapnout.
- Editor má panel Měření: identifikátory, konverze a jejich zdroje, rozhodnutí v liště, plán událostí a kontrola, jestli
  publikovaný kontejner a nastavení účtů Google sedí s webem.
- Kontejner pro Google Tag Manager vyrobí editor z plánu měření, i se značkami Google Ads a rozšířenými konverzemi.
- Nákup a vratku posílá do Google Analytics server, takže se počítá i zákazník, který po zaplacení zavřel okno.
- U objednávky a poptávky je v editoru i v e-mailu vidět, z jaké kampaně nebo stránky zákazník přišel.
- `?mereni=ladeni` ukáže na webu každou událost a požadavek, který kvůli ní odešel do Googlu.
- Vlastní událost web popíše v jednom souboru, kontejner, panel i kontrola s ní pak počítají.
- Build zastaví druhé vložení Tag Manageru, obsah z cizích domén před souhlasem a zásady, které tvrdí opak toho, co web dělá.
- Prodej hlásí stránce i cestu objednávkou (`prodej:checkout`, `prodej:shipping`, `prodej:payment`, `prodej:error`).
- Instalaci na server popisuje `INSTALACE.md` § 8.

## 0.6.0 (2026-12-23)

Poptávky z formuláře na webu, nepovinný modul. Rozhraní adaptéru 1 beze změny, web bez `[inquiries]` se nemění
a PHP nepotřebuje.

- Poptávka z formuláře se uloží na serveru webu a správci o ní přijde e-mail, na který odpoví rovnou zákazníkovi.
  Upozornění, které neodejde, se opakuje a poptávka se kvůli němu neztratí.
- Editor má přehled Poptávky: co čeká na vyřízení, hledání, detail, odpověď e-mailem, vyřízeno, poznámka
  a smazání. Na seznamu stránek je u tlačítka počet nových.
- K poptávce z kolekce editor doplní fotku a odkaz na položku.
- Poptávky starší než nastavený počet měsíců se smažou samy (`keep_months`).
- Spam odmítá past na roboty, rychlost vyplnění, cizí odkazy a písma, jednorázové adresy a limit na adresu.
  Formulář funguje i bez JavaScriptu.
- Hostitel editoru, který poptávky vede jinde, dodá vlastní zdroj, i jen pro čtení a pro vybrané role.
- Ukázkový web má na stránce Kontakt formulář a stránky kusů na něj vedou s předvyplněným kusem.
- PHP část prodeje a poptávek má společné třídy v `php/`, přehledy v editoru společný základ `static/overview.js`.
  Prodej se nemění, po aktualizaci stačí build a plný deploy.
- Instalaci na server popisuje `INSTALACE.md` § 7.

## 0.5.0 (2026-12-23)

Prodej kusů z kolekce, nepovinný modul. Rozhraní adaptéru 1 beze změny, web bez `[shop]` se nemění a PHP
nepotřebuje.

- Kus s cenou jde na webu koupit, bez ceny zůstane na poptávku. Zákazník vybere výdejní místo na mapě
  Zásilkovny, doručení na adresu, vyzvednutí nebo vlastní dopravu prodejce a zaplatí na stránce Stripe.
  Než zaplatí, nikdo jiný stejný kus nekoupí.
- Po zaplacení odejde zákazníkovi potvrzení s obchodními podmínkami, prodejci e-mail a u Zásilkovny se
  založí zásilka.
- Editor má přehled Objednávky: hledání, stavy, štítek v PDF, oprava údajů zákazníka, poznámka, vrácení
  kusu do prodeje a způsoby dopravy.
- Zákazník odstoupí od smlouvy přímo na webu (§ 1830a občanského zákoníku, účinný od 1. 1. 2027), hned
  dostane potvrzení a prodejce v přehledu vidí lhůtu na vrácení peněz.
- Produkt, objednávka, doprava, platba i chyby mají názvy a tvar ze Shoptet API.
- Kolekce: pole s číslem a jednotkou (`number`), rozměry (`size`), nápověda pod polem (`hint`), kolekce bez
  fotek a kolekce bez tlačítka v liště (`tool = false`).
- Ukázkový web prodává: objednávka, děkovná stránka, vzorové obchodní podmínky a odstoupení od smlouvy.
- PHP část (`shop/`, PHP 8.3+, bez knihoven) přijímá objednávky na webu. Instalaci popisuje `INSTALACE.md`
  § 6, ve zkušebním světě `tests/shop_world.py` jde nákup projít bez účtu u Stripe a Zásilkovny.
- Návod pro nginx: s řádkem `try_files` z dřívějších verzí vracela úvodní stránka 404, teď se otevře.

## 0.4.3 (2026-12-21)

Lišta úprav na telefonu nahoře. Rozhraní adaptéru 1 beze změny, aktualizace je jen `git subtree pull`.

- Lišta úprav při psaní nahradí horní lištu, dřív seděla nad klávesnicí. Chrome na iPhonu tam kreslí
  vlastní průhledná tlačítka a mezi lištou a klávesnicí prosvítal web. Stránka se otevřením úpravy nepohne.
- Když se při psaní posouvá stránka prstem, lišta úprav na chvíli zmizí a po dojezdu stojí zase nahoře.
- Řádek s kurzorem zůstává pod lištou úprav a kousek nad klávesnicí, i na konci patičky. V menu a na začátku
  stránky, kde se text níž posunout nedá, stojí poznámka lišty pod ním.
- Pole v panelu (kolekce, SEO, Další texty) se po klepnutí posune celé nad tlačítka Chromu a plocha panelu
  pokračuje až za klávesnici.

## 0.4.2 (2026-12-21)

Editor na telefonu s klávesnicí. Rozhraní adaptéru 1 beze změny, aktualizace je jen `git subtree pull`.

- iPhone při klepnutí do textu stránku nepřiblíží (v úpravě stránky `maximum-scale=1`, jen iOS). Prsty
  přiblížit jde dál.
- Horní lišta se při psaní a s klávesnicí schová, na text zbyde víc místa.
- Lišta úprav je nižší a za klávesnicí jede plynule. Poznámka v ní má jeden řádek, klepnutí ji rozbalí.
- Řádek s kurzorem zůstává nad lištou úprav, i když se klávesnice otevře nebo změní výšku.
  Rolovat prstem při psaní jde dál, ke kurzoru se stránka vrátí až s dalším psaním.
- Panel (kolekce, SEO, Další texty) s klávesnicí začíná nahoře ve viditelné části okna a patička
  formuláře s Uložit a Smazat je na jeho konci, pole tak mají víc místa.

## 0.4.1 (2026-12-20)

Texty editoru pro majitele webu. Rozhraní adaptéru 1 i průběh publikace beze změny.

- Kroky publikace: Načtení cizích změn, Sestavení a kontrola stránek, Mapa webu pro vyhledávače,
  Uložení verze, Nahrání na web, Kontrola na webu. Dialog a upozornění mluví o verzi a cizích změnách
  místo o commitech a větvi `main`, tlačítko Nasadit znovu se jmenuje Nahrát znovu.
- Editor uživateli vyká ve všech hláškách.
- Chyba, kterou nevyřeší uživatel, řekne, co se stalo, a že má napsat správci webu. Technický detail
  stojí zvlášť za „Pro správce webu:“.
- Oprava: ve výpisu cizích změn chyběla nejstarší, když neměla spoluautora. Střet pak neřekl, kdo
  místo změnil.

## 0.4.0 (2026-12-20)

Editor na telefonu. Rozhraní adaptéru 1 beze změny, aktualizace je jen `git subtree pull`.

- Dotykový režim (`pointer: coarse`): ovládací prvky aspoň 44 px, pole s písmem 16 px (iOS jinak
  při psaní stránku přiblíží), bez nápověd klávesových zkratek, lišta 60 px.
- Co jde upravit, je na dotyku vidět bez najetí myší: přerušovaný obrys v barvě textu bloku,
  upravovaný blok plný. Klepnutí na zamčený blok ukáže důvod.
- Lišta úprav textu na dotyku: Tučně, Kurzíva, Odkaz, Zrušit, Uložit. Na telefonu sedí dole nad
  klávesnicí (`visualViewport`), klepnutí na ni nebere bloku fokus ani výběr.
- Spodní lišta na telefonu (pod 640 px): první dvě kolekce, Změny s počtem, Další (ostatní kolekce,
  SEO, Další texty, Najít a nahradit) a Publikovat. Panely leží mezi horní a spodní lištou.
- Fotky položky kolekce: šipky a Hlavní pod fotkou (při dvou a více fotkách), řazení bez tažení.
  Formulář položky má Uložit stále na očích.
- Fotky z WebKitu (Safari, Chrome pro iOS), kde canvas neumí WebP: JPEG s kvalitou podle velikosti
  (0,8, 0,7, 0,6 do zhruba 0,2 B na pixel), místo pevné 0,85 (fotka 1920 px měla 1,3 MB).
- Seznam stránek na telefonu jako karty, klepnutí kamkoli na kartu otevře úpravy. Druhy stránek
  srozumitelně: běžná, ze šablony, zamčená (dřív ruční, generovaná, owner). Výběr stránky v liště
  ukazuje název stránky místo adresy.
- Oprava: zbloudilé `*/` v `components.css` zneplatnilo `:root` a s ním ikony zaškrtávátka a šipky
  výběru. Test hlídá, že každý komentář v CSS motoru sedí.
- Drobnosti: „Není co publikovat.“ v dialogu jen jednou, `/favicon.ico` bez ikony webu vrátí 204
  místo přesměrování na přihlášení, obecný příklad adresy odkazu, prázdná volba výběru v kolekci
  ukazuje „Výchozí“.

## 0.3.0 (2026-12-19)

Kolekce položek z dat webu. Rozhraní adaptéru 1, web bez kolekce se neupravuje, co přidat pro kolekci,
píše `UPGRADING.md`.

- Kolekce (`[collections.<klíč>]` v `cms.toml`): položky s poli, fotkami a stavem, třeba hotové kusy
  k mání a prodané. Editor je spravuje v panelu (tlačítko v liště, odkaz na seznamu stránek): přidat
  s fotkami, upravit formulářem, přesunout mezi stavy, seřadit tažením, smazat. Uložení zapíše data,
  řádek manifestu, fotky a přestavěné stránky jedním záznamem journalu, Vrátit i Publikovat fungují
  jako u textů. Stránky (výpis, detail) píše generátor webu.
- Fotky zmenší prohlížeč na dvě velikosti (WebP, jinak JPEG), editor ověří typ a rozměr z hlavičky
  souboru a uloží je do repa webu pod jménem z otisku obsahu.
- Smazaná položka, která už je na webu, zůstane v datech se `smazano` a generátor z ní udělá stránku
  „už není v nabídce“ s `noindex`. Deploy nic nemaže, odkazy z vyhledávání tak nevedou na 404.
- `[deploy] media`: editor (`cms-deploy cms`) smí nasadit i soubory podle těchto globů, ale jen nové.
  Změněný soubor dál čeká na plný deploy.
- Stránky v podsložkách (`kusy/<id>`): slug s lomítkem v editoru, publikaci i manifestu.
- Journal umí smazat soubor, publikace sloučí smazání s `main` (konflikt, když se soubor v `main`
  mezitím změnil).

## 0.2.0 (2026-12-05)

Editor textovou úpravu neodmítá kvůli obsahu, o textu rozhoduje majitel webu. Rozhraní adaptéru 1,
co v adaptéru upravit, píše `UPGRADING.md`.

- Pevný prvek (číslo z dat, ikona, obrázek) jde v bloku smazat i zdvojit. Smazaný zmizí ze zdroje
  celý i se značkou, build ho pak nedoplní.
- Pole SEO, údaje o vás a Další texty (alt, title…) jdou vyprázdnit. Prázdný alt zůstane v panelu Další
  texty k doplnění. Znaky `<` a `>` v Dalších textech a v Najít a nahradit se uloží jako text.
- Kontrola webu (`Site.check`) při uložení, nahrazení a zahození jen varuje: úprava se uloží a toast
  řekne, co kontrola hlásí. Uložení zastaví jen build, který spadl (`SiteError`).
- Ruční přepis: text, který bere build z dat nebo ze skriptu a editor ho tam zapsat neumí (zamčená
  oblast, prvek zamčený adaptérem, text, který build skládá, smazaný pevný prvek v textu z dat), se
  uloží přímo do stránky s atributem `data-cms-pin` (`adapter.PIN`). Poprvé se potvrzuje. Totéž
  v panelu Další texty (zamčená oblast, generovaná stránka).
- Kontrola na webu po deployi ověřuje jen, že stránky z úprav vrací 200. Text na webu neporovnává
  (dřív hlásila chybu i u textu, který build oprávněně doplnil, třeba o číslo z dat).
- Zamčené zůstává jen to, co chrání soubory a bezpečnost: změněná stránka, build, který spadl,
  rozbitá struktura stránky, odkaz na `javascript:`, owner stránka bez odemčení a role.

## 0.1.1 (2026-11-26)

Opravná verze, rozhraní adaptéru 1 beze změny.

- Sladění checkoutu (`gitsync.py`) po merge, který zapsal strom i index na cíl, ale nepřesunul HEAD:
  nové soubory z cíle zůstaly jen v indexu a na disku chyběly. Překryté cesty se teď před posunem vrací
  na HEAD i v indexu.
- Automatická údržba gitu (`gc.autoDetach`, `maintenance.autoDetach`) běží v `gitsync.py`
  i `deploy.py` v popředí. Na pozadí zamykala refy souběžnému merge.

## 0.1.0 (2026-10-17)

První verze, rozhraní adaptéru 1.

- Editor textů statického webu v gitu: úprava klikem ve stránce, v šablonách hlavičky a patičky
  a v hodnotách datových souborů JSON. Dále panel SEO (title, description, JSON-LD, údaje o firmě),
  panel Další texty, popisky obrázků, Najít a nahradit, Vrátit a Zahodit.
- Owner stránky jsou zamčené, dokud je admin neodemkne. Sdílená změna menu, patičky nebo hodnoty
  z dat, která owner stránku mění, se potvrzuje zaškrtnutím.
- Publikovat: úpravy se sloučí s `main`, build a commit proběhnou v dočasném worktree, pak push
  a deploy.
- Editor běží lokálně bez přihlášení, nebo jako služba za reverse proxy s přihlášením ze souboru
  uživatelů (`editor.py`, `login.py`, návod `INSTALACE.md`).
- Deploy z gitu (`deploy.py`) do složky, přes rsync nebo sftp: zapisuje jen změněné soubory, odkazům
  na CSS a JS dává `?v=` podle obsahu a před zápisem kontroluje stránky. Umí poslat IndexNow.
- Sladění checkoutu editoru s větví (`gitsync.py`) a report pokrytí textů (`coverage.py`).
- Ukázkový web v `example/` s návodem pro Claude Code (`CLAUDE.md`, skilly `stranky-webu`
  a `nastaveni-webu`).
- Kontrola rozhraní adaptéru při startu (`contract` ve třídě `Site`, `UPGRADING.md`).
