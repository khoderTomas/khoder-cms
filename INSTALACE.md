# Instalace editoru

Editor webu Khoder CMS běží jako služba na vašem serveru (VPS). Má vlastní adresu s HTTPS, přihlášení
ze souboru uživatelů a tlačítko Publikovat: úpravy sloučí s větví `main`, udělá build, commit a push do
gitu a commit nasadí na web. Bez serveru jde editor pustit i na vlastním počítači (§ Lokální režim).

Návod počítá s webem založeným podle ukázky (`cms/` v repu webu, `cms.toml` v kořeni, skill
`nastaveni-webu`) a s repem na GitHubu; jinde se liší jen nastavení klíčů v repu. Příklady používají
doménu `mojedilna.cz`, repo `git@github.com:vas-ucet/mojedilna.git` a soubory z `cms/install/`:

```
cms/install/cms-editor.service   systemd služba editoru
cms/install/editor.env           proměnné služby
cms/install/Caddyfile            web a editor za HTTPS
cms/install/github-deploy.yml    deploy po pushi do main (GitHub Actions)
cms/install/php-prodej.conf      PHP pro prodej, poptávky a měření (jen web s [shop], [inquiries] nebo [measurement])
cms/install/prodej.php           nastavení prodeje na serveru: klíče, pošta, evidence
cms/install/poptavky.php         nastavení poptávek na serveru: pošta, evidence
cms/install/mereni.php           nastavení měření na serveru: evidence
```

## Jak to do sebe zapadá

```
prohlížeč ──HTTPS──> Caddy ──> 127.0.0.1:8765 editor (uživatel cms, checkout /home/cms/web)
                       │              │ push do main            │ ssh web@127.0.0.1 deploy <sha>
                       │              v                         v
                       │            GitHub <──── fetch ──── cms-deploy (uživatel web)
                       │                                        │
                       └── www.mojedilna.cz <── /var/www/mojedilna
```

- **Uživatel `cms`** spouští editor. Smí pushnout do repa (deploy key se zápisem), do složky webu
  zapisovat nesmí.
- **Uživatel `web`** vlastní složku webu a nasazuje přes `cms-deploy` vždy commit z `origin/main`.
  Editor ho volá přes ssh klíčem s vynuceným příkazem `cms-deploy cms`: ten nasadí jen HTML, sitemapy
  a nové fotky kolekce (`[deploy] media`), podle pravidel z posledního plného deploye. Commit z editoru tak nezmění, co a kam se nasazuje.
- **Caddy** vydá certifikáty, servíruje web ze složky deploye a pouští ven editor, který sám poslouchá
  jen na `127.0.0.1`.

Web může ležet i jinde, třeba na hostingu bez shellu. Pak ho `cms-deploy` nasazuje přes `rsync` nebo
`sftp` (§ Web na jiném serveru).

## Požadavky

- VPS s Debianem 13 nebo Ubuntu 24.04 a přístupem přes `sudo`. Editor potřebuje Python 3.12 nebo
  novější (`python3 --version`), jen standardní knihovnu. Debian 12 má Python 3.11 a nestačí.
- Balíčky `git` a `caddy` (`sudo apt install git caddy`), pro web na jiném serveru i `rsync`.
- DNS: `www.mojedilna.cz`, `mojedilna.cz` a `editor.mojedilna.cz` míří na IP serveru, porty 80 a 443
  jsou otevřené. Přes ně Caddy získá certifikáty.
- Repo webu podle ukázky: `python build/build.py` končí `BUILD OK` a `cms.toml` má v `[deploy] site`
  adresu webu.

## 1. Uživatelé a složka webu

```
sudo useradd --create-home --shell /bin/bash web
sudo useradd --create-home --shell /bin/bash cms
sudo install -d -o web -g web -m 755 /var/www/mojedilna
```

Účty nemají heslo. Pracuje se v nich přes `sudo -iu web` a `sudo -iu cms`, ssh jen klíčem.

## 2. Deploy webu (uživatel web)

Všechny příkazy kroku jako `web` (`sudo -iu web`).

1. **Klíč pro čtení repa.**
   ```
   install -d -m 700 ~/.ssh
   ssh-keygen -t ed25519 -N "" -C "web cms-deploy" -f ~/.ssh/github_read
   ssh-keyscan github.com >> ~/.ssh/known_hosts
   cat ~/.ssh/github_read.pub
   ```
   Na GitHubu v repu webu: Settings › Deploy keys › Add deploy key, vložte veřejný klíč a **Allow write
   access nezaškrtávejte**.
2. **Repo jen ke čtení.**
   ```
   install -d -m 700 ~/cms
   git -c core.sshCommand="ssh -i ~/.ssh/github_read -o IdentitiesOnly=yes" clone --bare git@github.com:vas-ucet/mojedilna.git ~/cms/repo.git
   git --git-dir ~/cms/repo.git config core.sshCommand "ssh -i ~/.ssh/github_read -o IdentitiesOnly=yes"
   ```
