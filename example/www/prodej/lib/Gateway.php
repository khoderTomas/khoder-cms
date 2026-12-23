<?php
declare(strict_types=1);

namespace Cms\Shop;

/**
 * Platební brána. Objednávka o konkrétní bráně nic neví, další brána je další třída s tímhle rozhraním
 * a řádek v Shop::gateway().
 *
 * Stav platby je vždy jeden ze stavů paymentTransactions v Shoptetu: NEW (zákazník ještě platí), PENDING (zaplatil
 * způsobem, u kterého peníze dorazí později), OK (zaplaceno), FAILED (nezaplatil a už nemůže).
 *
 * @phpstan-type Payment array{status: string, transactionId?: ?string, price?: ?int, currencyCode?: ?string}
 */
interface Gateway
{
    /** Jméno brány pro prodejce, třeba Stripe. */
    public function name(): string;

    /**
     * Založí platbu na celou částku objednávky.
     *
     * @param array<string, mixed> $order dokument objednávky (Orders::document)
     * @param array{done: string, back: string} $urls kam zákazníka vrátit po platbě a po jejím zrušení
     * @param int $until do kdy má jít zaplatit (unixový čas)
     * @return array{id: string, url: string, until: int} until = do kdy to brána opravdu dovolí
     */
    public function create(array $order, array $urls, int $until): array;

    /**
     * Ověří oznámení brány a přečte ho. Neplatný podpis je Refused, událost, která se objednávek netýká, null.
     * Brána, která v oznámení stav neposílá, si ho tady zjistí dotazem.
     *
     * @param array<string, string> $headers hlavičky s malými písmeny ve jménu
     * @return ?array{id: string, session: ?string, status: ?string, transactionId: ?string, price: ?int,
     *     currencyCode: ?string, refunded: ?int} id = jednoznačné číslo události, session = id z create, podle něj se
     *     najde objednávka, refunded = kolik se z platby celkem vrátilo
     */
    public function notification(string $body, array $headers): ?array;

    /** @return Payment */
    public function state(string $id): array;

    /**
     * Zavře nezaplacenou platbu. Když mezitím přišly peníze, vrátí stav OK.
     *
     * @return Payment
     */
    public function cancel(string $id): array;

    /** Adresa platby v administraci brány, tam prodejce vrací peníze. */
    public function link(string $transactionId): ?string;

    /** Běží brána ve zkušebním režimu? */
    public function test(): bool;
}
