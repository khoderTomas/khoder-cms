<?php
/**
 * Nastavení poptávek na serveru (Khoder CMS, web s [inquiries] v cms.toml). Kopie patří vedle složky webu a jmenuje se
 * jako ona: k /var/www/mojedilna patří /var/www/mojedilna.poptavky.php, práva 640 a skupina prodej. Je v ní heslo
 * k poště, do gitu ani do složky webu nepatří. Návod: cms/INSTALACE.md § 7.
 */
return [
    // evidence poptávek s osobními údaji: místní disk serveru, mimo složku webu
    'database' => '/var/lib/prodej/poptavky.sqlite',
    // openssl rand -hex 32, stejný token má editor v proměnné CMS_INQUIRIES_TOKEN
    'token' => '',

    // komu chodí upozornění na novou poptávku, klidně víc adres
    'to' => ['dilna@mojedilna.cz'],
    'mail' => [
        'host' => '',                       // SMTP server vaší pošty
        'port' => 587,                      // 587 = STARTTLS, 465 = TLS od začátku, nešifrovaně neposílá
        'user' => '',
        'password' => '',
        'from' => 'web@mojedilna.cz',       // odesílatel, za kterého smí schránka posílat
        'fromName' => 'Web mojedilna.cz',
    ],

    // přehled poptávek v editoru, upozornění na něj odkazuje
    'overviewUrl' => 'https://editor.mojedilna.cz/_poptavky',
    // jeden řádek o každém odeslání formuláře, i o odmítnutém: kdy, z které stránky a proč. Bez osobních údajů.
    // 'log' => '/var/lib/prodej/poptavky.log',
    // 'hosts' => ['test.mojedilna.cz'],    // další adresy webu, ze kterých smí formulář přijít
];