3. **Spouštěč.**
   ```
   install -d ~/bin
   git --git-dir ~/cms/repo.git show main:cms/bin/cms-deploy > ~/bin/cms-deploy
   chmod 755 ~/bin/cms-deploy
   ```
4. **Cíl v `cms.toml`.** U sebe v repu webu nastavte složku webu na serveru, pak commit a push do `main`:
   ```toml
   [deploy.target]
   kind = "local"
   path = "/var/www/mojedilna"
   ```
5. **První deploy.**
   ```
   ~/bin/cms-deploy dry-run
   ~/bin/cms-deploy deploy
   ```
   `dry-run` vypíše, co by se nasadilo, `deploy` končí řádkem `OK: Deployed version …`. Druhý `deploy`
   hlásí `Změněno: 0 souborů`.

Plný deploy (`cms-deploy deploy`) bere `cms/deploy.py` a `cms.toml` z nasazovaného commitu a po úspěchu
je připne do `~/cms/pin/`. Režim `cms`, který volá editor, pouští jen připnutou verzi. Změnu cíle nebo
pravidel v `cms.toml` proto nasaďte plným deployem, ručně nebo po pushi (§ Deploy po pushi). Stav ukáže
`~/bin/cms-deploy status`, starší commit z `main` nasadí `~/bin/cms-deploy rollback <sha>`.

## 3. Editor (uživatel cms)

Příkazy jako `cms` (`sudo -iu cms`), kromě řádků se `sudo`, ty pouští správce serveru.

1. **Deploy key se zápisem.** Editor pushuje publikace do `main`.
   ```
   install -d -m 700 ~/.ssh
   ssh-keygen -t ed25519 -N "" -C "editor webu" -f ~/.ssh/github_write
   ssh-keyscan github.com >> ~/.ssh/known_hosts
   printf 'Host github.com\n  IdentityFile ~/.ssh/github_write\n  IdentitiesOnly yes\n' >> ~/.ssh/config
   cat ~/.ssh/github_write.pub
   ```
   Na GitHubu: Settings › Deploy keys › Add deploy key a **zaškrtněte Allow write access**. Když má
   `main` pravidla, která vyžadují pull request, přidejte v rulesetu do Bypass list položku Deploy keys.
   Jinak publikace skončí hláškou „Verzi se nepodařilo uložit, nic se nepublikovalo“.
2. **Checkout a data.**
   ```
   git clone git@github.com:vas-ucet/mojedilna.git ~/web
   install -d -m 700 ~/data ~/data/journal ~/data/work
   ```
3. **Klíč pro deploy.** Editor volá `cms-deploy` jako `web` přes ssh na `127.0.0.1`.
   ```
   ssh-keygen -t ed25519 -N "" -C "editor cms-deploy cms" -f ~/.ssh/cms_deploy
   printf 'Host 127.0.0.1\n  User web\n  IdentityFile ~/.ssh/cms_deploy\n  IdentitiesOnly yes\n' >> ~/.ssh/config
   ssh-keyscan -t ed25519 127.0.0.1 >> ~/.ssh/known_hosts
   ```
   Správce přidá klíč uživateli `web` s vynuceným příkazem:
   ```
   sudo install -d -o web -g web -m 700 /home/web/.ssh
   echo "command=\"/home/web/bin/cms-deploy cms\",restrict,from=\"127.0.0.1\" $(sudo cat /home/cms/.ssh/cms_deploy.pub)" | sudo tee -a /home/web/.ssh/authorized_keys
   sudo chown web:web /home/web/.ssh/authorized_keys
   sudo chmod 600 /home/web/.ssh/authorized_keys
   ```
   Zkouška jako `cms`: `ssh -n web@127.0.0.1 status` vypíše stav deploye a
   `ssh -n web@127.0.0.1 "sh -c id"` skončí `CHYBA: režim cms umí jen deploy, dry-run a status`.
4. **Publikace v `cms.toml`.** U sebe v repu webu doplňte do sekcí, commit a push do `main`:
   ```toml
   [editor]
   local_publish = false                          # lokální editor nepublikuje, odkáže na server
   publish_url = "https://editor.mojedilna.cz"

   [publish]
   deploy_ssh = "web@127.0.0.1"                   # ssh na cms-deploy s vynuceným příkazem
   ```
   Na serveru pak `git -C ~/web pull`. Cíl ssh jde zadat i proměnnou `CMS_DEPLOY_SSH` v `editor.env`,
   ta má přednost.
5. **Uživatelé editoru.**
   ```
   python3 ~/web/cms/editor.py user jana --users ~/data/users.json --role admin --name "Jana Nováková" --email jana@mojedilna.cz
   ```
   Heslo se zadává dvakrát a skrytě, musí mít aspoň 12 znaků. Jméno a e-mail jsou autor commitu
   publikace. Role `admin` smí navíc upravit celý zdroj stránky a odemknout owner stránku, role
   `editor` všechno ostatní včetně Publikovat. Heslo změní `--password`, uživatele smaže `--delete`.
   Editor soubor uživatelů načte znovu sám. Změna hesla nebo smazání uživatele jeho přihlášení ukončí.
