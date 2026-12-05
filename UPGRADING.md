# Převzetí a aktualizace

V repu webu je motor složka `cms/`, převzatá z vydané verze jako `git subtree`. Ve webu se `cms/`
neupravuje, další aktualizace by takovou úpravu přepsala. Co je specifické pro web, patří do adaptéru
(`[editor] adapter` v `cms.toml`) a do buildu webu. Chybu motoru nahlaste v repu Khoder CMS.

Příkazy se pouštějí z kořene repa webu s čistým pracovním stromem. Tag se píše celým jménem.

## První převzetí

```
git subtree add --prefix=cms https://github.com/khoderTomas/khoder-cms.git v0.2.0 --squash
```

Web podle ukázky pak nastaví skill `nastaveni-webu` (`example/.claude/skills/`).

## Aktualizace na novou verzi

1. Vaše verze je první nadpis v `cms/CHANGELOG.md`. Přečtěte si v `CHANGELOG.md` nové verze a níž
   v tomhle souboru jejich oddíly.
2. Stáhněte novou verzi:
   ```
   git subtree pull --prefix=cms https://github.com/khoderTomas/khoder-cms.git v0.2.0 --squash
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
