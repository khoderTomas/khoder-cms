<?php
declare(strict_types=1);

namespace Cms\Shop;

/**
 * Dopravce. Další dopravce je další třída s tímhle rozhraním, řádek v Shop::carrier(), kód v shop.py (CARRIERS)
 * a výběr výdejního místa v prodej.js.
 *
 * Balík je {weight: gramy, width, height, depth: milimetry nebo null}.
 *
 * @phpstan-type Package array{weight: int, width: ?int, height: ?int, depth: ?int}
 * @phpstan-type Shipment array{packetId: string, trackingNumber: string, trackingUrl: ?string}
 */
interface Carrier
{
    /**
     * Přijímá výdejní místo teď takový balík? Ptá se před platbou, ať zákazník nezaplatí něco, co nejde poslat.
     * Když se to nejde dozvědět, odpověď je ano.
     *
     * @param array<string, mixed> $branch shippingDetails objednávky
     * @param Package $package
     */
    public function check(array $branch, array $package): bool;

    /**
     * Založí zásilku. Objednávka na dobírku má billingMethod.id 1 a dopravce od příjemce vybere price.toPay.
     *
     * @param array<string, mixed> $order dokument objednávky (Orders::document)
     * @param Package $package
     * @return Shipment packetId = číslo pro API dopravce, trackingNumber = číslo pro člověka
     */
    public function create(array $order, array $package): array;

    /**
     * Zásilka, kterou prodejce založil u dopravce sám, podle čísla, které opsal. Null = číslo nemá správný tvar.
     *
     * @return ?Shipment
     */
    public function known(string $trackingNumber): ?array;

    /** Štítek zásilky jako PDF. */
    public function label(string $packetId): string;

    /** Zruší zásilku, kterou prodejce ještě nepodal. */
    public function cancel(string $packetId): void;
}