6. **Proměnné služby.**
   ```
   install -m 600 ~/web/cms/install/editor.env ~/editor.env
   ```
   V `~/editor.env` nastavte `CMS_URL` na adresu editoru (`https://` a bez cesty). `CMS_USERS` je
   soubor uživatelů, `CMS_SESSIONS` databáze přihlášení (díky ní restart nikoho neodhlásí),
   `CMS_JOURNAL` neodeslané úpravy mimo checkout, `CMS_WORK` dočasné worktree publikace a `CMS_SYNC_S`
   interval, po kterém editor stáhne `main`. Popis všech proměnných je v hlavičce `cms/editor.py`.
7. **Služba.**
   ```
   sudo install -m 644 /home/cms/web/cms/install/cms-editor.service /etc/systemd/system/
   sudo systemctl daemon-reload
   sudo systemctl enable --now cms-editor
   sudo journalctl -u cms-editor -n 20
   ```
   V logu má být `Editor webu -> 127.0.0.1:8765 za https://editor.mojedilna.cz`. Bez platného souboru
   uživatelů, nebo když `CMS_URL` nezačíná `https://`, služba nenastartuje a důvod je v logu.

## 4. HTTPS a reverse proxy (Caddy)

```
sudo install -m 644 /home/cms/web/cms/install/Caddyfile /etc/caddy/Caddyfile
sudo nano /etc/caddy/Caddyfile
sudo systemctl reload caddy
```

V `Caddyfile` přepište domény a složku webu. Caddy sám získá certifikáty Let's Encrypt a obnovuje je.
Web servíruje ze složky deploye s odkazy bez `.html` a se stránkou `404.html`, `mojedilna.cz`
přesměruje na `www`.

Editoru Caddy posílá hlavičku `X-Real-IP` se skutečnou adresou klienta. Podle ní editor brzdí hádání
hesel: po 5 špatných pokusech z jedné adresy ji na 15 minut zablokuje. Bez té hlavičky by editor viděl
všechny klienty jako `127.0.0.1` a jeden útočník by přihlášení zablokoval všem.

**nginx místo Caddy** (třeba s CloudPanelem): vhost editoru s certifikátem (certbot) a

```
location / {
    proxy_pass http://127.0.0.1:8765;
    proxy_set_header Host $host;
    proxy_set_header X-Real-IP $remote_addr;
    client_max_body_size 5m;
}
```

Web pak `root /var/www/mojedilna;`, `try_files $uri $uri.html $uri/index.html =404;` a `error_page 404 /404.html;`.

## 5. Zkouška

- `curl -s https://editor.mojedilna.cz/health` vrátí `ok`.
- `https://editor.mojedilna.cz` v prohlížeči přesměruje na přihlášení a po přihlášení ukáže seznam stránek.
- Malá úprava textu a Publikovat: kroky Načtení cizích změn, Sestavení a kontrola stránek, Mapa webu
  pro vyhledávače, Uložení verze, Nahrání na web a Kontrola na webu skončí zeleně a commit je v `main` na GitHubu.

## 6. Prodej (jen web s `[shop]`)

Objednávky, platby a zásilky obsluhuje PHP část, kterou build zkopíroval do složky webu `prodej/`
(README § Prodej). Kdo k čemu může:

- **Uživatel `prodej`** spouští PHP. Složku webu jen čte, zapisuje do `/var/lib/prodej`: evidence
  objednávek s osobními údaji zákazníků a log chyb.
- **Klíče a hesla** drží `/var/www/mojedilna.prodej.php` vedle složky webu. V gitu ani v editoru nejsou.
- **Editor** čte objednávky přes `https://www.mojedilna.cz/prodej/sprava.php` s tokenem, který zná jen on
  a tohle nastavení.

Na webu, který už někdo navštěvuje, udělejte kroky 1 až 6 dřív, než prodej nasadíte. Tlačítko Koupit by
jinak vedlo k objednávce, kterou server nepřijme.

1. **PHP.** Stačí verze z distribuce, nejméně 8.3.
   ```
   sudo apt install php-fpm php-cli php-sqlite3 php-curl php-mbstring php-xml cron
   sudo useradd --system --user-group --home-dir /var/lib/prodej --shell /usr/sbin/nologin prodej
   sudo install -d -o prodej -g prodej -m 700 /var/lib/prodej
   V=$(php -r 'echo PHP_MAJOR_VERSION, ".", PHP_MINOR_VERSION;')
   sudo install -m 644 /home/cms/web/cms/install/php-prodej.conf /etc/php/$V/fpm/pool.d/prodej.conf
   sudo systemctl restart php$V-fpm
   ```
   S nginx před restartem přepište v `prodej.conf` `listen.owner` a `listen.group` na `www-data`.
