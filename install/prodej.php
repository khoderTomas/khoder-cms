<?php
/**
 * Nastavení prodeje na serveru (Khoder CMS, web s [shop] v cms.toml). Kopie patří vedle složky webu a jmenuje se jako ona:
 * k /var/www/mojedilna patří /var/www/mojedilna.prodej.php, práva 640 a skupina prodej. Jsou v ní hesla, do gitu
 * ani do složky webu nepatří. Návod: cms/INSTALACE.md § 6.
 */
return [
    // evidence objednávek s osobními údaji: místní disk serveru, mimo složku webu
    'database' => '/var/lib/prodej/objednavky.sqlite',
    // openssl rand -hex 32, stejný token má editor v proměnné CMS_SHOP_TOKEN
    'token' => '',

    'gateway' => 'stripe',
    'stripe' => [
        'secretKey' => '',                  // zkušební klíč obsahuje _test_, ostrý _live_
        'webhookSecret' => '',              // podpis oznámení o platbách, začíná whsec_
    ],

    // jen když web nabízí Zásilkovnu
    'zasilkovna' => [
        'apiKey' => '',                     // API klíč pro mapu výdejních míst, vidí ho i prohlížeč
        'apiPassword' => '',                // API heslo, zůstává jen tady
        'eshop' => '',                      // označení odesílatele
        // 'homeDeliveryId' => 106,         // služba pro doručení na adresu, 106 = Česko
        // 'labelFormat' => 'A6 on A6',     // velikost štítku a papíru
    ],

    'mail' => [
        'host' => '',                       // SMTP server vaší pošty
        'port' => 587,                      // 587 = STARTTLS, 465 = TLS od začátku, nešifrovaně neposílá
        'user' => '',
        'password' => '',
        'from' => 'obchod@mojedilna.cz',    // odesílatel, za kterého smí schránka posílat
        'to' => 'dilna@mojedilna.cz',       // kam chodí nové objednávky, bez klíče na e-mail z webu
    ],

    // přehled objednávek v editoru, e-maily na něj odkazují
    'overviewUrl' => 'https://editor.mojedilna.cz/_objednavky',
    // 'keepYears' => 4,                    // po kolika letech se zaplacené objednávky smažou
];
