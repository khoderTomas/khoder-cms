<?php
declare(strict_types=1);

namespace Cms\Shop;

use Cms\Letter;
use Cms\Refused;
use Cms\RemoteError;
use Cms\SetupError;

/**
 * Objednávka od odeslání formuláře po vyřízení.
 *
 * Schéma je ze Shoptet API: formulář posílá tělo POST /api/orders, document() skládá objednávku ve tvaru
 * GET /api/orders/{code} a z ní čte brána, dopravce, e-maily i přehled. Platba (paid) je oddělená od stavu (status),
 * doprava a platba jsou položky objednávky. Co je navíc proti Shoptetu, stojí vedle objednávky, ne v ní.
 *
 * Kus existuje jednou, proto ho drží rezervace (claims): vznikne s objednávkou, zaplacením se změní na prodáno
 * a propadlou uvolní až brána, která potvrdí, že platba je zavřená. Všechno, co následuje po zaplacení (e-maily,
 * zásilka), se zapíše jako úloha ve stejné transakci jako zaplacení, takže opakované oznámení brány nic nezdvojí.
 */
final class Orders
{
    /** Jak dlouho kus drží nezaplacená objednávka. Stripe nejde zavřít dřív než za 30 minut. */
    public const HOLD = 40 * 60;

    /** Systémové stavy mají stejná čísla jako v Shoptetu, vlastní jsou kladné. */
    public const RECEIVED = -1;
    public const PROCESSING = -2;
    public const DONE = -3;
    public const CANCELED = -4;
    public const READY = 1;
    public const SENT = 2;
    public const STATUSES = [
        self::RECEIVED => 'Čeká na platbu',
        self::PROCESSING => 'Vyřizuje se',
        self::READY => 'Připravena k vyzvednutí',
        self::SENT => 'Odeslána',
        self::DONE => 'Vyřízena',
        self::CANCELED => 'Stornována',
    ];

    /** Způsoby úhrady (Invoice billing methods v Shoptet API). */
    public const BILLING_METHODS = [1 => 'Dobírka', 2 => 'Převodem', 3 => 'Hotově', 4 => 'Kartou'];

    private const LIMITS = ['order' => 6, 'withdrawal' => 10];           // za hodinu z jedné adresy
    private const UNPAID_DAYS = 30;          // osobní údaje z nezaplacené objednávky
    private const KEEP_YEARS = 4;            // vyřízené objednávky, mění se v nastavení (keepYears)

    private readonly Store $db;

    public function __construct(private readonly Shop $shop)
    {
        $this->db = $shop->store();
    }

    // ── web ──
    /**
     * Jde kus právě teď koupit? free, claimed (někdo ho platí), sold, unavailable (není na prodej).
     *
     * @return array{state: string, claimedUntil: ?string}
     */
    public function availability(string $code): array
    {
        $claim = $this->db->one('SELECT until FROM claims WHERE code = ?', [$code]);
        $state = match (true) {
            $claim !== null && $claim['until'] === null => 'sold',
            $this->shop->product($code) === null => 'unavailable',
            $claim !== null && $claim['until'] > time() => 'claimed',
            default => 'free',
        };
        return ['state' => $state, 'claimedUntil' => $state === 'claimed' ? Shop::time($claim['until']) : null];
    }

