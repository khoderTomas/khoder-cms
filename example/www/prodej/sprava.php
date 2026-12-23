<?php
/**
 * Přehled objednávek pro editor webu. Volá ho server editoru s tokenem v hlavičce X-Prodej-Token, jméno člověka nese
 * X-Prodej-Kdo. Názvy a obálka jsou ze Shoptet API, errors[0].message je text pro člověka.
 *
 *   GET  ?a=count · orders (list, q, page) · order (code) · label (code, PDF)
 *   POST ?a=status · head · notes · shipment · email · problem · release (code) · withdrawal (id v těle)
 */
declare(strict_types=1);

namespace Cms\Shop;

use Cms\Http;
use Cms\Refused;

require __DIR__ . '/lib/boot.php';

const REASONS = [
    'invalid-token' => 'Přehled objednávek editor nepustil dál. Token v nastavení editoru nesedí s tokenem prodeje na serveru.',
    'order-not-found' => 'Tahle objednávka neexistuje.',
    'withdrawal-not-found' => 'Tohle odstoupení neexistuje.',
    'record-already-changed' => 'Objednávka se mezitím změnila. Načtěte ji znovu.',
    'shipment-not-created' => 'Zásilka ještě není založená, štítek zatím nemá.',
    'test-order' => 'Zkušební objednávce se zásilka nezakládá.',
    'invalid-tracking-number' => 'Tohle číslo zásilky dopravce nezná. Zkontrolujte ho.',
    'internal-error' => 'Na serveru prodeje se něco pokazilo. Podrobnosti jsou v jeho logu.',
];
const FIELDS = [
    'fullName' => 'jméno a příjmení', 'email' => 'e-mail', 'phone' => 'telefon', 'streetWithNr' => 'ulici a číslo domu',
    'city' => 'město', 'zip' => 'PSČ', 'company' => 'název firmy', 'companyId' => 'IČO', 'vatId' => 'DIČ',
];

serve(static function (Shop $shop): void {
    $token = (string) ($shop->config['token'] ?? '');
    if (strlen($token) < 32 || !hash_equals($token, (string) ($_SERVER['HTTP_X_PRODEJ_TOKEN'] ?? ''))) {
        throw new Refused('invalid-token', [], 403);
    }
    $admin = new Admin($shop, mb_substr(rawurldecode((string) ($_SERVER['HTTP_X_PRODEJ_KDO'] ?? '')), 0, 80));
    $get = static fn (string $k): string => is_string($_GET[$k] ?? null) ? trim($_GET[$k]) : '';
    $code = $get('code');
    if (($_SERVER['REQUEST_METHOD'] ?? 'GET') !== 'POST') {
        if ($get('a') === 'label') {
            Http::reply($admin->label($code), 'application/pdf');
            return;
        }
        Http::json(match ($get('a')) {
            'count' => ['count' => $admin->count()],
            'orders' => $admin->overview($get('list'), $get('q'), (int) $get('page')),
            'order' => $admin->detail($code),
            default => throw new Refused('invalid-url', [], 404),
        });
        return;
    }
    $in = json_decode((string) file_get_contents('php://input'), true);
    $data = is_array($in['data'] ?? null) ? $in['data'] : [];
    $text = static fn (string $k): string => is_string($data[$k] ?? null) ? trim($data[$k]) : '';
    match ($get('a')) {
        'status' => $admin->status($code, (int) ($data['statusId'] ?? 0), ($data['suppressEmailSending'] ?? false) === true),
        'head' => $admin->head($code, $data),
        'notes' => $admin->notes($code, $text('eshopRemark')),
        'shipment' => $admin->shipment($code, $text('action'), $text('trackingNumber')),
        'email' => $admin->email($code, $text('kind'), ($data['resolved'] ?? false) === true),
        'problem' => $admin->closeProblem($code),
        'release' => $admin->release($code),
        'withdrawal' => $admin->closeWithdrawal((int) ($data['id'] ?? 0)),
        default => throw new Refused('invalid-url', [], 404),
    };
    Http::json($code === '' ? null : $admin->detail($code));
}, static function (Refused $e, string $detail): string {
    if ($e->fields) {
        $names = array_unique(array_map(static fn (string $path): string => FIELDS[(string) preg_replace('~^.*[.]~', '', $path)] ?? $path,
            array_keys($e->fields)));
        return 'Zkontrolujte prosím ' . implode(', ', $names) . '.';
    }
    // text z brány, od dopravce nebo o nastavení smí vidět jen správce
    return REASONS[$e->reason] ?? (in_array($e->reason, ['shop-not-configured', 'remote-error'], true) ? $detail : REASONS['internal-error']);
});
