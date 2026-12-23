<?php
declare(strict_types=1);

namespace Cms\Shop;

use Cms\Http;
use Cms\Refused;
use Cms\RemoteError;
use Cms\SetupError;

/**
 * Stripe: hostovaná stránka platby (Checkout Session). Platební metody se zapínají v administraci Stripe,
 * od verze API 2026-09-30 je požadavek neurčuje.
 */
final class Stripe implements Gateway
{
    /** Verze API, se kterou je modul vyzkoušený. Nová verze Stripe tak platby nerozbije. */
    public const VERSION = '2026-12-16.endive';
    private const TOLERANCE = 300;

    public function __construct(
        private readonly string $key,
        private readonly string $secret,
        private readonly string $api = 'https://api.stripe.com',
    ) {
    }

    public function name(): string
    {
        return 'Stripe';
    }

    public function test(): bool
    {
        return str_contains($this->key, '_test_');
    }

    public function create(array $order, array $urls, int $until): array
    {
        $currency = strtolower($order['price']['currencyCode']);
        $lines = [];
        foreach ($order['items'] as $item) {
            $price = (int) Money::minor($item['unitPrice']['withVat']);
            if ($price === 0) {
                continue;                       // doprava zdarma a platba bez poplatku
            }
            $product = ['name' => $item['name']];
            if (str_starts_with((string) ($item['mainImage']['name'] ?? ''), 'https://')) {
                $product['images'] = [$item['mainImage']['name']];
            }
            $lines[] = ['quantity' => (int) $item['amount'], 'price_data' => ['currency' => $currency, 'unit_amount' => $price,
                'product_data' => $product]];
        }
        $session = $this->call('POST', '/v1/checkout/sessions', [
            'mode' => 'payment',
            'locale' => 'cs',
            'line_items' => $lines,
            'customer_email' => $order['email'],
            'client_reference_id' => $order['code'],
            'metadata' => ['order' => $order['code']],
            'payment_intent_data' => [
                'description' => 'Objednávka ' . $order['code'],
                'metadata' => ['order' => $order['code']],
            ],
            'expires_at' => $until,
            'success_url' => $urls['done'],
            'cancel_url' => $urls['back'],
        ], 'order-' . $order['guid']);
        if (!is_string($session['id'] ?? null) || !is_string($session['url'] ?? null)) {
            throw new RemoteError('Stripe nevrátil adresu platby.');
        }
        return ['id' => $session['id'], 'url' => $session['url'], 'until' => (int) ($session['expires_at'] ?? $until)];
    }

    public function notification(string $body, array $headers): ?array
    {
        $this->verify($body, $headers['stripe-signature'] ?? '');
        $event = json_decode($body, true);
        $type = $event['type'] ?? null;
        $o = $event['data']['object'] ?? null;
        if (!is_string($event['id'] ?? null) || !is_array($o)) {
            throw new Refused('invalid-notification', [], 400);
        }
        $none = ['id' => $event['id'], 'session' => null, 'status' => null, 'transactionId' => null, 'price' => null,
            'currencyCode' => null, 'refunded' => null];
        if ($type === 'charge.refunded') {
            return ['transactionId' => $o['payment_intent'] ?? null, 'refunded' => (int) ($o['amount_refunded'] ?? 0)] + $none;
        }
        if (!in_array($type, ['checkout.session.completed', 'checkout.session.async_payment_succeeded',
            'checkout.session.async_payment_failed', 'checkout.session.expired'], true)) {
            return null;
        }
        $pay = $type === 'checkout.session.async_payment_failed' ? ['status' => 'FAILED'] : $this->payment($o);
        return ['session' => $o['id'] ?? null] + $pay + $none;
    }

    public function state(string $id): array
    {
        return $this->payment($this->call('GET', '/v1/checkout/sessions/' . rawurlencode($id)));
    }

    public function cancel(string $id): array
    {
        try {
            return $this->payment($this->call('POST', '/v1/checkout/sessions/' . rawurlencode($id) . '/expire', []));
        } catch (RemoteError $e) {
            if ($e->status < 400 || $e->status >= 500) {
                throw $e;
            }
            return $this->state($id);           // zavřít nejde: už propadla, nebo je zaplacená
        }
    }

    public function link(string $transactionId): ?string
    {
        return 'https://dashboard.stripe.com/' . ($this->test() ? 'test/' : '') . 'payments/' . rawurlencode($transactionId);
    }

    /**
     * @param array<string, mixed> $s Checkout Session
     * @return array{status: string, transactionId: ?string, price: ?int, currencyCode: ?string}
     */
    private function payment(array $s): array
    {
        $paid = in_array($s['payment_status'] ?? '', ['paid', 'no_payment_required'], true);
        return [
            'status' => match (true) {
                $paid => 'OK',
                ($s['status'] ?? '') === 'expired' => 'FAILED',
                ($s['status'] ?? '') === 'complete' => 'PENDING',
                default => 'NEW',
            },
            'transactionId' => is_string($s['payment_intent'] ?? null) ? $s['payment_intent'] : null,
            'price' => isset($s['amount_total']) ? (int) $s['amount_total'] : null,
            'currencyCode' => isset($s['currency']) ? strtoupper((string) $s['currency']) : null,
        ];
    }

    /** Hlavička Stripe-Signature: t=čas,v1=podpis; podpisů může být víc a neznámé části se přeskočí. */
    private function verify(string $body, string $header): void
    {
        $time = null;
        $signatures = [];
        foreach (explode(',', $header) as $part) {
            [$k, $v] = array_pad(explode('=', trim($part), 2), 2, '');
            if ($k === 't' && ctype_digit($v)) {
                $time = (int) $v;
            } elseif ($k === 'v1') {
                $signatures[] = $v;
            }
        }
        if ($this->secret === '') {
            throw new SetupError('Chybí podpis oznámení Stripe (stripe.webhookSecret, začíná whsec_).');
        }
        $ok = false;
        if ($time !== null && abs(time() - $time) <= self::TOLERANCE) {
            $want = hash_hmac('sha256', $time . '.' . $body, $this->secret);
            foreach ($signatures as $s) {
                $ok = hash_equals($want, $s) || $ok;
            }
        }
        if (!$ok) {
            throw new Refused('invalid-signature', [], 400);
        }
    }

    /**
     * @param ?array<string, mixed> $params
     * @return array<string, mixed>
     */
    private function call(string $method, string $path, ?array $params = null, ?string $idempotency = null): array
    {
        $headers = ['Authorization: Bearer ' . $this->key, 'Stripe-Version: ' . self::VERSION];
        if ($idempotency !== null) {
            $headers[] = 'Idempotency-Key: ' . $idempotency;
        }
        $body = $params === null ? null : http_build_query($params);
        try {
            [$status, $raw] = Http::send($method, $this->api . $path, $headers, $body);
        } catch (RemoteError $e) {
            if ($idempotency === null && $method === 'POST') {
                throw $e;
            }
            // stejný klíč Idempotency-Key: druhá platba z opakování nevznikne
            [$status, $raw] = Http::send($method, $this->api . $path, $headers, $body);
        }
        $data = json_decode($raw, true);
        if ($status < 200 || $status >= 300 || !is_array($data)) {
            $why = is_array($data) ? ($data['error']['message'] ?? '') : '';
            throw new RemoteError("Stripe vrátil $status" . ($why !== '' ? ": $why" : '.'), true, $status);
        }
        return $data;
    }
}