    /**
     * Přijme objednávku z formuláře a založí platbu.
     *
     * @param array<string, mixed> $in data z POST /api/orders, navíc termsAgreed, replaces (guid objednávky, kterou
     *     zákazník mění) a price.toPay (částka, kterou zákazník viděl)
     * @return array{code: string, guid: string, onlinePaymentLink: string}
     */
    public function create(array $in, string $client): array
    {
        $code = $this->text($in, 'items.0.code', 64);
        $product = $this->shop->product($code) ?? throw new Refused('product-not-for-sale');
        $method = $this->shop->shippingMethods($product)[$this->text($in, 'shippingGuid', 64)]
            ?? throw new Refused('shipping-not-available', [], 422);
        $customer = $this->customer($in, $method['delivery']);
        if (($in['termsAgreed'] ?? null) !== true) {
            throw Refused::fields(['termsAgreed' => 'missing']);
        }
        $variant = $product['variants'][0];
        $price = (int) Money::minor($variant['price']);
        if (Money::minor($in['price']['toPay'] ?? null) !== $price + $method['price']) {
            // zákazník má otevřenou starší stránku: ukázat novou cenu, ne ji potichu účtovat
            throw new Refused('price-changed', ['price' => Money::text($price), 'shippingPrice' => Money::text($method['price'])]);
        }
        $this->limit('order', $client);
        $goods = [
            'itemType' => 'product', 'code' => $code, 'name' => $product['name'], 'price' => $price,
            'vatRate' => $variant['vatRate'], 'weight' => Shop::grams($variant['weight'] ?? null),
            'width' => Shop::millimetres($variant['width'] ?? null), 'height' => Shop::millimetres($variant['height'] ?? null),
            'depth' => Shop::millimetres($variant['depth'] ?? null), 'url' => $this->shop->url($product['url']),
            'image' => isset($product['images'][0]['name']) ? $this->shop->url($product['images'][0]['name']) : null,
        ];
        $carrier = $method['shippingCompany']['code'] ?? null;
        if ($carrier !== null && $customer['shippingDetails'] !== null) {
            $customer['shippingDetails'] += ['shippingCompanyCode' => $carrier];
            if (!$this->shop->carrier($carrier)->check($customer['shippingDetails'], $goods)) {
                throw new Refused('pickup-point-not-available', [], 422);
            }
        }
        $gateway = $this->shop->gateway();
        $terms = $this->terms();
        $this->free($code, $this->text($in, 'replaces', 64));

        $now = time();
        $eshop = $this->shop->eshop();
        $order = $this->db->tx(function () use ($code, $goods, $method, $carrier, $customer, $terms, $gateway, $eshop, $now): array {
            // mezi uvolněním a touhle transakcí mohl být rychlejší někdo jiný
            $claim = $this->db->one('SELECT until FROM claims WHERE code = ?', [$code]);
            if ($claim !== null) {
                throw $claim['until'] === null ? new Refused('product-sold') : self::claimed($claim['until']);
            }
            $id = $this->db->insert('orders', [
                'code' => $this->nextCode(), 'guid' => self::guid(), 'statusId' => self::RECEIVED,
                'creationTime' => $now, 'changeTime' => $now,
                'email' => $customer['email'], 'phone' => $customer['phone'],
                'fullName' => $customer['billingAddress']['fullName'], 'company' => $customer['billingAddress']['company'],
                'billingAddress' => self::pack($customer['billingAddress']),
                'deliveryAddress' => self::pack($customer['deliveryAddress']),
                'shippingDetails' => self::pack($customer['shippingDetails']),
                'delivery' => $method['delivery'], 'carrier' => $carrier,
                'vatPayer' => (bool) $eshop['settings']['vatPayer'], 'currencyCode' => $eshop['currencies'][0]['code'],
                'toPay' => $goods['price'] + $method['price'], 'billingMethodId' => 4,
                'customerRemark' => $customer['customerRemark'], 'terms' => $terms,
            ]);
            $this->db->insert('orderItems', ['orderId' => $id] + $goods);
            $this->db->insert('orderItems', ['orderId' => $id, 'itemType' => 'shipping', 'code' => $method['guid'],
                'name' => $method['name'], 'remark' => $method['description'], 'price' => $method['price'],
                'vatRate' => $method['vatRate']]);
            $this->db->insert('orderItems', ['orderId' => $id, 'itemType' => 'billing', 'code' => $this->shop->gatewayCode(),
                'name' => 'Platba online', 'price' => 0, 'vatRate' => $method['vatRate']]);
            $this->db->insert('payments', ['orderId' => $id, 'gateway' => $this->shop->gatewayCode(), 'test' => $gateway->test(),
                'status' => 'NEW', 'price' => $goods['price'] + $method['price'], 'until' => $now + self::HOLD,
                'creationTime' => $now, 'changeTime' => $now]);
            $this->db->insert('claims', ['code' => $code, 'orderId' => $id, 'until' => $now + self::HOLD]);
            $this->event($id, 'Zákazník odeslal objednávku.');
            return $this->byId($id);
        });
        try {
            $pay = $gateway->create($this->document($order), [
                'done' => $this->shop->url($this->shop->web['done'] . '?order=' . $order['guid']),
                // stránka může být v podsložce, uřízne se jen koncovka
                'back' => $this->shop->url('/' . preg_replace('~\.html$~', '', $this->shop->web['order']) . '?order=' . $order['guid']),
            ], $now + self::HOLD);
        } catch (RemoteError $e) {
            $this->settle($order['id'], ['status' => 'FAILED'], 'Platbu se nepodařilo založit: ' . $e->getMessage());
            throw new Refused('payment-gateway-unavailable', [], 502);
        }
        $this->db->run('UPDATE payments SET sessionId = ?, url = ?, until = ? WHERE orderId = ?',
            [$pay['id'], $pay['url'], $pay['until'], $order['id']]);
        $this->db->run('UPDATE claims SET until = ? WHERE orderId = ? AND until IS NOT NULL', [$pay['until'], $order['id']]);
        return ['code' => $order['code'], 'guid' => $order['guid'], 'onlinePaymentLink' => $pay['url']];
    }