2. **Web server.** V `/etc/caddy/Caddyfile` odkomentujte čtyři řádky prodeje (starší soubor je nemá, vezměte
   je z `cms/install/Caddyfile`) a pusťte `sudo systemctl reload caddy`. V nginx patří do vhostu webu,
   před obecné `location ~ \.php$`:
   ```nginx
   location ~ ^/prodej/(api|oznameni|sprava|uklid)\.php$ {
       include fastcgi_params;
       fastcgi_param SCRIPT_FILENAME $document_root$fastcgi_script_name;
       fastcgi_pass unix:/run/php/prodej.sock;
   }
   location ~ ^/prodej/(lib/|web\.php) { return 404; }
   ```
   Z jedné adresy jde za hodinu odeslat 6 objednávek. Stojí-li před webem CDN nebo další proxy, předejte
   PHP skutečnou adresu zákazníka, jinak mají ten limit všichni dohromady. V nginx to umí `real_ip_header`,
   v Caddy `trusted_proxies` a u `php_fastcgi` řádek `env REMOTE_ADDR {client_ip}` (Caddy 2.7 a novější).
3. **Nastavení.** Soubor se jmenuje jako složka webu a leží vedle ní.
   ```
   sudo install -o root -g prodej -m 640 /home/cms/web/cms/install/prodej.php /var/www/mojedilna.prodej.php
   openssl rand -hex 32
   sudo nano /var/www/mojedilna.prodej.php
   ```
   Výstup `openssl` je `token`. Stejný token dostane editor: v `/home/cms/editor.env` nastavte
   `CMS_SHOP_TOKEN=<token>` a pusťte `sudo systemctl restart cms-editor`. `overviewUrl` je adresa přehledu
   v editoru, odkazují na ni e-maily prodejci.
4. **Stripe.** Peníze jdou rovnou na účet prodejce, účet si proto zakládá on. Začněte v sandboxu
   (přepíná se v nabídce účtu), jeho klíče obsahují `_test_`.
   - `secretKey`: na https://dashboard.stripe.com/apikeys **Create secret key**, **Custom permissions**
     a u Checkout Sessions zápis (Write). Nic dalšího klíč nepotřebuje.
   - `webhookSecret`: na https://dashboard.stripe.com/webhooks **Create an event destination**,
     **Your account**, payload **Snapshot** (nabízený Thin nese jen odkaz a prodej ho nečte) a nejnovější
     **API version**. Verze před 2025-03-31 hlásí částku v měně zákazníka a jeho zaplacená objednávka by
     čekala na kontrolu, že částka nesedí. Události `checkout.session.completed`, `checkout.session.async_payment_succeeded`,
     `checkout.session.async_payment_failed`, `checkout.session.expired` a `charge.refunded`. Cíl
     **Webhook endpoint** s adresou `https://www.mojedilna.cz/prodej/oznameni.php?gateway=stripe`. Podpis
     začíná `whsec_` a ukáže ho **Reveal secret**.

   Čím jde platit (karta, Apple Pay, Google Pay), se vybírá ve Stripe v nastavení Payment methods.
5. **Zásilkovna**, když ji web nabízí. I tady má účet prodejce. API klíč a API heslo jsou v klientské
   sekci na https://client.packeta.com/support, odesílatele založíte v Informace o uživateli › Odesílatelé ›
   Nový odesílatel a jeho Označení patří do `eshop`. Zkušební prostředí Zásilkovna nemá, při zkušební
   platbě se proto zásilka nezakládá.

   Posílá-li web hlavičku `Content-Security-Policy`, povolte mapu výdejních míst: `script-src`
   a `connect-src https://widget.packeta.com`, `frame-src https://widget.packeta.com
   https://backup.widget.packeta.com` a `style-src 'unsafe-inline'`.
6. **Pošta.** `mail` je schránka nebo služba s SMTP, spojení se vždy šifruje. `from` musí být adresa, za
   kterou ten server smí posílat (SPF a DKIM domény), jinak potvrzení objednávky skončí ve spamu.
7. **Nasazení a úklid.** Plný deploy (`sudo -iu web /home/web/bin/cms-deploy deploy`) přinese na web stránky
   i PHP. Úklid z cronu opakuje e-maily, které napoprvé neodešly, uvolňuje propadlé rezervace a maže staré
   údaje:
   ```
   sudo -u prodej php /var/www/mojedilna/prodej/uklid.php
   echo '*/5 * * * * prodej php -d error_log=/var/lib/prodej/php.log /var/www/mojedilna/prodej/uklid.php >/dev/null' | sudo tee /etc/cron.d/prodej
   ```
   První příkaz vypíše `"errors":null`. Když nepřečte nastavení nebo neotevře evidenci, napíše proč.
8. **Zkouška.** `curl -s -o /dev/null -w '%{http_code}\n' https://www.mojedilna.cz/prodej/lib/Shop.php`
   vrátí `404`. V editoru přibudou Objednávky a nahoře v nich stojí, co ještě není nastavené. Pak kupte
   kus zkušební kartou `4242 4242 4242 4242` s libovolnou budoucí platností a kódem CVC: stránka poděkuje,
   přijdou oba e-maily a objednávka je v přehledu jako zkušební. Platbu ve Stripe vraťte, objednávka se do
   chvíle stornuje. Tím je vyzkoušené i oznámení.
