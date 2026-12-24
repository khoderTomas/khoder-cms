# Web s Khoder CMS: pravidla pro Claude Code

Šablona z ukázkového webu Khoder CMS. Oddíl „O webu“ přepište na svůj web, ostatní platí pro každý web
postavený z ukázky.

## O webu

Ukázkový web smyšleného truhlářství: úvod, Co vyrábíme (s FAQ), O dílně, Kontakt, Ochrana osobních
údajů, 404 a Hotové kusy (výpis a stránka každého kusu z kolekce v `content/kusy.json`). Kus s cenou jde
koupit a zaplatit kartou: Objednávka, Objednávka přijata, Obchodní podmínky a Odstoupení od smlouvy. Na ostatní
slouží formulář poptávky na stránce Kontakt. Návštěvnost měří Google Analytics a Google Ads, až když to návštěvník povolí.
Ruční HTML česky, údaje firmy v `content/site.json`. Tady popište svůj web: komu je určený, jakým tónem
píše a co se na něm mění nejčastěji. Prodej, poptávky nebo měření, které web nechce, odebere skill `nastaveni-webu`.

## Jak web funguje

Stránky ve `www/` jsou ruční HTML. Texty v nich mění správce webu v editoru Khoder CMS (klik do textu,
panel SEO) a vy v kódu. Editor najde jen text, který stojí v HTML stránky, v šabloně hlavičky nebo
patičky (`content/partials/`) nebo v datech webu (`content/site.json`). Text jinde (JavaScript, CSS,
obrázek) správce sám nezmění, musí za vámi.

```
cms.toml               nastavení: složka stránek, manifest, adresa webu, adaptér, build, deploy
www/                   stránky (zdroj i výstup buildu), obrázky, styly; nasazuje se celá složka
content/pages.json     manifest stránek: každé HTML ve www/ v něm musí být
content/site.json      údaje firmy (business) a jejich přepisy po stránkách (pages)
content/partials/      hlavička, patička a lišta souhlasu, společné pro všechny stránky
content/kusy.json      kolekce Hotové kusy: kusy s poli, fotkami a stavem (spravuje je panel editoru)
content/doprava.json   způsoby dopravy: název, cena, nejvyšší hmotnost (mění je správce v Objednávkách)
content/mereni.json    identifikátory měření a režim souhlasu (mění je správce v panelu Měření)
www/prodej/            PHP část prodeje a prodej.js, kopie z motoru (needitovat, píše ji build)
www/poptavky/          PHP část poptávek, kopie z motoru (needitovat, píše ji build)
www/mereni/            skripty a PHP část měření, kopie z motoru (needitovat, píše ji build)
build/web.py           kroky buildu a kontroly (jediné místo, editor je pouští při každém uložení)
build/build.py         build a kontrola celého webu
build/sitemap.py       www/sitemap.xml ze stránek bez noindex
build/kusy.py          generátor stránek kolekce: www/hotove-kusy.html a www/kusy/<id>.html
build/cms_adapter.py   adaptér: co editor o tomhle webu potřebuje vědět
cms/                   motor Khoder CMS (needitovat, nová verze přes git subtree pull, cms/UPGRADING.md)
```

## Příkazy

Python 3.12 nebo novější, jen standardní knihovna (`python --version`, na Linuxu a macOS `python3`).
Na 3.11 motor nepřečte části f-stringů (PEP 701): Debian 12 nestačí, Debian 13 nebo Ubuntu 24.04 ano.

```
python build/build.py                    build a kontrola, chyba = exit 1
python build/build.py --verify           jen kontrola
python build/sitemap.py                  sitemapa
python cms/coverage.py                   kolik textu jde upravit klikem a co je zamčené
python cms/deploy.py deploy --dry-run    co by se nasadilo (z commitu na origin/main)
```

## Před každým commitem

1. `python build/build.py` končí `BUILD OK`. Chyby píše po stránkách. Co plní build (obsah mezi
   značkami PARTIAL, blok `LocalBusiness`, údaje `data-site`), opravte v šabloně nebo v datech, ne ve
   stránce.
2. `python build/sitemap.py`, když přibyla nebo ubyla stránka nebo se změnil `noindex`.
3. `python cms/coverage.py`: oddíl „Zamčený viditelný text podle důvodu“ je prázdný. Každý zámek
   v něm je text, který správce nezmění (postup opravy ve skillu `stranky-webu`).