    /**
     * Objednávka pro stránku po platbě podle guid z její adresy, bez osobních údajů. state = waiting (platba ještě
     * nedorazila), paid, canceled (nezaplaceno), refunded.
     *
     * @return array<string, mixed>
     */
    public function status(string $guid): array
    {
        $o = $this->byGuid($guid);
        $pay = $this->payment($o['id']);
        // oznámení brány se mohlo opozdit nebo nedorazit: u čekající platby se zeptat, nejvýš jednou za 3 sekundy
        if ($o['statusId'] === self::RECEIVED && $pay['sessionId'] !== null && $pay['checked'] < time() - 3) {
            $o = $this->refresh($o, $pay);
            $pay = $this->payment($o['id']);
        }
        $d = $this->document($o);
        $order = array_intersect_key($d, ['code' => 1, 'guid' => 1, 'creationTime' => 1, 'status' => 1, 'paid' => 1, 'price' => 1,
            'shipping' => 1, 'paymentMethod' => 1, 'onlinePaymentLink' => 1]);
        $order['items'] = array_map(static fn (array $i): array => array_intersect_key($i, ['itemType' => 1, 'code' => 1,
            'name' => 1, 'amount' => 1, 'itemPrice' => 1, 'mainImage' => 1]), $d['items']);
        $order['shippingDetails'] = $d['shippingDetails'] === null ? null
            : array_intersect_key($d['shippingDetails'], ['name' => 1, 'place' => 1]);
        return ['order' => $order, 'delivery' => $o['delivery'], 'carrier' => $o['carrier'], 'test' => (bool) $pay['test'],
            'claimedUntil' => Shop::time($pay['until']), 'state' => match (true) {
                $o['statusId'] === self::RECEIVED => 'waiting',
                $o['statusId'] === self::CANCELED => $o['paid'] ? 'refunded' : 'canceled',
                default => 'paid',
            }];
    }

    // ── platba ──
    /** @param array<string, mixed> $n výsledek Gateway::notification */
    public function notified(string $gateway, array $n): void
    {
        // jen podle id od brány: číslo objednávky má druhý web na témže účtu stejné
        $pay = match (true) {
            $n['session'] !== null => $this->db->one('SELECT * FROM payments WHERE gateway = ? AND sessionId = ?',
                [$gateway, $n['session']]),
            $n['transactionId'] !== null => $this->db->one('SELECT * FROM payments WHERE gateway = ? AND transactionId = ?',
                [$gateway, $n['transactionId']]),
            default => null,
        };
        if ($pay === null) {
            return;                             // týž účet brány může přijímat i jiné platby
        }
        if ($this->db->one('SELECT 1 FROM notifications WHERE gateway = ? AND id = ?', [$gateway, $n['id']]) !== null) {
            return;
        }
        if ($n['refunded'] !== null) {
            $this->refunded($pay['orderId'], $n['refunded']);
        } else {
            $this->settle($pay['orderId'], $n);
        }
        // až po zpracování: když selže, brána oznámení zopakuje
        $this->db->insert('notifications', ['gateway' => $gateway, 'id' => $n['id'], 'creationTime' => time()], 'OR IGNORE');
    }

    /**
     * Stav platby z brány do objednávky. Volá oznámení, stránka po platbě i úklid; opakování nic nezmění.
     *
     * @param array{status: ?string, transactionId?: ?string, price?: ?int, currencyCode?: ?string} $pay
     */
    public function settle(int $id, array $pay, string $note = ''): void
    {
        $this->db->tx(function () use ($id, $pay, $note): void {
            $o = $this->byId($id);
            if ($pay['status'] === 'OK' && !$o['paid']) {
                $this->paid($o, $pay);
            } elseif ($pay['status'] === 'FAILED' && $o['statusId'] === self::RECEIVED) {
                $this->setStatus($id, self::CANCELED);
                $this->setPayment($id, ['status' => 'FAILED']);
                $this->db->run('DELETE FROM claims WHERE orderId = ? AND until IS NOT NULL', [$id]);
                $this->event($id, $note !== '' ? $note : 'Objednávka zůstala nezaplacená, kus je zpátky v prodeji.');
            } elseif ($pay['status'] === 'PENDING' && $o['statusId'] === self::RECEIVED) {
                // peníze jsou na cestě (převod): kus držet, dokud brána neohlásí výsledek
                $until = time() + 14 * 86400;
                if ($this->payment($id)['status'] !== 'PENDING') {
                    $this->event($id, 'Brána platbu přijala a čeká na peníze od banky.');
                }
                $this->setPayment($id, ['status' => 'PENDING', 'until' => $until]);
                $this->db->run('UPDATE claims SET until = ? WHERE orderId = ? AND until IS NOT NULL', [$until, $id]);
            }
        });
    }