9. **Ostrý provoz.** Do nastavení patří klíč z ostrého režimu a podpis webhooku, který tam založíte
   znovu, sandbox má svoje. Pak smažte zkušební evidenci, číslování začne od začátku a zkušebně koupené
   kusy půjdou zase koupit:
   ```
   sudo sh -c 'rm /var/lib/prodej/objednavky.sqlite*'
   ```

## 7. Poptávky (jen web s `[inquiries]`)

Formulář na webu přijímá PHP část, kterou build zkopíroval do složky webu `poptavky/` (README § Poptávky).
Poptávku uloží do evidence na serveru a pošle o ní e-mail, správce ji vyřídí v editoru. Uživatel, PHP i složka
`/var/lib/prodej` jsou společné s prodejem a jmenují se tak i na webu, který neprodává.

Na webu, který už formulář má, udělejte kroky 1 až 4 dřív, než nový formulář nasadíte.

1. **PHP.** Stejné jako v § 6, krok 1. Má-li web prodej, je hotové.
2. **Web server.** V `/etc/caddy/Caddyfile` odkomentujte čtyři řádky poptávek (starší soubor je nemá, vezměte
   je z `cms/install/Caddyfile`) a pusťte `sudo systemctl reload caddy`. V nginx patří do vhostu webu,
   před obecné `location ~ \.php$`:
   ```nginx
   location ~ ^/poptavky/(api|sprava|uklid)\.php$ {
       include fastcgi_params;
       fastcgi_param SCRIPT_FILENAME $document_root$fastcgi_script_name;
       fastcgi_pass unix:/run/php/prodej.sock;
   }
   location ~ ^/poptavky/(lib/|web\.php) { return 404; }
   ```
   Z jedné adresy se za hodinu uloží nejvýš 5 poptávek. Za CDN nebo další proxy proto PHP potřebuje
   skutečnou adresu návštěvníka (§ 6, krok 2).
3. **Nastavení.** Soubor se jmenuje jako složka webu a leží vedle ní.
   ```
   sudo install -o root -g prodej -m 640 /home/cms/web/cms/install/poptavky.php /var/www/mojedilna.poptavky.php
   openssl rand -hex 32
   sudo nano /var/www/mojedilna.poptavky.php
   ```
   Výstup `openssl` je `token`, nejméně 32 znaků. Stejný dostane editor: v `/home/cms/editor.env` nastavte
   `CMS_INQUIRIES_TOKEN=<token>` a pusťte `sudo systemctl restart cms-editor`.
4. **Pošta.** `to` jsou adresy, kam chodí upozornění, `mail` schránka nebo služba s SMTP. `from` musí být
   adresa, za kterou ten server smí posílat (SPF a DKIM domény). Odpověď na upozornění jde rovnou zákazníkovi.
   Bez vyplněné pošty se poptávky ukládají dál a editor ukáže, že upozornění nedošlo.
5. **Nasazení a úklid.** Plný deploy (`sudo -iu web /home/web/bin/cms-deploy deploy`) přinese na web formulář
   i PHP. Úklid z cronu opakuje e-maily, které napoprvé neodešly, a maže poptávky starší než `keep_months`:
   ```
   sudo -u prodej php /var/www/mojedilna/poptavky/uklid.php
   echo '*/5 * * * * prodej php -d error_log=/var/lib/prodej/php.log /var/www/mojedilna/poptavky/uklid.php >/dev/null' | sudo tee /etc/cron.d/poptavky
   ```
   První příkaz vypíše `"errors":null`. Když nepřečte nastavení nebo neotevře evidenci, napíše proč.
6. **Zkouška.** `curl -s -o /dev/null -w '%{http_code}\n' https://www.mojedilna.cz/poptavky/lib/Site.php`
   vrátí `404`. Pak pošlete poptávku z webu: stránka poděkuje, přijde e-mail a v editoru je u Poptávek číslo.
   Zkušební poptávku v detailu smažte.

## 8. Měření (jen web s `[measurement]`)

Lištu souhlasu a datovou vrstvu obstará prohlížeč. PHP část, kterou build zkopíroval do složky webu `mereni/`, k tomu
drží doklady o souhlasu, zapisuje zdroj objednávek a poptávek a posílá nákup do Google Analytics (README § Měření).
Uživatel, PHP i složka `/var/lib/prodej` jsou společné s prodejem a poptávkami a jmenují se tak i na webu, který neprodává.

Kroky 1 až 4 udělejte dřív, než návštěvníci uvidí lištu. Souhlas, který se nemá kam zapsat, pak nedoložíte.

1. **PHP.** Stejné jako v § 6, krok 1. Má-li web prodej nebo poptávky, je hotové.
2. **Web server.** V `/etc/caddy/Caddyfile` odkomentujte čtyři řádky měření (starší soubor je nemá, vezměte
   je z `cms/install/Caddyfile`) a pusťte `sudo systemctl reload caddy`. V nginx patří do vhostu webu,
   před obecné `location ~ \.php$`:
   ```nginx
   location ~ ^/mereni/(api|sprava)\.php$ {
       include fastcgi_params;
       fastcgi_param SCRIPT_FILENAME $document_root$fastcgi_script_name;
       fastcgi_pass unix:/run/php/prodej.sock;
   }
   location ~ ^/mereni/(lib/|web\.php) { return 404; }
   ```
   Stojí-li před webem CDN nebo Varnish, cestu `/mereni/` ať neukládá. Odpověď nese cookies jednoho návštěvníka.
