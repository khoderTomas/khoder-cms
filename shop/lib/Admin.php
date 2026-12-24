<?php
declare(strict_types=1);

namespace Cms\Shop;

use Cms\Refused;

/** Přehled objednávek pro správce webu. Volá ho jen server editoru s tokenem (sprava.php). */
final class Admin
{
    private const PAGE = 30;
    private const REFUND_DAYS = 14;          // § 1832 občanského zákoníku
    /** Kam jde objednávku posunout ručně, podle toho, jak se zboží předává. První možnost je další krok. */
    private const MOVES = [
        'personal' => [Orders::PROCESSING => [Orders::READY, Orders::DONE], Orders::READY => [Orders::DONE, Orders::PROCESSING],
            Orders::DONE => [Orders::READY]],
        'own' => [Orders::PROCESSING => [Orders::DONE], Orders::DONE => [Orders::PROCESSING]],
        'carrier' => [Orders::PROCESSING => [Orders::SENT], Orders::SENT => [Orders::PROCESSING]],
    ];
    /** E-mail, který zákazníkovi nedošel a sám už se znovu nepošle. */
    private const LOST = "status = 'failed' AND kind LIKE 'mail-%' AND kind NOT LIKE '%-seller'";
    private const TODO = '(o.statusId IN (' . Orders::PROCESSING . ', ' . Orders::READY . ') OR o.problem IS NOT NULL
        OR EXISTS (SELECT 1 FROM withdrawals w WHERE w.orderId = o.id AND w.closedTime IS NULL)
        OR EXISTS (SELECT 1 FROM jobs j WHERE j.orderId = o.id AND j.' . self::LOST . '))';

    private readonly Store $db;
    private readonly Orders $orders;

    /** @param string $user kdo v editoru pracuje, zapisuje se do historie objednávky */
    public function __construct(private readonly Shop $shop, private readonly string $user = '')
    {
        $this->db = $shop->store();
        $this->orders = new Orders($shop);
    }

    // ── čtení ──
    /** Kolik objednávek a odstoupení čeká na člověka. */
    public function count(): int
    {
        return (int) $this->db->value('SELECT COUNT(*) FROM orders o WHERE ' . self::TODO)
            + (int) $this->db->value('SELECT COUNT(*) FROM withdrawals WHERE closedTime IS NULL AND orderId IS NULL');
    }

    /**
     * Seznam ve tvaru GET /api/orders (orders a paginator) a k němu, co čeká na prodejce.
     *
     * @param string $list paid, unpaid
     */
    public function overview(string $list, string $q, int $page): array
    {
        $where = $list === 'unpaid' ? 'o.paid = 0' : 'o.paid = 1';
        $params = [];
        if ($q !== '') {
            // hledá se napříč, ať člověk nemusí vědět, v kterém seznamu objednávka je. LIKE v SQLite nezná velikost
            // písmen mimo ASCII, proto oba tvary
            $like = static fn (string $s): string => '%' . strtr($s, ['%' => '\%', '_' => '\_', '\\' => '\\\\']) . '%';
            $columns = ['o.code', 'o.email', 'o.fullName', 'o.company', 'i.name'];
            $where = '(' . implode(' OR ', array_map(static fn (string $c): string => "$c LIKE ? ESCAPE '\\' OR $c LIKE ? ESCAPE '\\'",
                $columns)) . " OR o.phone LIKE ? ESCAPE '\\')";
            foreach ($columns as $c) {
                array_push($params, $like($q), $like(mb_convert_case($q, MB_CASE_TITLE)));
            }
            $params[] = $like(str_replace(' ', '', $q));
        }
        $total = (int) $this->db->value("SELECT COUNT(*) FROM orders o JOIN orderItems i ON i.orderId = o.id AND i.itemType = 'product'
            WHERE $where", $params);
        $page = max(1, $page);
        return [
            'test' => $this->shop->gateway()->test(),
            'notices' => $this->notices(),
            'todo' => $this->rows(self::TODO, [], 200, 0, 'ASC'),
            // jen ta, ke kterým se nenašla objednávka; ostatní jsou krokem své objednávky
            'withdrawals' => array_map($this->withdrawal(...), $this->db->all(
                'SELECT * FROM withdrawals WHERE closedTime IS NULL AND orderId IS NULL ORDER BY id')),
            'soldProducts' => $this->sold(),
            'counts' => [
                'paid' => (int) $this->db->value('SELECT COUNT(*) FROM orders WHERE paid = 1'),
                'unpaid' => (int) $this->db->value('SELECT COUNT(*) FROM orders WHERE paid = 0'),
            ],
            'orders' => $this->rows($where, $params, self::PAGE, ($page - 1) * self::PAGE),
            'paginator' => ['totalCount' => $total, 'page' => $page, 'pageCount' => max(1, (int) ceil($total / self::PAGE)),
                'itemsPerPage' => self::PAGE],
        ];
    }

    /** Prodané kusy, které web pořád nabízí: čekají na přesunutí v datech webu, nebo na publikaci. */
    private function sold(): array
    {
        $out = [];
        foreach ($this->db->all('SELECT o.*, c.code AS product FROM claims c JOIN orders o ON o.id = c.orderId
            WHERE c.until IS NULL ORDER BY o.id') as $o) {
            if ($this->shop->product($o['product']) !== null) {
                $out[] = ['code' => $o['product'], 'name' => $this->orders->product($o['id'])['name'], 'orderCode' => $o['code'],
                    'release' => $this->options($o)['release']];
            }
        }
        return $out;
    }

    /**
     * @param list<mixed> $params
     * @return list<array<string, mixed>>
     */
    private function rows(string $where, array $params, int $limit, int $from, string $order = 'DESC'): array
    {
        $rows = $this->db->all("SELECT o.* FROM orders o JOIN orderItems i ON i.orderId = o.id AND i.itemType = 'product'
            WHERE $where ORDER BY COALESCE(o.paidTime, o.creationTime) $order, o.id $order LIMIT ? OFFSET ?",
            [...$params, $limit, $from]);
        return array_map(function (array $o): array {
            $d = $this->orders->document($o);
            $item = $d['items'][0];
            return ['code' => $d['code'], 'guid' => $d['guid'], 'creationTime' => $d['creationTime'], 'changeTime' => $d['changeTime'],
                'fullName' => $o['fullName'], 'company' => $o['company'], 'email' => $d['email'], 'phone' => $d['phone'],
                'remark' => $o['customerRemark'], 'status' => $d['status'], 'shipping' => $d['shipping'],
                'paymentMethod' => $d['paymentMethod'], 'price' => $d['price'], 'paid' => $d['paid'],
                'product' => ['code' => $item['code'], 'name' => $item['name'], 'mainImage' => $item['mainImage']]]
                + $this->extra($o, $d);
        }, $rows);
    }

    /**
     * Co má přehled navíc proti Shoptetu, stejné v seznamu i v detailu: časy platby, zkušební režim a další krok.
     *
     * @param array<string, mixed> $o
     * @param array<string, mixed> $d dokument objednávky
     * @return array<string, mixed>
     */
    private function extra(array $o, array $d): array
    {
        $pay = $this->orders->payment($o['id']);
        $parcel = $this->orders->shipment($o['id']);
        $gateway = $this->shop->gateway($pay['gateway']);
        $step = $this->step($o, $parcel);
        $w = $step !== 'withdrawal' ? null : $this->withdrawal($this->db->one(
            'SELECT * FROM withdrawals WHERE orderId = ? AND closedTime IS NULL ORDER BY id', [$o['id']]));
        $lost = $step !== 'mail' ? null : $this->db->one('SELECT kind, error FROM jobs WHERE orderId = ? AND ' . self::LOST, [$o['id']]);
        return [
            'paidTime' => Shop::time($o['paidTime']),
            'claimedUntil' => $o['statusId'] === Orders::RECEIVED ? Shop::time($pay['until']) : null,
            'refunded' => $pay['refunded'] > 0 ? Money::text($pay['refunded']) : null,
            'test' => (bool) $pay['test'],
            'delivery' => $o['delivery'], 'carrier' => $o['carrier'],
            'place' => $o['delivery'] === 'personal' ? null : Jobs::place($d),
            'payment' => $pay['transactionId'] === null ? null
                : ['gateway' => $gateway->name(), 'url' => $gateway->link($pay['transactionId'])],
            'shipment' => $parcel === null ? null : ['status' => $parcel['status'], 'trackingNumber' => $parcel['trackingNumber'],
                'trackingUrl' => $parcel['trackingUrl'], 'note' => $parcel['error']],
            'next' => ['step' => $step, 'options' => $this->options($o), 'withdrawalId' => $w['id'] ?? null,
                'refundUntil' => $w['refundUntil'] ?? null,
                'reason' => match ($step) {
                    'withdrawal' => $w['error'],
                    'problem' => $o['problem'],
                    'shipment-failed', 'shipment-unsure' => $parcel['error'],
                    'mail' => Jobs::NAMES[$lost['kind']] . ' se nepodařilo odeslat. ' . $lost['error'],
                    default => null,
                }],
        ];
    }

    /**
     * Co má prodejce udělat teď. Kód, text k němu má editor: withdrawal, problem, mail (zákazníkovi nedošel e-mail, dřív
     * než další práce: o tom, co se s objednávkou děje, neví), shipment-requested (zakládá se), shipment-created (podat),
     * shipment-failed, shipment-unsure (nejisté založení), send (bez zásilky dopravce), prepare, hand-over, deliver.
     *
     * @param array<string, mixed> $o
     * @param ?array<string, mixed> $parcel
     */
    private function step(array $o, ?array $parcel): ?string
    {
        return match (true) {
            $this->db->one('SELECT 1 FROM withdrawals WHERE orderId = ? AND closedTime IS NULL', [$o['id']]) !== null => 'withdrawal',
            $o['problem'] !== null => 'problem',
            $this->db->one('SELECT 1 FROM jobs WHERE orderId = ? AND ' . self::LOST, [$o['id']]) !== null => 'mail',
            $o['statusId'] === Orders::READY => 'hand-over',
            $o['statusId'] !== Orders::PROCESSING => null,
            $o['delivery'] === 'personal' => 'prepare',
            $o['carrier'] === null => 'deliver',
            $parcel === null => 'send',
            $parcel['status'] === 'created' => 'shipment-created',
            $parcel['status'] === 'request_failed' => 'shipment-failed',
            default => $parcel['error'] === null ? 'shipment-requested' : 'shipment-unsure',
        };
    }

    /**
     * Co teď jde s objednávkou udělat: stavy, do kterých ji posunout, štítek, založení a zrušení zásilky, oprava údajů
     * a vrácení kusu do prodeje.
     *
     * @param array<string, mixed> $o
     * @return array{statuses: list<array{id: int, name: string}>, label: bool, create: bool, cancel: bool, edit: bool, release: bool}
     */
    private function options(array $o): array
    {
        $kind = $o['delivery'] === 'personal' ? 'personal' : ($o['carrier'] === null ? 'own' : 'carrier');
        $test = (bool) $this->orders->payment($o['id'])['test'];
        $parcel = $this->orders->shipment($o['id']);
        $open = $kind === 'carrier' && $o['statusId'] === Orders::PROCESSING && !$test;
        // kus jde vrátit do prodeje, když se vrátily peníze, zákazník odstoupil nebo šlo jen o zkoušku, a taky po předání:
        // prodejce vyrobil další stejný
        $back = $test || in_array($o['statusId'], [Orders::CANCELED, Orders::SENT, Orders::DONE], true)
            || $this->db->one('SELECT 1 FROM withdrawals WHERE orderId = ?', [$o['id']]) !== null;
        return [
            'statuses' => array_map(static fn (int $id): array => ['id' => $id, 'name' => Orders::STATUSES[$id]],
                self::MOVES[$kind][$o['statusId']] ?? []),
            'label' => ($parcel['status'] ?? '') === 'created',
            'create' => $open && ($parcel === null || $parcel['status'] === 'request_failed'
                || ($parcel['status'] === 'requested' && $parcel['error'] !== null)),
            'cancel' => $open && ($parcel['status'] ?? '') === 'created',
            'edit' => $o['paid'] === 1 && $o['statusId'] !== Orders::CANCELED,
            'release' => $back && $this->db->one('SELECT 1 FROM claims WHERE orderId = ? AND until IS NULL', [$o['id']]) !== null,
        ];
    }

    /** @param array<string, mixed> $w */
    private function withdrawal(array $w): array
    {
        return ['id' => $w['id'], 'creationTime' => Shop::time($w['creationTime']), 'fullName' => $w['fullName'],
            'email' => $w['email'], 'contract' => $w['contract'],
            'refundUntil' => Shop::time($w['creationTime'] + self::REFUND_DAYS * 86400), 'closedTime' => Shop::time($w['closedTime']),
            // potvrzení, které zákazníkovi trvale neodešlo, musí prodejce předat jinak (§ 1830a)
            'error' => $this->db->value("SELECT error FROM jobs WHERE withdrawalId = ? AND kind = 'mail-withdrawal' AND status = 'failed'",
                [$w['id']])];
    }

    /** Objednávka ve tvaru GET /api/orders/{code} (order), historie, zásilky a co má přehled navíc. */
    public function detail(string $code): array
    {
        $o = $this->orders->byCode($code);
        $d = $this->orders->document($o);
        $item = $this->orders->product($o['id']);
        return [
            'order' => $d,
            'orderHistory' => array_map(static fn (array $h): array => ['id' => $h['id'],
                'creationTime' => Shop::time($h['creationTime']), 'text' => $h['text'], 'type' => 'system',
                'system' => $h['userName'] === null, 'user' => $h['userName'] === null ? null : ['name' => $h['userName']]],
                $this->db->all('SELECT * FROM history WHERE orderId = ? ORDER BY id DESC', [$o['id']])),
            'shipments' => array_map(static fn (array $s): array => ['guid' => $s['guid'], 'orderCode' => $o['code'],
                'status' => $s['status'], 'packages' => [['weight' => $item['weight'] === null ? null
                    : number_format($item['weight'] / 1000, 3, '.', ''),
                    'width' => self::cm($item['width']), 'height' => self::cm($item['height']), 'depth' => self::cm($item['depth']),
                    'trackingNumber' => $s['trackingNumber'], 'trackingUrl' => $s['trackingUrl']]], 'note' => $s['error']],
                $this->db->all('SELECT * FROM shipments WHERE orderId = ? ORDER BY id', [$o['id']])),
            'withdrawals' => array_map($this->withdrawal(...),
                $this->db->all('SELECT * FROM withdrawals WHERE orderId = ? ORDER BY id', [$o['id']])),
            'emails' => array_map(static fn (array $j): array => ['kind' => $j['kind'], 'name' => Jobs::NAMES[$j['kind']],
                'status' => $j['status'], 'error' => $j['error']],
                $this->db->all("SELECT * FROM jobs WHERE orderId = ? AND kind LIKE 'mail-%' ORDER BY id", [$o['id']])),
            'visit' => (new Measurement($this->shop))->visit($o['code']),
            'productUrl' => $item['url'],
            'productClaimed' => $this->db->one('SELECT 1 FROM claims WHERE code = ?', [$item['code']]) !== null,
        ] + $this->extra($o, $d);
    }

    private static function cm(?int $mm): ?float
    {
        return $mm === null ? null : $mm / 10;
    }

    /** Co na nastavení chybí. Jen místní kontrola, ven se kvůli přehledu nevolá. */
    private function notices(): array
    {
        $out = [];
        $has = fn (string $s, string $k): bool => !empty($this->shop->config[$s][$k]);
        if ($this->shop->gatewayCode() === 'stripe' && !$has('stripe', 'webhookSecret')) {
            $out[] = 'Chybí podpis oznámení Stripe (stripe.webhookSecret). Bez něj se o zaplacení dozvíme, až když se zákazník vrátí na web.';
        } elseif ($this->db->one('SELECT 1 FROM orders WHERE paidTime < ?', [time() - 600]) !== null
            && $this->db->one('SELECT 1 FROM notifications') === null) {
            $out[] = 'Platební brána zatím neposlala žádné oznámení. Zkontrolujte u ní adresu oznámení (webhook).';
        }
        if (!$has('mail', 'host') || !$has('mail', 'from')) {
            $out[] = 'Chybí nastavení pošty (mail.host, mail.from). Zákazníci nedostávají potvrzení objednávky.';
        } else {
            $e = $this->db->value("SELECT error FROM jobs WHERE status = 'failed' AND kind LIKE '%-seller' AND next > ? ORDER BY id DESC",
                [time() - 7 * 86400]);
            if ($e !== null) {
                $out[] = "E-maily o nových objednávkách a odstoupeních k vám nechodí. $e";
            }
        }
        $carriers = array_map(static fn (array $m): ?string => $m['shippingCompany']['code'] ?? null,
            $this->shop->eshop()['shippingMethods'] ?? []);
        if (in_array('zasilkovna', $carriers, true) && (!$has('zasilkovna', 'apiKey') || !$has('zasilkovna', 'apiPassword'))) {
            $out[] = 'Chybí přístup k Zásilkovně (zasilkovna.apiKey, zasilkovna.apiPassword). Zákazník nevybere výdejní místo a zásilky se nezaloží.';
        }
        return $out;
    }

    public function label(string $code): string
    {
        $o = $this->orders->byCode($code);
        $parcel = $this->orders->shipment($o['id']);
        if (($parcel['status'] ?? '') !== 'created') {
            throw new Refused('shipment-not-created');
        }
        return $this->shop->carrier($o['carrier'])->label($parcel['packetId']);
    }

    // ── zápis ──
    /** PATCH …/status: posune objednávku do jiného stavu. Bez $quiet dá zákazníkovi vědět. */
    public function status(string $code, int $status, bool $quiet): void
    {
        $this->db->tx(function () use ($code, $status, $quiet): void {
            $o = $this->orders->byCode($code);
            if (!in_array($status, array_column($this->options($o)['statuses'], 'id'), true)) {
                throw new Refused('record-already-changed');
            }
            $this->orders->setStatus($o['id'], $status);
            $back = $status === Orders::PROCESSING || $o['statusId'] === Orders::DONE;
            $this->event($o['id'], ($back ? 'Vráceno do stavu ' : 'Nový stav: ') . Orders::STATUSES[$status] . '.');
            $kind = [Orders::READY => 'mail-ready', Orders::SENT => 'mail-sent'][$status] ?? null;
            if (!$quiet && !$back && $kind !== null) {
                Jobs::again($this->db, $kind, $o['id']);
            }
        });
    }

    /**
     * PATCH …/head: prodejce opraví, co zákazník zadal špatně (telefon, který dopravce odmítl, překlep v adrese). Tělo je
     * stejné jako u objednávky, doprava a výdejní místo zůstávají.
     *
     * @param array<string, mixed> $in
     */
    public function head(string $code, array $in): void
    {
        $this->db->tx(function () use ($code, $in): void {
            $o = $this->orders->byCode($code);
            if (!$this->options($o)['edit']) {
                throw new Refused('record-already-changed');
            }
            $d = $this->orders->document($o);
            $new = $this->orders->customer(['shippingDetails' => $d['shippingDetails']] + $in, $o['delivery']);
            $changed = array_keys(array_filter([
                'e-mail' => $new['email'] !== $o['email'], 'telefon' => $new['phone'] !== $o['phone'],
                'fakturační údaje' => $new['billingAddress'] !== $d['billingAddress'],
                'doručovací adresa' => $new['deliveryAddress'] !== $d['deliveryAddress']]));
            if (!$changed) {
                return;
            }
            $this->db->update('orders', $o['id'], ['email' => $new['email'], 'phone' => $new['phone'],
                'fullName' => $new['billingAddress']['fullName'], 'company' => $new['billingAddress']['company'],
                'billingAddress' => Orders::pack($new['billingAddress']), 'deliveryAddress' => Orders::pack($new['deliveryAddress']),
                'changeTime' => time()]);
            $this->event($o['id'], 'Upravené údaje zákazníka: ' . implode(', ', $changed) . '.');
        });
    }

    /** PATCH …/notes: poznámka prodejce, zákazník ji nevidí. */
    public function notes(string $code, string $remark): void
    {
        $o = $this->orders->byCode($code);
        $remark = mb_substr(trim((string) preg_replace('~[^\P{C}\n]~u', '', str_replace("\r\n", "\n", $remark))), 0, 2000);
        $this->db->update('orders', $o['id'], ['eshopRemark' => $remark === '' ? null : $remark, 'changeTime' => time()]);
    }

    /** Založí zásilku (znovu), zruší ji, nebo zapíše číslo zásilky, kterou prodejce založil u dopravce sám. */
    public function shipment(string $code, string $action, string $number): void
    {
        $o = $this->orders->byCode($code);
        if (!in_array($action, ['create', 'cancel', 'link'], true)
            || !$this->options($o)[$action === 'cancel' ? 'cancel' : 'create']) {
            throw new Refused($this->orders->payment($o['id'])['test'] ? 'test-order' : 'record-already-changed');
        }
        $parcel = $this->orders->shipment($o['id']);
        if ($action === 'create') {
            $this->orders->request($o['id']);
            (new Jobs($this->shop))->run('shipment');    // hned, ať editor ukáže, jak to dopadlo
            return;
        }
        $carrier = $this->shop->carrier($o['carrier']);
        if ($action === 'cancel') {
            $carrier->cancel($parcel['packetId']);
            $this->db->update('shipments', $parcel['id'], ['status' => 'canceled', 'changeTime' => time()]);
            $this->event($o['id'], "Zásilka {$parcel['trackingNumber']} je zrušená.");
            return;
        }
        $p = $carrier->known($number) ?? throw new Refused('invalid-tracking-number', [], 422);
        $this->db->tx(function () use ($o, $p): void {
            $this->orders->request($o['id']);
            $this->db->run("DELETE FROM jobs WHERE kind = 'shipment' AND orderId = ? AND status = 'waiting'", [$o['id']]);
            $this->db->update('shipments', $this->orders->shipment($o['id'])['id'], ['status' => 'created'] + $p);
            $this->event($o['id'], "Doplněná zásilka {$p['trackingNumber']}.");
        });
    }

    /** Pošle e-mail znovu, nebo nepovedený e-mail odloží jako vyřešený. */
    public function email(string $code, string $kind, bool $resolved): void
    {
        $o = $this->orders->byCode($code);
        if ($this->db->one('SELECT 1 FROM jobs WHERE orderId = ? AND kind = ?', [$o['id'], $kind]) === null) {
            throw new Refused('record-already-changed');
        }
        if ($resolved) {
            $this->db->run("UPDATE jobs SET status = 'resolved' WHERE orderId = ? AND kind = ? AND status = 'failed'", [$o['id'], $kind]);
            $this->event($o['id'], Jobs::NAMES[$kind] . ' se už posílat nebude, vyřešeno jinak.');
            return;
        }
        Jobs::again($this->db, $kind, $o['id']);
    }

    /** Odstoupení je vyřízené: peníze jsou vrácené, nebo se se zákazníkem dohodlo jinak. */
    public function closeWithdrawal(int $id): void
    {
        $w = $this->db->one('SELECT * FROM withdrawals WHERE id = ?', [$id]) ?? throw new Refused('withdrawal-not-found', [], 404);
        $this->db->update('withdrawals', $id, ['closedTime' => time()]);
        if ($w['orderId'] !== null) {
            $this->event($w['orderId'], 'Odstoupení je vyřízené.');
        }
    }

    public function closeProblem(string $code): void
    {
        $o = $this->orders->byCode($code);
        if ($o['problem'] === null) {
            throw new Refused('record-already-changed');
        }
        $this->db->tx(function () use ($o): void {
            $this->db->update('orders', $o['id'], ['problem' => null, 'changeTime' => time()]);
            $this->event($o['id'], 'Vyřešeno: ' . $o['problem']);
            // kvůli problému zákazník nedostal potvrzení: objednávka platí dál, tak mu patří
            if ($o['statusId'] === Orders::PROCESSING && $this->db->one('SELECT 1 FROM claims WHERE orderId = ?', [$o['id']]) !== null) {
                Jobs::add($this->db, 'mail-confirmation', $o['id']);
                $this->orders->measure('measure-purchase', $o['id']);
            }
        });
    }

    /** Vrácený kus, nebo další stejný, jde znovu do prodeje. */
    public function release(string $code): void
    {
        $o = $this->orders->byCode($code);
        if (!$this->options($o)['release']) {
            throw new Refused('record-already-changed');
        }
        $this->db->run('DELETE FROM claims WHERE orderId = ?', [$o['id']]);
        $this->event($o['id'], 'Kus je zpátky v prodeji.');
    }

    private function event(int $order, string $text): void
    {
        $this->orders->event($order, $text, $this->user !== '' ? $this->user : null);
    }
}
