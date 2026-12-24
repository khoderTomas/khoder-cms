# Ukázkový web

Malý web smyšleného truhlářství postavený tak, aby všechny jeho texty šly upravit v editoru Khoder CMS.
Slouží jako šablona pro vlastní web a zároveň jako testovací web motoru (`tests/test_example.py`). Hotové
kusy s cenou prodává: objednávka, platba kartou a Zásilkovna jsou z modulu prodeje. Formulář na stránce Kontakt
ukládá poptávky, je z modulu poptávek. Lišta souhlasu a datová vrstva jsou z modulu měření, identifikátory v ukázce jsou
smyšlené.

## Co v něm je

```
cms.toml                  nastavení Khoder CMS: kde jsou stránky, adaptér, build, sitemapa, deploy
www/                      stránky webu (ruční HTML), obrázky, styly; nasazuje se celá složka
content/pages.json        manifest stránek: každé HTML ve www/ v něm musí být
content/site.json         údaje o firmě (business) a jejich přepisy po stránkách (pages)
content/kusy.json         kolekce Hotové kusy: kusy s poli, fotkami, stavem a cenou
content/doprava.json      způsoby dopravy k objednávce
content/mereni.json       identifikátory měření a režim souhlasu
content/partials/         hlavička, patička a lišta souhlasu, společné pro všechny stránky
build/web.py              kroky buildu stránky a kontroly (jediné místo pro build i editor)
build/build.py            build a kontrola celého webu
build/kusy.py             generátor stránek kolekce: výpis a stránka každého kusu
build/sitemap.py          www/sitemap.xml ze stránek bez noindex
build/cms_adapter.py      adaptér: co editor o tomhle webu potřebuje vědět
CLAUDE.md                 pravidla pro Claude Code: jak měnit web, aby texty zůstaly editovatelné
.claude/skills/           postupy pro Claude Code: stranky-webu (stránky a texty), nastaveni-webu (nastavení a deploy)
.gitattributes            konce řádků LF i na Windows (kontrola CRLF odmítne)
```

Stránky: úvod, Co vyrábíme (s FAQ), O dílně, Kontakt, Hotové kusy a stránka každého kusu, Ochrana osobních
údajů a Obchodní podmínky (owner stránky, admin je musí před úpravou odemknout), Odstoupení od smlouvy
a mimo sitemapu Objednávka, Objednávka přijata a 404 (noindex).

## Příkazy

Spouštějí se z této složky, stačí Python 3.12+ bez dalších balíčků.

```
python build/build.py            build + kontrola, chyba = exit 1
python build/build.py --verify   jen kontrola
python build/sitemap.py          sitemapa
python ../coverage.py --root .   kolik textu jde upravit klikem (v repu webu: python cms/coverage.py)
```

## Jak build pracuje

Stránky ve `www/` jsou zdroj i výstup: build je přepíše na místě a jen tam, kde nesedí na data. Druhý
běh nic nezmění. Kroky (`build/web.py`):

- **Hlavička, patička a lišta souhlasu.** Stránka má značky `<!-- PARTIAL:header -->` a `<!-- /PARTIAL:header -->`
  (stejně `consent` a `footer`) na vlastních řádcích. Build mezi ně vloží šablonu z `content/partials/` a odkazu na
  stránku samu přidá `aria-current="page"`. Text menu změněný v editoru se zapíše do šablony a propíše na
  všechny stránky.
- **Údaje o firmě v JSON-LD.** Blok `<script type="application/ld+json">` s `"@type": "LocalBusiness"`
  build naplní objektem `business` z `content/site.json`. Název, popis a adresu mění admin v panelu SEO
  (oddíl O vás), kontakty Claude Code v datech.
- **Údaje v textu.** Prvek s `data-site="telephone"`, `"email"` nebo `"address"` dostane hodnotu ze
  `content/site.json`, odkaz i `href`. V editoru je to počítaný text, ručně se nepřepisuje.
- **Prodej.** Stránka kusu K mání s cenou dostane cenu, Koupit a dopravu, stránka objednávky mezi značky
  `<!-- SHOP:doprava -->` způsoby dopravy z `content/doprava.json`. PHP část prodeje kopíruje build z motoru
  do `www/prodej/`. Jak prodej funguje, popisuje README motoru v oddílu Prodej.
- **Poptávky.** PHP část formuláře kopíruje build z motoru do `www/poptavky/`, pole bere z `[inquiries]` v
  `cms.toml`. Popisuje je README motoru v oddílu Poptávky.
- **Měření.** Do hlavičky stránky zapíše build její typ (`PAGE_TYPES` v `build/web.py`) a identifikátory
  z `content/mereni.json`, ke kartám výpisu a stránce kusu i položku. Skripty a PHP část kopíruje z motoru do
  `www/mereni/`. Popisuje je README motoru v oddílu Měření.

Kontrola hlídá, že stránka odpovídá datům a projde SEO: `lang`, title do 70 znaků a description do 170,
obojí na každé stránce jiné, jeden `h1`, canonical a `og:url` na adresu stránky (kromě noindex), `og:title`
a `og:description`, platné JSON-LD, FAQPage se stejným počtem otázek jako `<details class="faq-item">`,
obrázky s `alt`, `width` a `height`, interní odkazy na existující stránky a soubory a odkazy `tel:`
a `mailto:` podle `content/site.json`. Stejnou kontrolou projde každé uložení v editoru.

## Vlastní web z ukázky

1. Obsah složky zkopírujte do kořene repa webu i se skrytými soubory (`.claude/`, `.gitattributes`,
   `.gitignore`) a motor do něj jako `cms/` z vydané verze (`git subtree add`, postup v `UPGRADING.md`
   motoru). Větev webu je `main`, deploy jinou nenasadí. Claude Code pak v repu najde `CLAUDE.md`
   a oba skilly, podrobný postup je ve skillu `nastaveni-webu`. V `CLAUDE.md` přepište oddíl „O webu“.
2. V `cms.toml` nastavte adresu webu (`[deploy] site`, z ní build počítá canonical a sitemapu),
   v `content/site.json` údaje firmy a v `build/cms_adapter.py` název webu v `TITLE_SUFFIX`. Obsah
   `content/mereni.json` nahraďte prázdným objektem `{}`: identifikátory v ukázce jsou smyšlené a vlastní vyplní
   správce v panelu Měření.
3. Barvy, písmo a zaoblení jsou proměnné na začátku `www/assets/style.css`, každá barva má hodnotu pro
   světlý i tmavý režim. Písmo Archivo leží ve `www/assets/fonts/` (licence OFL), web nic nestahuje odjinud.
   Fotky ve `www/assets/img/` vytvořila AI: nahraďte je fotkami vlastních zakázek ve stejných dvou šířkách.
4. Texty pište do HTML, nikdy do JavaScriptu: editor je najde jen ve stránce, v šablonách a v datech.
5. Novou stránku přidejte do `www/` i do `content/pages.json`, se značkami lišty, hlavičky a patičky, a spusťte
   build.
6. Prodej, poptávky a měření nastavte podle stejnojmenných oddílů ve skillu `nastaveni-webu`, nebo je podle nich
   odeberte. Obchodní podmínky a zásady ochrany osobních údajů jsou vzor, nechte si je pro svůj web zkontrolovat.

Editor se pouští z kořene repa webu: lokálně `python cms/editor.py` (http://127.0.0.1:8765, bez
přihlášení), na serveru jako služba s přihlášením a HTTPS podle `cms/INSTALACE.md`.
