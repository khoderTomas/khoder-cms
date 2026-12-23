<?php
/**
 * Oznámení platební brány o platbách (webhook), adresa k zadání v administraci brány:
 * https://<web>/prodej/oznameni.php?gateway=stripe. Jiný stav než 200 znamená, že ho brána pošle znovu.
 */
declare(strict_types=1);

namespace Cms\Shop;

use Cms\Http;

require __DIR__ . '/lib/boot.php';

serve(static function (Shop $shop): void {
    $code = is_string($_GET['gateway'] ?? null) ? $_GET['gateway'] : 'stripe';
    $headers = [];
    foreach ($_SERVER as $k => $v) {
        if (str_starts_with((string) $k, 'HTTP_')) {
            $headers[strtolower(str_replace('_', '-', substr((string) $k, 5)))] = (string) $v;
        }
    }
    $n = $shop->gateway($code)->notification((string) file_get_contents('php://input'), $headers);
    if ($n !== null) {
        (new Orders($shop))->notified($code, $n);
    }
    Http::json(null);
});
