<?php
/**
 * Dožene, na co nepřišel požadavek z webu: upozornění, která napoprvé neodešla, a mazání starých poptávek. Do cronu
 * každých 5 minut: php <složka webu>/poptavky/uklid.php. Udělá jen to, co je na řadě, veřejná adresa proto nevadí.
 */
declare(strict_types=1);

namespace Cms\Inquiries;

use Cms\Http;

require __DIR__ . '/lib/boot.php';

serve(static fn (Site $site) => Http::json(null));
