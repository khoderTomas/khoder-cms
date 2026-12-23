<?php
/**
 * Prodej pro stránky webu, volá ho prodej.js. Těla a odpovědi mají názvy a obálku {data, errors, metadata} ze Shoptet
 * API. Odmítnutí nese v errors[0].errorCode důvod, text k němu má stránka.
 *
 *   GET  ?a=product&code=<kód>  produkt, jestli jde teď koupit, a způsoby dopravy, kterými ho jde poslat
 *   POST ?a=orders              objednávka z formuláře (tělo POST /api/orders), vrací adresu platby
 *   GET  ?a=order&guid=<guid>   objednávka po návratu z platby, bez osobních údajů
 *   POST ?a=withdrawals         odstoupení od smlouvy, i z formuláře bez JavaScriptu
 */
declare(strict_types=1);

namespace Cms\Shop;

require __DIR__ . '/lib/boot.php';

serve(static function (Shop $shop): void {
    $orders = new Orders($shop);
    $post = ($_SERVER['REQUEST_METHOD'] ?? 'GET') === 'POST';
    if ($post && ($_SERVER['HTTP_SEC_FETCH_SITE'] ?? '') === 'cross-site') {
        throw new Refused('cross-site-request', [], 403);
    }
    $param = static fn (string $k): string => is_string($_GET[$k] ?? null) ? $_GET[$k] : '';
    // z adresy jen otisk na počítání pokusů; IPv6 po /64, tolik má jedna přípojka
    $client = static function () use ($shop): string {
        $ip = (string) inet_pton((string) ($_SERVER['REMOTE_ADDR'] ?? '0.0.0.0'));
        return substr(hash_hmac('sha256', strlen($ip) === 16 ? substr($ip, 0, 8) : $ip, (string) ($shop->config['token'] ?? '')), 0, 24);
    };
    $body = static function (): array {
        $in = json_decode((string) file_get_contents('php://input', false, null, 0, 65536), true);
        return is_array($in['data'] ?? null) ? $in['data'] : throw new Refused('invalid-request-data', [], 422);
    };
    switch (($post ? 'POST ' : 'GET ') . $param('a')) {
        case 'GET product':
            $product = $shop->product($param('code'));
            $out = ['product' => $product] + $orders->availability($param('code'));
            if ($product !== null) {
                $methods = $shop->shippingMethods($product);
                $out['shippingMethods'] = array_map(static fn (array $m): array => ['guid' => $m['guid'], 'name' => $m['name'],
                    'price' => Money::text($m['price'])], array_values($methods));
                // klíč mapy výdejních míst je veřejný, heslo k API dopravce sem nepatří
                foreach ($methods as $m) {
                    if ($m['delivery'] === 'branch') {
                        $carrier = $m['shippingCompany']['code'];
                        $out['pickers'][$carrier] = (string) ($shop->config[$carrier]['apiKey'] ?? '');
                    }
                }
            }
            Http::json($out);
            return;
        case 'POST orders':
            Http::json(['order' => $orders->create($body(), $client())], 201);
            return;
        case 'GET order':
            Http::json($orders->status($param('guid')));
            return;
        case 'POST withdrawals':
            $form = !str_starts_with((string) ($_SERVER['CONTENT_TYPE'] ?? ''), 'application/json');
            $in = $form ? $_POST : $body();
            $page = $shop->web['withdrawal'];
            try {
                if (!empty($in['website'])) {
                    throw new Refused('robot', [], 422);         // pole, které člověk nevidí
                }
                $w = $orders->withdraw($in, $client());
            } catch (Refused $e) {
                if (!$form) {
                    throw $e;
                }
                header('Location: ' . $page . '#nepodarilo', true, 303);
                return;
            }
            if ($form) {
                header('Location: ' . $page . '#prijato', true, 303);
                return;
            }
            Http::json(['withdrawal' => ['creationTime' => Shop::time($w['creationTime']), 'fullName' => $w['fullName'],
                'contract' => $w['contract'], 'email' => $w['email']]], 201);
            return;
        default:
            throw new Refused('invalid-url', [], 404);
    }
});
