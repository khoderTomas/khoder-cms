<?php
/** Společný začátek vstupních souborů prodeje (api.php, oznameni.php, sprava.php, uklid.php). */
declare(strict_types=1);

namespace Cms\Shop;

use Cms\Refused;

require_once __DIR__ . '/start.php';
foreach (['Money', 'Store', 'Gateway', 'Stripe', 'Carrier', 'Packeta', 'Shop', 'Measurement', 'Orders', 'Jobs', 'Admin'] as $file) {
    require_once __DIR__ . "/$file.php";
}

/**
 * Obslouží požadavek a po odpovědi udělá, co je na řadě (e-maily, zásilky, úklid).
 *
 * @param callable(Shop): void $work pošle odpověď přes Http
 * @param ?callable(Refused, string): string $message text chyby (start.php)
 */
function serve(callable $work, ?callable $message = null): void
{
    \Cms\serve('Prodej', 'shop-not-configured', Shop::open(...), $work, Jobs::tick(...), $message);
}