    /**
     * @param array<string, mixed> $o
     * @param array<string, mixed> $pay
     */
    private function paid(array $o, array $pay): void
    {
        $id = $o['id'];
        $now = time();
        $problem = null;
        $code = $this->product($id)['code'];
        $claim = $this->db->one('SELECT orderId FROM claims WHERE code = ?', [$code]);
        $mine = $claim === null || $claim['orderId'] === $id;
        if (!$mine) {
            $problem = 'Zaplaceno až po uvolnění kusu, který už drží jiná objednávka. Vraťte zákazníkovi platbu.';
        } elseif (isset($pay['price']) && ($pay['price'] !== $o['toPay'] || ($pay['currencyCode'] ?? $o['currencyCode']) !== $o['currencyCode'])) {
            $problem = 'Zaplacená částka ' . Money::show($pay['price'], $pay['currencyCode'] ?? $o['currencyCode'])
                . ' nesedí s objednávkou. Zkontrolujte platbu u brány.';
        }
        $this->setPayment($id, ['status' => 'OK', 'transactionId' => $pay['transactionId'] ?? null]);
        $this->db->update('orders', $id, ['statusId' => self::PROCESSING, 'paid' => 1, 'paidTime' => $now, 'changeTime' => $now,
            'problem' => $problem]);
        if ($mine) {
            $this->db->insert('claims', ['code' => $code, 'orderId' => $id, 'until' => null], 'OR REPLACE');
        }
        $test = $this->payment($id)['test'];
        $this->event($id, 'Zaplaceno ' . Money::show($o['toPay'], $o['currencyCode']) . ($test ? ' ve zkušebním režimu.' : '.'));
        // zkušební platba skutečnou zásilku nezaloží, dopravce zkušební prostředí mít nemusí
        if ($o['carrier'] !== null && $problem === null && !$test) {
            $this->request($id);
        }
        if ($problem === null) {
            Jobs::add($this->db, 'mail-confirmation', $id);
            $this->measure('measure-purchase', $id);
        }
        Jobs::add($this->db, 'mail-seller', $id);
    }

    private function refunded(int $id, int $amount): void
    {
        $this->db->tx(function () use ($id, $amount): void {
            $o = $this->byId($id);
            $before = $this->payment($id)['refunded'];
            if ($amount <= $before) {
                return;
            }
            // po odstoupení se vrací cena kusu a nejlevnější doprava, ne nutně celá platba
            $back = $this->db->one('SELECT 1 FROM withdrawals WHERE orderId = ?', [$id]) !== null;
            $this->setPayment($id, ['refunded' => $amount]);
            $this->measure("measure-refund:$before:$amount", $id);
            if ($amount >= ($back ? $this->product($id)['price'] : $o['toPay'])) {
                $this->setStatus($id, self::CANCELED);
                $this->db->update('orders', $id, ['problem' => null]);
            }
            $this->event($id, 'Zákazníkovi se vrátilo ' . Money::show($amount, $o['currencyCode']) . '.');
            $this->db->run('UPDATE withdrawals SET closedTime = ? WHERE orderId = ? AND closedTime IS NULL', [time(), $id]);
        });
    }

    /**
     * @param array<string, mixed> $o
     * @param array<string, mixed> $pay
     * @return array<string, mixed>
     */
    private function refresh(array $o, array $pay): array
    {
        $this->db->update('payments', $pay['id'], ['checked' => time()]);
        try {
            $this->settle($o['id'], $this->shop->gateway($pay['gateway'])->state($pay['sessionId']));
        } catch (RemoteError) {
            return $o;                          // brána neodpovídá, stav přinese oznámení nebo další dotaz
        }
        return $this->byId($o['id']);
    }

    /**
     * Uvolní kus pro novou objednávku: propadlou rezervaci, nebo rezervaci téhož zákazníka, který se vrátil z platby
     * a objednávku změnil. Kus je volný, až když brána potvrdí, že stará platba je zavřená.
     */
    private function free(string $code, string $guid): void
    {
        $claim = $this->db->one('SELECT * FROM claims WHERE code = ?', [$code]);
        if ($claim === null) {
            return;
        }
        $o = $this->byId($claim['orderId']);
        $mine = $guid !== '' && hash_equals($o['guid'], $guid);
        $sold = $mine ? new Refused('order-already-paid', ['guid' => $guid]) : new Refused('product-sold');
        if ($claim['until'] === null) {
            throw $sold;
        }
        if (!$mine && $claim['until'] > time()) {
            throw self::claimed($claim['until']);
        }
        $pay = $this->payment($o['id']);
        $state = ['status' => 'FAILED'];
        if ($pay['sessionId'] !== null) {
            try {
                $state = $this->shop->gateway($pay['gateway'])->cancel($pay['sessionId']);
            } catch (RemoteError) {
                throw self::claimed(time() + 300);
            }
        }
        $this->settle($o['id'], $state, $mine ? 'Zákazník se vrátil a objednávku změnil.' : '');
        if ($state['status'] === 'OK') {
            throw $sold;
        }
        if ($state['status'] !== 'FAILED') {
            throw self::claimed(time() + 300);
        }
    }

    private static function claimed(int $until): Refused
    {
        return new Refused('product-claimed', ['claimedUntil' => Shop::time($until)]);
    }

