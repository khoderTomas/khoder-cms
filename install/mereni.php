<?php
/**
 * Nastavení měření na serveru (Khoder CMS, web s [measurement] v cms.toml). Kopie patří vedle složky webu a jmenuje se
 * jako ona: k /var/www/mojedilna patří /var/www/mojedilna.mereni.php, práva 640 a skupina prodej. Identifikátory sem
 * nepatří, ty mění správce v panelu Měření. Klíč Measurement Protocolu taky ne, vloží se v panelu a drží ho evidence.
 * Návod: cms/INSTALACE.md § 8.
 */
return [
    // evidence konverzí a souhlasů: místní disk serveru, mimo složku webu
    'database' => '/var/lib/prodej/mereni.sqlite',
    // openssl rand -hex 32, stejný token má editor v proměnné CMS_MEASUREMENT_TOKEN
    'token' => '',
];
