# Změny

Verze se řídí [sémantickým verzováním](https://semver.org/lang/cs/). Do verze 1.0 může nová vedlejší
verze (0.x.0) změnit rozhraní adaptéru nebo `cms.toml`. Co pak v adaptéru upravit, píše `UPGRADING.md`.
Opravná verze (0.x.y) rozhraní nemění.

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
