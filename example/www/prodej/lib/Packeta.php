<?php
declare(strict_types=1);

namespace Cms\Shop;

use Cms\Http;
use Cms\RemoteError;

/** Zásilkovna (Packeta): výdejní místa, Z-BOXy a doručení na adresu. Zkušební prostředí nemá. */
final class Packeta implements Carrier
{
    /** Česky, co Zásilkovna v chybě pojmenuje anglicky. */
    private const FIELDS = ['name' => 'jméno', 'surname' => 'příjmení', 'email' => 'e-mail', 'phone' => 'telefon',
        'addressId' => 'výdejní místo', 'carrierPickupPoint' => 'výdejní místo', 'street' => 'ulice',
        'houseNumber' => 'číslo domu', 'city' => 'město', 'zip' => 'PSČ', 'weight' => 'hmotnost', 'size' => 'rozměry',
        'value' => 'hodnota zásilky', 'cod' => 'dobírka', 'currency' => 'měna', 'eshop' => 'odesílatel'];
    private const FAULTS = [
        'IncorrectApiPasswordFault' => 'nesedí API heslo v nastavení prodeje',
        'CancelNotAllowedFault' => 'balík už převzala, zrušit ho nejde',
        'PacketIdFault' => 'zásilku s tímhle číslem nezná',
    ];

    /**
     * @param string $key API klíč pro mapu výdejních míst (vidí ho i prohlížeč)
     * @param string $password API heslo, jen pro server
     * @param array{eshop?: string, homeDeliveryId?: int, labelFormat?: string, api?: string, validateApi?: string} $options
     */
    public function __construct(
        private readonly string $key,
        private readonly string $password,
        private readonly array $options = [],
    ) {
    }

    public function check(array $branch, array $package): bool
    {
        $point = empty($branch['carrierId']) ? ['id' => $branch['branchId']]
            : ['carrierId' => (string) $branch['carrierId'], 'carrierPickupPointId' => $branch['branchId']];
        $options = ['weight' => (float) $this->weight($package)];
        if ($this->sized($package)) {
            // widget a jeho kontrola měří v celých centimetrech, zásilka v milimetrech
            $options += ['length' => $this->cm($package['depth']), 'width' => $this->cm($package['width']),
                'depth' => $this->cm($package['height'])];
        }
        $url = $this->options['validateApi'] ?? 'https://widget.packeta.com/v6/pps/api/widget/v1/validate';
        try {
            [$status, $raw] = Http::send('POST', $url, ['Content-Type: application/json'], json_encode([
                'apiKey' => $this->key, 'point' => $point, 'options' => $options], JSON_THROW_ON_ERROR), 6);
        } catch (RemoteError) {
            return true;
        }
        $data = $status === 200 ? json_decode($raw, true) : null;
        return !is_array($data) || ($data['isValid'] ?? true) !== false;
    }

    public function create(array $order, array $package): array
    {
        $to = $order['deliveryAddress'] ?? $order['billingAddress'];
        [$name, $surname] = self::name($to['fullName']);
        $a = ['number' => $order['code'], 'name' => $name, 'surname' => $surname];
        if (!empty($to['company'])) {
            $a['company'] = mb_substr($to['company'], 0, 32);
        }
        $a += ['email' => $order['email'], 'phone' => $order['phone']];
        $branch = $order['shippingDetails'];
        if ($branch !== null) {
            // místo cizího dopravce má dvě čísla: dopravce a jeho vlastní kód místa
            $a += empty($branch['carrierId']) ? ['addressId' => $branch['branchId']]
                : ['addressId' => (string) $branch['carrierId'], 'carrierPickupPoint' => $branch['branchId']];
        } else {
            $a['addressId'] = (string) ($this->options['homeDeliveryId'] ?? 106);      // 106 = Zásilkovna domů v Česku
        }
        if ($order['billingMethod']['id'] === 1) {
            $a['cod'] = $this->decimal($order['price']['toPay']);
        }
        $value = array_sum(array_map(static fn (array $i): int => $i['itemType'] === 'product'
            ? (int) Money::minor($i['itemPrice']['withVat']) : 0, $order['items']));
        $a += ['value' => $this->decimal(Money::text($value)), 'currency' => $order['price']['currencyCode'],
            'weight' => $this->weight($package)];
        if ($this->sized($package)) {
            $a['size'] = ['length' => $package['depth'], 'width' => $package['width'], 'height' => $package['height']];
        }
        if (!empty($this->options['eshop'])) {
            $a['eshop'] = $this->options['eshop'];
        }
        if ($branch === null) {
            $a += ['street' => $to['street'], 'houseNumber' => $to['houseNumber'], 'city' => $to['city'], 'zip' => $to['zip']];
        }
        $r = $this->call('createPacket', ['packetAttributes' => $a]);
        $id = (string) $r->result->id;
        if ($id === '') {
            throw new RemoteError('Zásilkovna nevrátila číslo zásilky.');
        }
        return $this->packet($id, (string) $r->result->barcodeText);
    }