    // ── odstoupení ──
    /**
     * Zapíše odstoupení od smlouvy. Prohlášení platí, ať k objednávce sedí, nebo ne, proto se nikdy neodmítá kvůli
     * číslu ani lhůtě: posoudí ho prodejce.
     *
     * @param array<string, mixed> $in fullName, contract (číslo objednávky nebo popis), email
     * @return array<string, mixed>
     */
    public function withdraw(array $in, string $client): array
    {
        $row = ['fullName' => $this->text($in, 'fullName', 120), 'contract' => $this->text($in, 'contract', 300),
            'email' => $this->text($in, 'email', 254)];
        $errors = array_map(static fn (): string => 'missing', array_filter($row, static fn (string $v): bool => $v === ''));
        if ($row['email'] !== '' && !filter_var($row['email'], FILTER_VALIDATE_EMAIL)) {
            $errors['email'] = 'invalid';
        }
        if ($errors) {
            throw Refused::fields($errors);
        }
        $same = $this->db->one('SELECT * FROM withdrawals WHERE fullName = ? AND contract = ? AND email = ? AND creationTime > ?
            ORDER BY id DESC', [$row['fullName'], $row['contract'], $row['email'], time() - 600]);
        if ($same !== null) {
            return $same;                       // dvojklik nebo obnovená stránka
        }
        $this->limit('withdrawal', $client);
        return $this->db->tx(function () use ($row): array {
            $o = preg_match('~\b(20\d{6,8})\b~', $row['contract'], $m)
                ? $this->db->one('SELECT id, fullName, email FROM orders WHERE code = ? AND paid = 1', [$m[1]]) : null;
            // číslo jde uhodnout, k objednávce patří jen se shodným e-mailem nebo příjmením
            if ($o !== null && mb_strtolower($o['email']) !== mb_strtolower($row['email'])
                && !str_contains(mb_strtolower($row['fullName']), mb_strtolower(self::surname($o['fullName'])))) {
                $o = null;
            }
            $row += ['creationTime' => time(), 'orderId' => $o['id'] ?? null];
            $id = $this->db->insert('withdrawals', $row);
            if ($o !== null) {
                $this->event($o['id'], 'Zákazník odstoupil od smlouvy.');
            }
            Jobs::add($this->db, 'mail-withdrawal', 0, $id);
            Jobs::add($this->db, 'mail-withdrawal-seller', 0, $id);
            return ['id' => $id] + $row;
        });
    }

    private static function surname(string $full): string
    {
        return (string) preg_replace('~^.*\s~su', '', $full);
    }

    // ── úklid ──
    /** Dožene, co se nestihlo: na nezaplacené po době rezervace se zeptá brány, staré objednávky smaže. */
    public function sweep(): void
    {
        if (!$this->db->due('sweep', 60)) {
            return;
        }
        $waiting = $this->db->all('SELECT o.* FROM orders o JOIN payments p ON p.orderId = o.id
            WHERE o.statusId = ? AND p.until < ? AND p.checked < ? ORDER BY o.id LIMIT 3',
            [self::RECEIVED, time() - 60, time() - 300]);
        foreach ($waiting as $o) {
            $pay = $this->payment($o['id']);
            if ($pay['sessionId'] === null) {
                $this->settle($o['id'], ['status' => 'FAILED']);
            } else {
                $this->refresh($o, $pay);
            }
        }
        $this->db->run('DELETE FROM orders WHERE statusId = ? AND paid = 0 AND changeTime < ?',
            [self::CANCELED, time() - self::UNPAID_DAYS * 86400]);
        $old = time() - (int) round(($this->shop->config['keepYears'] ?? self::KEEP_YEARS) * 365.25 * 86400);
        $this->db->run('DELETE FROM orders WHERE paidTime < ?', [$old]);
        $this->db->run('DELETE FROM withdrawals WHERE creationTime < ?', [$old]);
        $this->db->run('DELETE FROM jobs WHERE (orderId > 0 AND orderId NOT IN (SELECT id FROM orders))
            OR (withdrawalId > 0 AND withdrawalId NOT IN (SELECT id FROM withdrawals))');
        $this->db->run('DELETE FROM attempts WHERE time < ?', [time() - 7200]);
    }

    // ── čtení ──
    /** @return array<string, mixed> */
    public function byId(int $id): array
    {
        return $this->db->one('SELECT * FROM orders WHERE id = ?', [$id]) ?? throw new Refused('order-not-found', [], 404);
    }

    /** @return array<string, mixed> */
    public function byCode(string $code): array
    {
        return $this->db->one('SELECT * FROM orders WHERE code = ?', [$code]) ?? throw new Refused('order-not-found', [], 404);
    }

    /** @return array<string, mixed> */
    private function byGuid(string $guid): array
    {
        return $this->db->one('SELECT * FROM orders WHERE guid = ?', [$guid]) ?? throw new Refused('order-not-found', [], 404);
    }

    /** Prodaný kus: řádek položky, z jeho hmotnosti a rozměrů je balík pro dopravce. */
    public function product(int $id): array
    {
        return $this->db->one("SELECT * FROM orderItems WHERE orderId = ? AND itemType = 'product' ORDER BY id", [$id]);
    }

    /** @return array<string, mixed> */
    public function payment(int $id): array
    {
        return $this->db->one('SELECT * FROM payments WHERE orderId = ?', [$id]);
    }

    /** Poslední nezrušená zásilka, null = žádná není. */
    public function shipment(int $id): ?array
    {
        return $this->db->one("SELECT * FROM shipments WHERE orderId = ? AND status <> 'canceled' ORDER BY id DESC", [$id]);
    }

    /**
     * Objednávka ve tvaru data.order z GET /api/orders/{code}. Pole, která modul nemá (sklad, zdroj, kurzy, dárky),
     * chybí, přehled s důvody je v README.
     *
     * @param array<string, mixed> $o řádek evidence
     * @return array<string, mixed>
     */
    public function document(array $o): array
    {
        $items = [];
        $methods = ['shipping' => [], 'billing' => []];
        $sum = ['withoutVat' => 0, 'vat' => 0];
        foreach ($this->db->all('SELECT * FROM orderItems WHERE orderId = ? ORDER BY id', [$o['id']]) as $i) {
            $total = Money::price($i['price'] * $i['amount'], $i['vatRate']);
            $items[] = [
                'itemId' => $i['id'], 'itemType' => $i['itemType'], 'code' => $i['code'], 'name' => $i['name'],
                'remark' => $i['remark'], 'amount' => $i['amount'] . '.000', 'amountUnit' => $i['itemType'] === 'product' ? 'ks' : null,
                'weight' => $i['weight'] === null ? null : number_format($i['weight'] / 1000, 3, '.', ''),
                'itemPrice' => $total, 'unitPrice' => Money::price($i['price'], $i['vatRate']),
                'mainImage' => $i['image'] === null ? null : ['name' => $i['image']],
            ];
            foreach (array_keys($sum) as $k) {
                $sum[$k] += (int) Money::minor($total[$k]);
            }
            if (isset($methods[$i['itemType']])) {
                $methods[$i['itemType']][] = ['itemId' => $i['id'], 'guid' => $i['code'], 'name' => $i['name']];
            }
        }
        $pay = $this->payment($o['id']);
        $parcel = $this->shipment($o['id']);
        $method = static fn (array $m): array => ['guid' => $m['guid'], 'name' => $m['name']];
        $waiting = $o['statusId'] === self::RECEIVED && $pay['status'] === 'NEW' && $pay['until'] > time() + 60;
        $admin = (string) ($this->shop->config['overviewUrl'] ?? '');
        return [
            'code' => $o['code'], 'guid' => $o['guid'],
            'creationTime' => Shop::time($o['creationTime']), 'changeTime' => Shop::time($o['changeTime']),
            'email' => $o['email'], 'phone' => $o['phone'],
            'addressesEqual' => $o['deliveryAddress'] === null,
            'vatPayer' => (bool) $o['vatPayer'], 'vatMode' => 'Normal',
            'billingMethod' => ['id' => $o['billingMethodId'], 'name' => self::BILLING_METHODS[$o['billingMethodId']]],
            'paymentMethod' => $method($methods['billing'][0]),
            'shipping' => $method($methods['shipping'][0]),
            'shippingDetails' => self::unpack($o['shippingDetails']),
            'adminUrl' => $admin === '' ? null : "$admin?code={$o['code']}",
            'status' => ['id' => $o['statusId'], 'name' => self::STATUSES[$o['statusId']]],
            'price' => ['vat' => Money::text($sum['vat']), 'toPay' => Money::text($o['toPay']), 'currencyCode' => $o['currencyCode'],
                'withoutVat' => Money::text($sum['withoutVat']), 'withVat' => Money::text($o['toPay'])],
            'paid' => (bool) $o['paid'],
            'billingAddress' => self::unpack($o['billingAddress']),
            'deliveryAddress' => self::unpack($o['deliveryAddress']),
            'onlinePaymentLink' => $waiting ? $pay['url'] : null,
            'paymentMethods' => array_map(static fn (array $m): array => ['paymentMethod' => $method($m), 'itemId' => $m['itemId']],
                $methods['billing']),
            'shippings' => array_map(static fn (array $m): array => ['shipping' => $method($m), 'itemId' => $m['itemId']],
                $methods['shipping']),
            'items' => $items,
            'notes' => ['customerRemark' => $o['customerRemark'], 'eshopRemark' => $o['eshopRemark'],
                'trackingNumber' => $parcel['trackingNumber'] ?? null, 'trackingUrl' => $parcel['trackingUrl'] ?? null],
            'paymentTransactions' => $pay['sessionId'] === null ? [] : [['transactionId' => $pay['transactionId'] ?? $pay['sessionId'],
                'price' => Money::text($pay['price']), 'status' => $pay['status'],
                'creationTime' => Shop::time($pay['creationTime']), 'changeTime' => Shop::time($pay['changeTime'])]],
        ];
    }

    // ── zápis ──
    public function event(int $id, string $text, ?string $user = null): void
    {
        $this->db->insert('history', ['orderId' => $id, 'creationTime' => time(), 'text' => $text, 'userName' => $user]);
    }

    public function setStatus(int $id, int $status): void
    {
        $this->db->update('orders', $id, ['statusId' => $status, 'changeTime' => time()]);
    }

    /** Předá událost měření, když ho web má. */
    public function measure(string $kind, int $id): void
    {
        if ((new Measurement($this->shop))->on()) {
            Jobs::add($this->db, $kind, $id);
        }
    }

    /** @param array<string, mixed> $row */
    private function setPayment(int $id, array $row): void
    {
        $this->db->update('payments', $this->payment($id)['id'], $row + ['changeTime' => time()]);
    }

    /** Zapíše, že se má u dopravce založit zásilka. Založí ji úloha po odpovědi. */
    public function request(int $id): void
    {
        $now = time();
        $parcel = $this->shipment($id);
        if ($parcel === null) {
            $this->db->insert('shipments', ['guid' => self::guid(), 'orderId' => $id, 'status' => 'requested',
                'creationTime' => $now, 'changeTime' => $now]);
        } else {
            $this->db->update('shipments', $parcel['id'], ['status' => 'requested', 'error' => null, 'changeTime' => $now]);
        }
        Jobs::again($this->db, 'shipment', $id);
    }

    // ── vstup ──
    /**
     * Text z těla požadavku podle cesty (billingAddress.city), bez řídicích znaků a zkrácený.
     *
     * @param array<string, mixed> $in
     */
    private function text(array $in, string $path, int $max, bool $lines = false): string
    {
        $v = $in;
        foreach (explode('.', $path) as $k) {
            $v = is_array($v) ? ($v[$k] ?? null) : null;
        }
        $v = is_scalar($v) ? (string) $v : '';
        if (!mb_check_encoding($v, 'UTF-8')) {
            return '';
        }
        $v = $lines ? preg_replace('~[^\P{C}\n]~u', '', str_replace("\r\n", "\n", $v)) : preg_replace('~[\p{C}\s]+~u', ' ', $v);
        return mb_substr(trim((string) $v), 0, $max);
    }

    /**
     * Údaje zákazníka. Fakturační adresa je v objednávce vždy, i když si zákazník kus vyzvedne: patří na doklad
     * a podle ní se vrací zboží. Chyby se vrací najednou, ať je stránka ukáže u polí. Stejně ověří údaje, které
     * v přehledu opravil prodejce.
     *
     * @param array<string, mixed> $in
     * @param string $delivery personal, address, branch
     * @return array{email: string, phone: string, billingAddress: array<string, ?string>,
     *     deliveryAddress: ?array<string, ?string>, shippingDetails: ?array<string, mixed>, customerRemark: ?string}
     */
    public function customer(array $in, string $delivery): array
    {
        $errors = [];
        $email = $this->text($in, 'email', 100);
        if ($email === '' || !filter_var($email, FILTER_VALIDATE_EMAIL)) {
            $errors['email'] = $email === '' ? 'missing' : 'invalid';
        }
        $typed = $this->text($in, 'phone', 32);
        $phone = self::phone($typed);
        if ($phone === null) {
            $errors['phone'] = $typed === '' ? 'missing' : 'invalid';
        }
        $billing = $this->address($in, 'billingAddress', $errors);
        $other = $delivery === 'address' && ($in['addressesEqual'] ?? true) === false
            ? $this->address($in, 'deliveryAddress', $errors) : null;
        $branch = null;
        if ($delivery === 'branch') {
            $carrier = $this->text($in, 'shippingDetails.carrierId', 16);
            $branch = ['branchId' => $this->text($in, 'shippingDetails.branchId', 32)];
            foreach (['name' => 120, 'place' => 120, 'street' => 120, 'city' => 80, 'zipCode' => 12, 'countryCode' => 2] as $k => $max) {
                $branch[$k] = $this->text($in, "shippingDetails.$k", $max) ?: null;
            }
            $branch['carrierId'] = ctype_digit($carrier) ? (int) $carrier : null;
            if (!preg_match('~^[\w-]+$~', $branch['branchId']) || $branch['name'] === null) {
                $errors['shippingDetails'] = 'missing';
            }
        }
        if ($errors) {
            throw Refused::fields($errors);
        }
        return ['email' => $email, 'phone' => (string) $phone, 'billingAddress' => $billing, 'deliveryAddress' => $other,
            'shippingDetails' => $branch, 'customerRemark' => $this->text($in, 'notes.customerRemark', 1000, true) ?: null];
    }

    /**
     * Adresa podle orderCreate: streetWithNr rozdělí na ulici a číslo, protože dopravce je chce zvlášť. IČO a DIČ patří
     * jen k fakturační adrese a k firmě.
     *
     * @param array<string, mixed> $in
     * @param array<string, string> $errors
     * @return array<string, ?string>
     */
    private function address(array $in, string $key, array &$errors): array
    {
        $a = ['company' => $this->text($in, "$key.company", 100) ?: null, 'fullName' => $this->text($in, "$key.fullName", 64),
            'street' => null, 'houseNumber' => null, 'city' => $this->text($in, "$key.city", 32),
            'zip' => (string) preg_replace('~\D~', '', $this->text($in, "$key.zip", 12)),
            'countryCode' => $this->shop->eshop()['billingInformation']['country']['countryCode']];
        if (!str_contains($a['fullName'], ' ')) {
            $errors["$key.fullName"] = $a['fullName'] === '' ? 'missing' : 'invalid';     // jméno i příjmení
        }
        $street = $this->text($in, "$key.streetWithNr", 60);
        if (preg_match('~^(.{1,32}?)[ ,]+(\d[\w/\- ]{0,15})$~u', $street, $m)) {
            [$a['street'], $a['houseNumber']] = [$m[1], str_replace(' ', '', $m[2])];
        } else {
            $errors["$key.streetWithNr"] = $street === '' ? 'missing' : 'invalid';
        }
        if ($a['city'] === '') {
            $errors["$key.city"] = 'missing';
        }
        if (strlen($a['zip']) !== 5) {
            $errors["$key.zip"] = $a['zip'] === '' ? 'missing' : 'invalid';
        }
        if ($key !== 'billingAddress') {
            return $a;
        }
        $company = $this->text($in, "$key.companyId", 18);
        $vat = strtoupper(str_replace(' ', '', $this->text($in, "$key.vatId", 20)));
        $a += ['companyId' => $company === '' ? null : self::companyId($company, (string) $a['countryCode']),
            'vatId' => $vat === '' ? null : $vat];
        if ($a['company'] !== null || $company !== '' || $vat !== '') {
            // doklad na firmu potřebuje název i IČO
            if ($a['company'] === null) {
                $errors["$key.company"] = 'missing';
            }
            if ($a['companyId'] === null) {
                $errors["$key.companyId"] = $company === '' ? 'missing' : 'invalid';
            }
            if ($vat !== '' && !preg_match('~^[A-Z]{2}[0-9A-Z]{2,14}$~', $vat)) {
                $errors["$key.vatId"] = 'invalid';
            }
        }
        return $a;
    }

    /** Telefon na tvar +420123456789, null = to není telefon. */
    public static function phone(string $v): ?string
    {
        $v = preg_replace('~[\s()./-]+~u', '', $v);
        $v = preg_replace('~^00~', '+', (string) $v);
        if (preg_match('~^\d{9}$~', (string) $v)) {
            $v = '+420' . $v;
        }
        return preg_match('~^\+\d{9,15}$~', (string) $v) ? $v : null;
    }

    /** IČO bez mezer. České má osm číslic a poslední je kontrolní, null = nesedí. */
    public static function companyId(string $v, string $country): ?string
    {
        $v = (string) preg_replace('~\s~u', '', $v);
        if ($country !== 'CZ') {
            return preg_match('~^[0-9A-Za-z-]{4,18}$~', $v) ? $v : null;
        }
        if (!preg_match('~^\d{6,8}$~', $v)) {
            return null;
        }
        $v = str_pad($v, 8, '0', STR_PAD_LEFT);
        $sum = 0;
        for ($i = 0; $i < 7; $i++) {
            $sum += (8 - $i) * (int) $v[$i];
        }
        return (11 - $sum % 11) % 10 === (int) $v[7] ? $v : null;
    }

    private function limit(string $kind, string $client): void
    {
        $n = (int) $this->db->value('SELECT COUNT(*) FROM attempts WHERE client = ? AND kind = ? AND time > ?',
            [$client, $kind, time() - 3600]);
        if ($n >= self::LIMITS[$kind]) {
            throw new Refused('too-many-requests', [], 429);
        }
        $this->db->insert('attempts', ['client' => $client, 'kind' => $kind, 'time' => time()]);
    }

    /** Číslo objednávky: rok a pořadí, nejvýš deset číslic. Hodí se i jako variabilní symbol. */
    private function nextCode(): string
    {
        $year = date('Y');
        $this->db->run('INSERT INTO counters (year, last) VALUES (?, 1) ON CONFLICT (year) DO UPDATE SET last = last + 1', [$year]);
        return $year . str_pad((string) $this->db->value('SELECT last FROM counters WHERE year = ?', [$year]), 4, '0', STR_PAD_LEFT);
    }

    /** Náhodné UUID, ve tvaru guid ze Shoptetu. */
    private static function guid(): string
    {
        $b = random_bytes(16);
        $b[6] = chr(ord($b[6]) & 0x0f | 0x40);
        $b[8] = chr(ord($b[8]) & 0x3f | 0x80);
        return vsprintf('%s%s-%s-%s-%s-%s%s%s', str_split(bin2hex($b), 4));
    }

    /** @param ?array<string, mixed> $v */
    public static function pack(?array $v): ?string
    {
        return $v === null ? null : json_encode($v, JSON_UNESCAPED_UNICODE | JSON_UNESCAPED_SLASHES | JSON_THROW_ON_ERROR);
    }

    /** @return ?array<string, mixed> */
    private static function unpack(?string $v): ?array
    {
        return $v === null ? null : json_decode($v, true);
    }

    /** Uloží znění obchodních podmínek, se kterým zákazník souhlasí, a vrátí jeho otisk. */
    private function terms(): string
    {
        $text = Letter::plain($this->shop->page($this->shop->web['terms'])
            ?? throw new SetupError('Na webu chybí stránka ' . $this->shop->web['terms'] . '.'));
        $hash = substr(hash('sha256', $text), 0, 16);
        $this->db->insert('terms', ['hash' => $hash, 'creationTime' => time(), 'text' => $text], 'OR IGNORE');
        return $hash;
    }
}