## Pravidla, aby texty zůstaly editovatelné

- **Text jen v HTML, šablonách a datech.** Nikdy v JavaScriptu (`textContent`, `innerHTML`,
  `document.title`, řetězce ve skriptu), v CSS (`content:`), v atributech `data-*` ani v obrázku.
  Skript webu smí přepínat třídy a atributy, text bere z HTML.
- **Text nestojí volně vedle bloků.** `<div>Úvod <p>Odstavec</p></div>` editor zamkne. Každý text
  patří do vlastního prvku (`p`, `li`, nadpis, `a`, `span`).
- **Údaj z dat se nepíše ručně.** Telefon, e-mail, adresu a další údaje firmy nese prvek
  `<a>`, `<span>` nebo `<p>` s atributem `data-site`, třeba `<a data-site="telephone" href="tel:">`.
  Build doplní text i `href` z `content/site.json`, v editoru je to počítaný text.
- **Hlavička, patička a lišta souhlasu jen v `content/partials/`.** Stránka má značky `<!-- PARTIAL:header -->`
  a `<!-- /PARTIAL:header -->` (stejně `consent` a `footer`) na vlastních řádcích bez odsazení a build mezi ně
  vloží šablonu. Obsah mezi značkami ve stránce neměňte, build ho přepíše.
- **Meta v pevném tvaru:** nejdřív `name` nebo `property`, pak `content`, uvozovky dvojité, třeba
  `<meta name="description" content="…">` nebo `<meta property="og:title" content="…">`. V jiném
  tvaru je nenajde panel SEO ani kontrola.
- **JSON-LD** jen jako `<script type="application/ld+json">`. Blok s `"@type": "LocalBusiness"` plní
  build z `content/site.json`, ručně ho neměňte. Texty jiných typů ukazuje panel SEO, jen když jsou
  v `LD_ALLOW` v `build/cms_adapter.py`.
- **FAQ** jako `<details class="faq-item">` se `<summary>` (otázka) a `<div class="faq-body">`
  (odpověď) a na téže stránce blok `FAQPage` v JSON-LD se stejnými otázkami ve stejném pořadí.
- **Obrázek** vždy s `alt`, `width` a `height`.
- **Nová stránka** = soubor ve `www/` a položka v `content/pages.json`, se značkami lišty, hlavičky a patičky
  a s vlastním title a description. Její typ pro měření patří do `PAGE_TYPES` v `build/web.py`.
- Stránky a šablony v UTF-8 s konci řádků LF, kontrola CRLF odmítne.
- Pevná mezera po jednopísmenné předložce nebo spojce a mezi číslem a jednotkou (`v&nbsp;Praze`,
  `80&nbsp;km`) jako ve stávajících stránkách. Editor ji při úpravě doplní sám, build ne.

## Prodej

- **Cenu a dopravu píše build.** Prvek s `data-shop` se neupravuje ručně: cena kusu je v `content/kusy.json`
  (panel Hotové kusy), doprava v `content/doprava.json` (přehled Objednávky). Ze stejné stránky čte cenu
  i server, takže zákazník platí to, co vidí.
- **Všechny hlášky objednávky stojí v HTML.** Skript `prodej.js` je jen ukazuje a skrývá podle atributů
  `data-prodej…` a jmen polí (`name`). Text změňte klidně, atributy a jména nechte. Co znamenají, popisuje
  hlavička `www/prodej/prodej.js`.
- **Texty tlačítek předepisuje zákon:** „Objednat a zaplatit“ s částkou (§ 1826a občanského zákoníku),
  „Odstoupit od smlouvy“ a „Potvrdit odstoupení od smlouvy“ (§ 1830a). Neměňte je.
- **Klíče a hesla do repa nepatří.** Klíče Stripe a Zásilkovny a heslo k poště jsou jen v nastavení na
  serveru (`cms/INSTALACE.md` § 6).
- **Zkouška u sebe:** `python cms/tests/shop_world.py --root .` spustí kopii webu s falešným Stripem,
  Zásilkovnou a poštou a k ní editor. Nákup jde projít až po přehled objednávek, ven nic neodejde.
  Potřebuje PHP 8.3+.

## Poptávky

