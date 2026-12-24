<?php
declare(strict_types=1);

namespace Cms\Shop;

use Cms\Measured;
use Cms\Measurement\Conversions;

/**
 * Prodej pro modul měření. Čísla počítá server z objednávky, prohlížeč i GA4 tak dostanou stejná.
 *
 * Do GA4 jdou ceny bez DPH: value je zboží, doprava a daň stojí zvlášť, dohromady dají zaplacenou částku.
 */
final class Measurement extends Measured
{
    public function __construct(private readonly Shop $shop)
    {
        parent::__construct($shop, 'Prodej');
    }

    // ── web ──
    /** Kus ve formuláři objednávky (begin_checkout). Null = web neměří. */
    public function product(array $product): ?array
    {
        $v = $product['variants'][0];
        return $this->site === null ? null : $this->quiet(fn (): ?array => $this->goods($v['code'], (int) Money::minor($v['price']), $v['vatRate'], $v['currencyCode']));
    }

    /**
     * Přijatá objednávka: uloží, kdo ji poslal, a vrátí ecommerce pro prohlížeč (add_payment_info).
     *
     * @param mixed $list výpis, ze kterého zákazník na kus přišel: item_list_id, item_list_name, index
     */
    public function created(Orders $orders, string $code, mixed $list): ?array
    {
        $e = $this->purchase($orders, $code, self::list($list));
        if ($e === null) {
            return null;
        }
        $this->ask(static function (Conversions $c) use ($orders, $code, $e): void {
            $o = $orders->byCode($code);
            $c->order($e, $orders->product($o['id'])['name'], (bool) $orders->payment($o['id'])['test']);
        });
        return array_intersect_key($e, ['currency' => 1, 'value' => 1, 'items' => 1, 'payment_type' => 1]);
    }

    /**
     * Zaplacená objednávka pro stránku po platbě: nákup a kdo ho hlásí do GA4. O objednávce, kterou evidence měření nemá,
     * nebo web žádnou nemá, ví jen prohlížeč.
     */
    public function result(Orders $orders, string $code): ?array
    {
        $known = $this->ask(static fn (Conversions $c): ?array => $c->result($code));
        if ($known !== null) {
            return $known;
        }
        $e = $this->purchase($orders, $code);
        return $e === null ? null : ['event_id' => "purchase.$code", 'server_side' => ['ga4' => false], 'ecommerce' => $e];
    }

    /** Odkud zákazník přišel, do e-mailu prodejci. Prázdné = nevíme. */
    public function source(string $code): string
    {
        return (string) $this->ask(static fn (Conversions $c): string => $c->source('order', $code));
    }

    /** @return list<array{0: string, 1: string, 2: ?string}> totéž do detailu v editoru: popisek, text a odkaz */
    public function visit(string $code): array
    {
        return $this->ask(static fn (Conversions $c): array => $c->visit('order', $code)) ?? [];
    }

    // ── úlohy ──
    /**
     * Úloha, která vznikla se zaplacením nebo vratkou. Chybu nechá projít: úloha se zopakuje.
     *
     * @param string $kind measure-purchase, measure-refund:<vráceno dřív>:<vráceno celkem> v haléřích
     */
    public function job(Orders $orders, string $kind, int $order): void
    {
        if (!$this->on()) {
            return;
        }
        $o = $orders->byId($order);
        $conversions = new Conversions($this->site);
        if ($kind === 'measure-purchase') {
            $conversions->paid($o['code'], $o['paidTime']);
            return;
        }
        [, $before, $now] = array_map('intval', explode(':', $kind));
        // co převyšuje cenu kusu, je vrácená doprava, a ta do value nepatří
        $goods = $orders->product($order);
        $net = static fn (int $amount): int => (int) Money::minor(Money::price(min($amount, $goods['price']), $goods['vatRate'])['withoutVat']);
        $conversions->refund($o['code'], (string) $now, time(), $net($now) - $net($before), $before === 0 && $now >= $goods['price']);
    }

    // ── čísla ──
    /**
     * Celý objekt nákupu. Null = web neměří.
     *
     * @param array<string, mixed> $list
     */
    private function purchase(Orders $orders, string $code, array $list = []): ?array
    {
        return $this->site === null ? null : $this->quiet(function () use ($orders, $code, $list): ?array {
            $o = $orders->byCode($code);
            $goods = $orders->product($o['id']);
            $e = $this->goods($goods['code'], $goods['price'], $goods['vatRate'], $o['currencyCode'], $list);
            if ($e === null) {
                return null;
            }
            $d = $orders->document($o);
            $shipping = array_values(array_filter($d['items'], static fn (array $i): bool => $i['itemType'] === 'shipping'))[0];
            return $e + ['transaction_id' => $code, 'tax' => self::number($d['price']['vat']),
                'shipping' => self::number($shipping['itemPrice']['withoutVat']), 'shipping_tier' => $shipping['name'],
                'payment_type' => $d['paymentMethod']['name']];
        });
    }

    /** @param array<string, mixed> $list */
    private function goods(string $code, int $price, string $rate, string $currency, array $list = []): ?array
    {
        $item = $this->site?->item(str_replace('{id}', $code, $this->shop->web['product']));
        if ($item === null) {
            return null;
        }
        $net = self::number(Money::price($price, $rate)['withoutVat']);
        return ['currency' => $currency, 'value' => $net, 'items' => [array_merge($item, ['price' => $net, 'quantity' => 1], $list)]];
    }

    /** Výpis z prohlížeče, jen to, co do položky patří. */
    private static function list(mixed $v): array
    {
        $out = [];
        foreach (['item_list_id', 'item_list_name'] as $k) {
            if (is_array($v) && is_string($v[$k] ?? null) && $v[$k] !== '' && mb_check_encoding($v[$k], 'UTF-8')) {
                $out[$k] = mb_substr((string) preg_replace('~[\p{C}\s]+~u', ' ', $v[$k]), 0, 100);
            }
        }
        return $out + (is_array($v) && is_int($v['index'] ?? null) && $v['index'] >= 0 && $v['index'] < 1000 ? ['index' => $v['index']] : []);
    }

    private static function number(string $amount): int|float
    {
        return +$amount == (int) $amount ? (int) $amount : (float) $amount;
    }
}