3. **Nastavení.** Soubor se jmenuje jako složka webu a leží vedle ní.
   ```
   sudo install -o root -g prodej -m 640 /home/cms/web/cms/install/mereni.php /var/www/mojedilna.mereni.php
   openssl rand -hex 32
   sudo nano /var/www/mojedilna.mereni.php
   ```
   Výstup `openssl` je `token`, nejméně 32 znaků. Stejný dostane editor: v `/home/cms/editor.env` nastavte
   `CMS_MEASUREMENT_TOKEN=<token>` a pusťte `sudo systemctl restart cms-editor`.
4. **Zásady ochrany osobních údajů** musí měření popisovat dřív, než začne: co web ukládá, na jak dlouho, komu údaje
   předává a jak volbu změnit. Vzor je `cms/example/www/ochrana-osobnich-udaju.html`. Build měření nepustí, když
   zásady dál říkají, že web cookies nepoužívá.
5. **Účty Google** zakládá majitel webu a správci dá přístup: kontejner v Google Tag Manageru (cílová platforma Web),
   službu Google Analytics 4 s datovým streamem webu a nepovinně účet Google Ads s konverzními akcemi.
6. **Identifikátory a kontejner.** Plný deploy (`sudo -iu web /home/web/bin/cms-deploy deploy`) přinese na web skripty
   i PHP. V editoru otevřete Měření, na záložce Nastavení vyplňte identifikátory, uložte a publikujte. Tamtéž stáhněte
   kontejner, v Tag Manageru ho nahrajte (Správce › Importovat kontejner, Sloučit a Přepsat konfliktní značky) a verzi
   publikujte. Starší značky, které měří totéž, před publikací smažte, jinak se data započítají dvakrát.
7. **Nastavení účtů.** Co zapnout v Google Analytics a v Google Ads, vypisuje panel. Co jde ověřit zvenku, k tomu ukáže
   Nastavené, nebo Zbývá nastavit. Prodává-li web, vložte v panelu i klíč Measurement Protocolu, nákup pak hlásí server.
8. **Zkouška.** `curl -s -o /dev/null -w '%{http_code}\n' https://www.mojedilna.cz/mereni/lib/Site.php` vrátí `404`.
   V každém vlastním prohlížeči nejdřív jednou otevřete `https://www.mojedilna.cz/?mereni=interni`, vaše návštěvy ani volba
   v liště se do přehledů nezapočítají. Pak otevřete `https://www.mojedilna.cz/?mereni=ladeni`, měření povolte a projděte
   web: panel u každé události ukáže, co nesedí s plánem a co kvůli ní odešlo. `?mereni=konec` ho zavře.

Měření nemá vlastní cron. Co neodešlo, posílá znovu při dalším požadavku a s úklidem prodeje a poptávek.

Posílá-li web hlavičku `Content-Security-Policy`, povolte v ní vedle `'self'` i Google. Ve stránce jsou jen data a soubor
`mereni.js`, takže `'unsafe-inline'` ani otisky měření nepotřebuje:

| Direktiva | Google Analytics | navíc s Google Ads |
|---|---|---|
| `script-src` | `https://www.googletagmanager.com` | `https://www.googleadservices.com https://googleads.g.doubleclick.net https://www.google.com` |
| `connect-src`, `img-src` | `https://www.googletagmanager.com https://*.google-analytics.com https://*.analytics.google.com https://www.google.com` | `https://www.google.cz https://googleads.g.doubleclick.net https://ad.doubleclick.net https://pagead2.googlesyndication.com https://www.googleadservices.com` |
| `frame-src` | | `https://www.googletagmanager.com` |

## 9. Připojení Claude a ChatGPT (nepovinné)

Uživatel editoru si k němu připojí Claude nebo ChatGPT a texty webu pak upravuje i v chatu. Asistent čte stránky, údaje pro
vyhledávače a kolekce a úpravy ukládá jako koncept do Změn. Publikovat neumí, na web je pustí až člověk v editoru. Menu,
patičku, zamčené stránky, údaje o firmě, fotky ani zdroj stránek nezmění a k objednávkám, poptávkám a měření se nedostane,
ani když se připojí admin.

1. **Zapnutí.** V `/home/cms/editor.env` odkomentujte `CMS_MCP=1` a zkontrolujte, že je vyplněné `CMS_SESSIONS`. Bez něj
   drží editor přihlášení jen v paměti a každý restart by asistenta odpojil. Pak:
   ```
   sudo systemctl restart cms-editor
   ```
