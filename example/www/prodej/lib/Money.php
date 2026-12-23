<?php
declare(strict_types=1);

namespace Cms\Shop;

/** Částky: uvnitř celé haléře, v dokumentech text „2390.00“ a rozpis DPH jako v Shoptet API, pro lidi „2 390 Kč“. */
final class Money
{
    /** „2390.00“ na haléře, null = není to částka. */
    public static function minor(mixed $v): ?int
    {
        return is_string($v) && preg_match('~^\d{1,9}\.\d{2}$~', $v) ? (int) str_replace('.', '', $v) : null;
    }

    public static function text(int $amount): string
    {
        return number_format($amount / 100, 2, '.', '');
    }

    /**
     * Cena s DPH rozepsaná na základ a daň. Neplátce má sazbu 0.00.
     *
     * @return array{withVat: string, withoutVat: string, vat: string, vatRate: string}
     */
    public static function price(int $withVat, string $rate): array
    {
        $net = (int) round($withVat / (1 + (float) $rate / 100));
        return ['withVat' => self::text($withVat), 'withoutVat' => self::text($net), 'vat' => self::text($withVat - $net),
            'vatRate' => $rate];
    }

    /** „2 390 Kč“, „12,90 €“ */
    public static function show(int|string $amount, string $currency): string
    {
        $amount = is_string($amount) ? (int) self::minor($amount) : $amount;
        $czk = $currency === 'CZK';
        return number_format($amount / 100, $czk && $amount % 100 === 0 ? 0 : 2, ',', "\u{a0}") . "\u{a0}"
            . ($czk ? 'Kč' : ($currency === 'EUR' ? '€' : $currency));
    }
}
