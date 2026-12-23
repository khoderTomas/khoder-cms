<?php
/**
 * Dožene, na co nepřišel požadavek z webu: e-maily, které napoprvé neodešly, propadlé rezervace, staré údaje.
 * Do cronu každých 5 minut: php <složka webu>/prodej/uklid.php. Udělá jen to, co je na řadě, veřejná adresa proto
 * nevadí.
 */
declare(strict_types=1);

namespace Cms\Shop;

use Cms\Http;

require __DIR__ . '/lib/boot.php';

serve(static fn (Shop $shop) => Http::json(null));