2. **Adresy.** Asistent potřebuje na adrese editoru cesty `/mcp`, `/oauth/` a `/.well-known/oauth-`. Caddy z § 4 je
   pouští samo. Vhost nginx, který si `/.well-known` nechává pro certifikáty (třeba od CloudPanelu), potřebuje navíc:
   ```
   location ^~ /.well-known/oauth- {
       proxy_pass http://127.0.0.1:8765;
       proxy_set_header Host $host;
       proxy_set_header X-Real-IP $remote_addr;
   }
   ```
3. **Kontrola.** První příkaz vypíše JSON s adresou `https://editor.mojedilna.cz/mcp`, druhý vrátí `401`:
   ```
   curl -s https://editor.mojedilna.cz/.well-known/oauth-protected-resource
   curl -s -o /dev/null -w '%{http_code}\n' -X POST https://editor.mojedilna.cz/mcp
   ```
4. **Připojení.** Každý uživatel si asistenta připojí sám. V seznamu stránek otevře Připojení (vpravo nahoře, na telefonu
   úplně dole), zkopíruje adresu serveru a v Claude nebo v ChatGPT ji přidá jako vlastní konektor. Aplikace pak otevře
   editor, uživatel se přihlásí a klikne na Povolit.
   - Claude přidává vlastní konektory na všech tarifech. V týmovém a firemním ho přidá vlastník účtu, ostatní se jen připojí.
   - ChatGPT je nabízí v tarifech Business, Enterprise a Edu, přidává je správce pracovního prostoru (stav k prosinci 2026).
5. **Zkouška.** Napište asistentovi „Najdi na webu stránku Kontakt a připrav novou větu do prvního odstavce.“ Ukáže znění před
   a po, po vašem souhlasu ho uloží a úprava je ve Změnách se jménem uživatele a poznámkou „přes Claude“.

Připojení skončí po 90 dnech bez použití, po změně hesla, smazáním uživatele nebo tlačítkem Odpojit. Admin vidí a odpojí
připojení všech. Celé se vypíná zakomentováním `CMS_MCP=1` a restartem služby.

## Web na jiném serveru

Když web běží na hostingu, nasazuje ho `cms-deploy` ze serveru editoru přes `rsync` nebo `sftp`. Cíle
a jejich pole popisuje skill `nastaveni-webu` (§ 5 Deploy), cílová složka musí na hostingu existovat.
Klíč k hostingu má uživatel `web`:

```
ssh-keygen -t ed25519 -N "" -C "web hosting" -f ~/.ssh/hosting
ssh-keyscan server-hostingu.cz >> ~/.ssh/known_hosts
printf 'Host server-hostingu.cz\n  User ucet\n  IdentityFile ~/.ssh/hosting\n  IdentitiesOnly yes\n' >> ~/.ssh/config
```

Veřejný klíč `~/.ssh/hosting.pub` vložte do správy hostingu a změnu `[deploy.target]` nasaďte plným
deployem. Z `Caddyfile` pak smažte bloky webu, Caddy pouští jen editor.

**Prodej na hostingu** potřebuje PHP 8.3+ s rozšířeními pdo_sqlite, curl, mbstring, dom, simplexml
a openssl a složku mimo web pro evidenci a nastavení. Nastavení leží vedle složky webu jako
`<složka webu>.prodej.php`, jinou cestu zadá proměnná prostředí `CMS_SHOP_CONFIG`. Místo cronu stačí, když
hosting každých 5 minut otevře `https://www.mojedilna.cz/prodej/uklid.php`. Zbytek platí jako v § 6.

**Poptávky na hostingu** potřebují PHP 8.3+ s rozšířeními pdo_sqlite, mbstring a openssl. Nastavení je
`<složka webu>.poptavky.php`, jinou cestu zadá `CMS_INQUIRIES_CONFIG`, a místo cronu se otevírá `/poptavky/uklid.php`.

**Měření na hostingu** potřebuje PHP 8.3+ s rozšířeními pdo_sqlite, curl a mbstring. Nastavení je
`<složka webu>.mereni.php`, jinou cestu zadá `CMS_MEASUREMENT_CONFIG`. Bez PHP web měří taky, jen z prohlížeče: chybí
doklad o souhlasu, zdroj u objednávek a poptávek a nákup ze serveru.

## Deploy po pushi

Publikovat v editoru nasadí jen HTML, sitemapy a nové fotky kolekce (`[deploy] media`). Změny kódu webu z vašeho počítače (styly, skripty,
nové stránky) nasadí plný deploy: ručně `sudo -iu web /home/web/bin/cms-deploy deploy`, nebo po každém pushi do
`main` workflow `cms/install/github-deploy.yml`:

1. U sebe vyrobte klíč jen pro GitHub Actions:
   `ssh-keygen -t ed25519 -N "" -C "github actions deploy" -f deploy_key`.
2. Na serveru přidejte do `/home/web/.ssh/authorized_keys` řádek s vynuceným příkazem, klíč pak smí jen
   nasadit špičku `main`:
   ```
   command="/home/web/bin/cms-deploy deploy",restrict ssh-ed25519 AAAA… github actions deploy
   ```