    /** Dopravce chce jméno a příjmení zvlášť, objednávka má jedno pole: příjmení je poslední slovo. */
    private static function name(string $full): array
    {
        $at = mb_strrpos($full, ' ');
        return $at === false ? [mb_substr($full, 0, 32), mb_substr($full, 0, 32)]
            : [mb_substr(mb_substr($full, 0, $at), 0, 32), mb_substr(mb_substr($full, $at + 1), 0, 32)];
    }

    public function known(string $trackingNumber): ?array
    {
        $id = (string) preg_replace('~\D~', '', $trackingNumber);
        return strlen($id) === 10 ? $this->packet($id, '') : null;
    }

    /** @return array{packetId: string, trackingNumber: string, trackingUrl: string} */
    private function packet(string $id, string $text): array
    {
        return ['packetId' => $id,
            'trackingNumber' => $text ?: 'Z ' . trim((string) preg_replace('~^(\d{3})(\d{4})(\d{3})$~', '$1 $2 $3', $id)),
            'trackingUrl' => 'https://tracking.packeta.com/cs/?id=' . rawurlencode($id)];
    }

    public function label(string $packetId): string
    {
        $r = $this->call('packetLabelPdf', ['packetId' => $packetId, 'format' => $this->options['labelFormat'] ?? 'A6 on A6',
            'offset' => '0']);
        $pdf = base64_decode((string) $r->result, true);
        if ($pdf === false || !str_starts_with($pdf, '%PDF')) {
            throw new RemoteError('Zásilkovna nevrátila štítek.');
        }
        return $pdf;
    }

    public function cancel(string $packetId): void
    {
        $this->call('cancelPacket', ['packetId' => $packetId]);
    }

    /** „2390.00“ na „2390“, „129.50“ nechá. */
    private function decimal(string $amount): string
    {
        return str_ends_with($amount, '.00') ? substr($amount, 0, -3) : $amount;
    }

    /** @param array<string, ?int> $package */
    private function weight(array $package): string
    {
        return rtrim(rtrim(number_format($package['weight'] / 1000, 3, '.', ''), '0'), '.');
    }

    /** @param array<string, ?int> $package */
    private function sized(array $package): bool
    {
        return $package['width'] !== null && $package['height'] !== null && $package['depth'] !== null;
    }

    private function cm(int $mm): int
    {
        return (int) ceil($mm / 10);
    }

    /** @param array<string, mixed> $params */
    private function call(string $method, array $params): \SimpleXMLElement
    {
        $xml = new \SimpleXMLElement("<$method/>");
        $this->fill($xml, ['apiPassword' => $this->password] + $params);
        [$status, $raw] = Http::send('POST', $this->options['api'] ?? 'https://www.zasilkovna.cz/api/rest',
            ['Content-Type: text/xml; charset=utf-8'], (string) $xml->asXML());
        $r = @simplexml_load_string($raw, \SimpleXMLElement::class, LIBXML_NONET);
        if ($r === false || !isset($r->status)) {
            throw new RemoteError("Zásilkovna vrátila nečitelnou odpověď (HTTP $status).", true, $status);
        }
        if ((string) $r->status !== 'ok') {
            // stav odpovědi 400: zásilka určitě nevznikla, důvod je text pro prodejce
            throw new RemoteError($this->fault($r), true, 400);
        }
        return $r;
    }

    private function fill(\SimpleXMLElement $xml, array $values): void
    {
        foreach ($values as $k => $v) {
            if (is_array($v)) {
                $this->fill($xml->addChild($k), $v);
            } else {
                $xml->addChild($k)[0] = (string) $v;      // přiřazení escapuje &, addChild s hodnotou ne
            }
        }
    }

    private function fault(\SimpleXMLElement $r): string
    {
        $parts = [];
        foreach ($r->detail->attributes->fault ?? [] as $f) {
            $parts[] = 'v údaji ' . (self::FIELDS[(string) $f->name] ?? $f->name) . ': ' . rtrim(trim((string) $f->fault), '.');
        }
        $kind = (string) $r->fault;
        return 'Zásilkovna hlásí chybu' . ($parts ? ' ' . implode('; ', $parts)
            : ': ' . (self::FAULTS[$kind] ?? (rtrim(trim((string) $r->string), '.') ?: $kind))) . '.';
    }
}
