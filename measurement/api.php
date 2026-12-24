<?php
/**
 * Měření pro stránky webu, volá ho mereni.js. Tělo {"data": {…}}, odpověď {data, errors, metadata}.
 *
 *   POST ?a=consent    rozhodnutí z lišty: doklad a potvrzená cookie, po odvolání smaže cookies značek
 *   POST ?a=keep       jednou za návštěvu prodlouží cookies toho, kdo měření povolil, při odchodu (leaving) i cookie relace
 *   POST ?a=seen       prohlížeč ohlásil konverzi (kind, code) a jestli se v něm načetl Tag Manager (tags)
 *   POST ?a=internal   zapne nebo vypne interní provoz (on)
 */
declare(strict_types=1);

namespace Cms\Measurement;

use Cms\Http;
use Cms\Refused;

require __DIR__ . '/lib/boot.php';

serve(static function (Site $site): void {
    if (($_SERVER['HTTP_SEC_FETCH_SITE'] ?? '') === 'cross-site') {
        throw new Refused('cross-site-request', [], 403);
    }
    $in = body();
    if ($site->page() === [] && !$site->stored()) {         // odvolat jde i ze stránky otevřené před vypnutím měření
        throw new Refused('measurement-off', [], 404);
    }
    $consents = new Consents($site);
    match ($_GET['a'] ?? '') {
        'consent' => $consents->decide($in),
        'keep' => $consents->keep(($in['leaving'] ?? null) === true),
        'internal' => $consents->internal(($in['on'] ?? null) === true),
        'seen' => $site->ready() && in_array($in['kind'] ?? '', ['order', 'lead'], true) && is_string($in['code'] ?? null)
            ? (new Conversions($site))->seen($in['kind'], $in['code'], ($in['tags'] ?? null) === true) : null,
        default => throw new Refused('invalid-url', [], 404),
    };
    Http::json(null);
});
