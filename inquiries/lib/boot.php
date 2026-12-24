<?php
/** Společný začátek vstupních souborů poptávek (api.php, sprava.php, uklid.php). */
declare(strict_types=1);

namespace Cms\Inquiries;

use Cms\Refused;

require_once __DIR__ . '/start.php';
foreach (['Store', 'Site', 'Measurement', 'Notice', 'Jobs', 'Form', 'Admin'] as $file) {
    require_once __DIR__ . "/$file.php";
}

/**
 * Obslouží požadavek a po odpovědi udělá, co je na řadě (e-maily, úklid).
 *
 * @param callable(Site): void $work pošle odpověď přes Http
 * @param ?callable(Refused, string): string $message text chyby (start.php)
 */
function serve(callable $work, ?callable $message = null): void
{
    \Cms\serve(Site::LOG, 'inquiries-not-configured', Site::open(...), $work, Jobs::tick(...), $message);
}
