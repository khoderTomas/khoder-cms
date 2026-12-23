<?php
/**
 * Přehled poptávek pro editor webu. Volá ho server editoru s tokenem v hlavičce X-Poptavky-Token, jméno člověka nese
 * X-Poptavky-Kdo. Obálka odpovědi je {data, errors, metadata}, errors[0].message je text pro člověka.
 *
 *   GET  ?a=count · inquiries (list, q, page) · inquiry (id)
 *   POST ?a=status (id, tělo statusId) · notes (id, eshopRemark) · delete (id) · email (id, bez něj všechny nedoručené)
 */
declare(strict_types=1);

namespace Cms\Inquiries;

use Cms\Http;
use Cms\Refused;

require __DIR__ . '/lib/boot.php';

const REASONS = [
    'invalid-token' => 'Přehled poptávek editor nepustil dál. Token v nastavení editoru nesedí s tokenem poptávek na serveru.',
    'inquiry-not-found' => 'Tahle poptávka už neexistuje.',
    'internal-error' => 'Na serveru poptávek se něco pokazilo. Podrobnosti jsou v jeho logu.',
];

serve(static function (Site $site): void {
    $token = (string) ($site->config['token'] ?? '');
    if (strlen($token) < 32 || !hash_equals($token, (string) ($_SERVER['HTTP_X_POPTAVKY_TOKEN'] ?? ''))) {
        throw new Refused('invalid-token', [], 403);
    }
    $admin = new Admin($site, mb_substr(rawurldecode((string) ($_SERVER['HTTP_X_POPTAVKY_KDO'] ?? '')), 0, 80));
    $get = static fn (string $k): string => is_string($_GET[$k] ?? null) ? trim($_GET[$k]) : '';
    $id = (int) $get('id');
    if (($_SERVER['REQUEST_METHOD'] ?? 'GET') !== 'POST') {
        Http::json(match ($get('a')) {
            'count' => ['count' => $admin->count()],
            'inquiries' => $admin->overview($get('list'), $get('q'), (int) $get('page')),
            'inquiry' => $admin->detail($id),
            default => throw new Refused('invalid-url', [], 404),
        });
        return;
    }
    $in = json_decode((string) file_get_contents('php://input'), true);
    $data = is_array($in['data'] ?? null) ? $in['data'] : [];
    $out = null;
    match ($get('a')) {
        'status' => $admin->status($id, (int) ($data['statusId'] ?? 0)),
        'notes' => $admin->notes($id, is_string($data['eshopRemark'] ?? null) ? $data['eshopRemark'] : ''),
        'delete' => $admin->delete($id),
        'email' => $out = ['error' => $admin->email($id)],
        default => throw new Refused('invalid-url', [], 404),
    };
    Http::json($out);
}, static fn (Refused $e, string $detail): string =>
    // text o nastavení smí vidět jen správce
    REASONS[$e->reason] ?? (in_array($e->reason, ['inquiries-not-configured', 'remote-error'], true) ? $detail : REASONS['internal-error']));