- Formulář je ve `www/kontakt.html`, posílá ho `www/assets/poptavka.js` na `www/poptavky/api.php`. Poptávky vyřizuje
  správce v editoru (Poptávky), upozornění mu chodí e-mailem.
- Pole formuláře jsou zároveň v `[inquiries] fields` v `cms.toml`. Pole, které tam není, server zahodí.
- **Hlášky stojí v HTML**, skript je jen ukazuje podle `data-poptavka-message` a `data-poptavka-field`. Text změňte
  klidně, atributy a jména polí nechte.
- `keep_months` v `cms.toml` a lhůta v Ochraně osobních údajů musí být stejné.
- Zkouška u sebe je společná s prodejem (`shop_world.py` výš), heslo k poště patří jen na server
  (`cms/INSTALACE.md` § 7).

## Měření

- **Blok mezi `<!-- Google Tag Manager -->` a `<!-- End Google Tag Manager -->` píše build**, ručně ho neměňte. Identifikátory
  jsou v `content/mereni.json` a mění je správce v panelu Měření.
- **Nic dalšího od Googlu ani jiných měřicích služeb do stránek nevkládejte**, ani `gtag.js` nebo Meta Pixel. Build to
  odmítne, stejně jako písmo, mapu nebo video, které by se z cizí domény načetly bez souhlasu.
- **Texty lišty a zásad** jsou v HTML (`content/partials/consent.html`, `www/ochrana-osobnich-udaju.html`) a měnit je jde
  v editoru. Atributy `data-mereni`, `data-mereni-choice`, `data-mereni-purpose` a `data-mereni-for` nechte. Odstavec
  s `data-mereni-for` ukáže build jen webu, který opravdu měří to, o čem odstavec mluví. Tlačítka Povolit a Odmítnout jsou
  stejně výrazná, nechte je tak.
- **Změnil se smysl souhlasu** (další příjemce, jiný účel)? V panelu Měření zvolte Zeptat se znovu.
- **Měřicí atributy:** `data-mereni-cta="<název>"` na důležité výzvě, `data-mereni-form="<název>"` na formuláři.
  Kliknutí na telefon a e-mail se počítá samo.
- **Zkouška:** `?mereni=ladeni` za adresou stránky ukáže každou událost i to, co na ní nesedí, `?mereni=konec` panel zavře.

## Kam sahat opatrně

- `build/cms_adapter.py` zná třídy menu (`.nav-toggle`, `.site-nav`, `is-open`, šířka 760 px) a rámy
  `.site-header__inner` a `.site-footer__inner`. Kdo je přejmenuje v šabloně nebo CSS, změní je i tady.
- `build/web.py` pouští build i editor. Nový krok buildu znamená i úpravu adaptéru (skill `stranky-webu`).
- `www/assets/img/`: fotky ukázky vytvořila AI. Nahraďte je fotkami vlastních zakázek ve stejných dvou
  šířkách.
- Kolekce Hotové kusy (`[collections.kusy]` v `cms.toml`): kusy přidává, mění a maže správce v panelu
  editoru, fotky ukládá do `www/foto/kusy/`. Stránky kusů a výpis jsou generované (`build/kusy.py`),
  ručně je neupravujte. Kus se `"smazano"` v `content/kusy.json` nemažte: jeho stránka už je na webu
  a generátor z ní dělá stránku „už není v nabídce“ s noindex. Atribut `data-kus` nechte i při změně vzhledu
  stránky kusu nebo karty, editor podle něj ukáže, kde které pole je.
- Stránka s `"kind": "owner"` v `content/pages.json` (tady ochrana osobních údajů a obchodní podmínky) je
  v editoru zamčená, dokud ji admin neodemkne. V kódu se upravuje normálně. Obchodní podmínky ukázky jsou
  vzor, pro svůj web si je nechte zkontrolovat.

## Podrobné postupy

- Skill `stranky-webu`: nová stránka, sekce, FAQ, obrázek, údaj z dat, JSON-LD, čtení reportu pokrytí.
- Skill `nastaveni-webu`: vlastní web z ukázky, `cms.toml`, údaje firmy, adaptér, deploy, prodej, poptávky a měření.

V repu motoru Khoder CMS je tenhle web ukázkou ve složce `example/` a motor leží o složku výš: místo
`cms/…` tam platí `../…` a pokrytí se pouští jako `python ../coverage.py --root .`.