3. V repu na GitHubu (Settings › Secrets and variables › Actions) založte secret `DEPLOY_KEY` s obsahem
   souboru `deploy_key`, secret `DEPLOY_KNOWN_HOSTS` s výstupem `ssh-keyscan -t ed25519 <IP serveru>`
   a variable `DEPLOY_SSH` s hodnotou `web@<IP serveru>`. Soubory `deploy_key` a `deploy_key.pub` pak
   u sebe smažte.
4. `cms/install/github-deploy.yml` zkopírujte do `.github/workflows/deploy.yml`, commit a push. Běh
   workflow končí řádkem `OK: Deployed version …`.

Push z editoru workflow spustí taky. Plný deploy pak nic nového nenajde, editor commit už nasadil.

## Lokální režim

Editor jde pustit na vlastním počítači, z kořene repa webu:

```
python cms/editor.py
```

Poslouchá na `http://127.0.0.1:8765`, přihlášení nemá (jste admin) a končí Ctrl+C. Neodeslané úpravy
drží v `.cms/journal`, kterou git ignoruje.

Publikovat sloučí úpravy s `main`, udělá build, commit a push s vaším gitem. Commit pak nasadí podle
`cms.toml`:

- **Web bez editoru na serveru:** `[publish] deploy = "direct"` pouští `cms/deploy.py` z vašeho počítače
  rovnou na `[deploy.target]` (`rsync` nebo `sftp` s vaším ssh klíčem, na Windows jen `sftp`). Stav
  posledního deploye je v `~/.local/state/cms/`.
- **Web s editorem na serveru:** `[editor] local_publish = false` (§ 3, krok 4). Lokální editor Publikovat
  nenabídne a odkáže na `publish_url`. Úpravy z něj zůstanou v pracovní složce, commit a push uděláte
  sami.

## Provoz

- **Aktualizace balíčku.** Novou verzi `cms/` přinese do repa webu `git subtree pull` tagu
  (`cms/UPGRADING.md`), server ji dostane pushem do `main`. Editor do `CMS_SYNC_S`
  sekund (výchozí 120) posune checkout a po změně mimo složku stránek se sám restartuje. Novou verzi
  `cms/bin/cms-deploy` zkopírujte do `/home/web/bin/` ručně (§ 2, krok 3). Web s prodejem, poptávkami nebo
  měřením má ve složce stránek kopii PHP části: po aktualizaci pusťte `python build/build.py`, commit a plný deploy.
  Změnila-li nová verze i kontejner, ukáže to panel Měření, stáhněte ho a publikujte znovu.
- **Neodeslané úpravy a změny v main.** Sync posouvá checkout jen dopředu a soubor s neodeslanou úpravou
  nepřepíše. Editor to ukáže v hlášce a checkout posune až publikace.
- **Odhlásit všechny:** `sudo systemctl stop cms-editor`, smazat `/home/cms/data/sessions.sqlite`,
  `sudo systemctl start cms-editor`.
- **Log:** `sudo journalctl -u cms-editor` ukáže start, přihlášení s adresou, restart po syncu a chyby.
  Kdo co v editoru udělal, je v `audit.jsonl` ve složce `CMS_JOURNAL`, i každé volání asistenta (`"action": "mcp"`).
- **Záloha:** `/home/cms/data` (neodeslané úpravy, audit, uživatelé). Web sám je v gitu. S prodejem i
  `/var/www/mojedilna.prodej.php` a evidence objednávek. Za běhu ji zkopíruje (balíček `sqlite3`)
  `sudo -u prodej sqlite3 /var/lib/prodej/objednavky.sqlite ".backup /var/lib/prodej/zaloha.sqlite"`.
  S poptávkami stejně `/var/www/mojedilna.poptavky.php` a `/var/lib/prodej/poptavky.sqlite`, s měřením
  `/var/www/mojedilna.mereni.php` a `/var/lib/prodej/mereni.sqlite`. Objednávky vracejte po havárii vždy ze zálohy:
  s prázdnou evidencí začne číslování znovu a v Google Analytics by měly dvě objednávky stejné číslo.
- **Chyby prodeje, poptávek a měření** jsou v `/var/lib/prodej/php.log`. Číslo požadavku z odpovědi (`requestId`) tam má
  svůj řádek. Co musí vyřešit prodejce, ukáže přehled objednávek, nedoručené upozornění přehled poptávek.
- **Osobní údaje zákazníků:** nezaplacená objednávka se smaže po 30 dnech, zaplacená po 4 letech
  (`keepYears` v nastavení), poptávka po `keep_months` měsících (`cms.toml`). Konverze v evidenci měření se smaže
  po 14 měsících a doklad o souhlasu po 4 letech, číslo prohlížeče u konverze už po 90 dnech. Stejně dlouho držte
  i zálohy.
- **Rollback:** `sudo -iu web /home/web/bin/cms-deploy rollback <sha>` nasadí starší commit z `main`. Soubory
  přidané později zůstanou, deploy nemaže. Oprava pak jde revertem v gitu a běžným deployem.
