<?php
/**
 * Měření pro editor webu. Volá ho server editoru s tokenem v hlavičce X-Mereni-Token, jméno člověka nese X-Mereni-Kdo.
 *
 *   GET  ?a=overview&days=28   konverze, zdroje a rozhodnutí v liště
 *   POST ?a=key                klíč Measurement Protocolu (secret). Zpátky se nikdy nevydá
 *   POST ?a=test               zkušební událost do DebugView
 *   POST ?a=forgotten          odvolaní návštěvníci (clients) jsou v GA4 smazaní
 *
 * Přehled a výmaz fungují i po vypnutí měření, dokud evidence má co mazat.
 */
declare(strict_types=1);

namespace Cms\Measurement;

use Cms\Http;
use Cms\Refused;

require __DIR__ . '/lib/boot.php';

const REASONS = [
    'invalid-token' => 'Token v nastavení editoru nesedí s tokenem měření na serveru.',
    'measurement-off' => 'Na serveru webu chybí nastavení evidence měření.',
    'invalid-key' => 'Tohle není tajný klíč Measurement Protocolu. Zkopírujte sloupec Hodnota tajného klíče, ne přezdívku.',
    'missing-key' => 'Nejdřív vložte klíč.',
    'internal-error' => 'Na serveru měření se něco pokazilo. Podrobnosti jsou v jeho logu.',
];

serve(static function (Site $site): void {
    $token = (string) ($site->config['token'] ?? '');
    if (strlen($token) < 32 || !hash_equals($token, (string) ($_SERVER['HTTP_X_MERENI_TOKEN'] ?? ''))) {
        throw new Refused('invalid-token', [], 403);
    }
    $action = $_GET['a'] ?? '';
    if (!$site->stored() || (!$site->ready() && !in_array($action, ['overview', 'forgotten'], true))) {
        throw new Refused('measurement-off', [], 404);
    }
    $ga4 = new Ga4($site);
    if ($action === 'overview') {
        $days = max(1, min(90, (int) ($_GET['days'] ?? 28)));
        Http::json(['key' => $ga4->key() !== null] + (new Conversions($site))->overview($days) + ['consent' => (new Consents($site))->overview($days)]);
        return;
    }
    $in = body();
    $user = mb_substr(rawurldecode((string) ($_SERVER['HTTP_X_MERENI_KDO'] ?? '')), 0, 80);
    match ($action) {
        'key' => $ga4->save(is_string($in['secret'] ?? null) ? trim($in['secret']) : '', $user),
        'test' => $ga4->test(),
        'forgotten' => (new Consents($site))->forgotten(array_values(array_filter((array) ($in['clients'] ?? []),
            static fn (mixed $c): bool => is_string($c) && preg_match('~^\d{1,12}\.\d{10}$~D', $c) === 1))),
        default => throw new Refused('invalid-url', [], 404),
    };
    Http::json(['key' => $ga4->key() !== null]);
}, static fn (Refused $e, string $detail): string =>
    // text o nastavení a o odpovědi Googlu smí vidět jen správce
    REASONS[$e->reason] ?? (in_array($e->reason, ['measurement-not-configured', 'remote-error'], true) ? $detail : REASONS['internal-error']));
