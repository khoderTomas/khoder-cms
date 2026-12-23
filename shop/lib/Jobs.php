<?php
declare(strict_types=1);

namespace Cms\Shop;

/**
 * Práce po zaplacení, odstoupení a změně stavu: založení zásilky a e-maily. Úloha vzniká ve stejné transakci jako
 * událost a dělá se až po odpovědi, takže výpadek pošty nebo dopravce objednávku nezastaví a nic se neudělá dvakrát.
 */
final class Jobs
{
    /** Za jak dlouho znovu po 1., 2., … neúspěchu (sekundy). Potom úloha skončí jako failed a čeká na člověka. */
    private const RETRY = [60, 300, 1800, 7200, 43200];
    private const STUCK = 600;

    private readonly Store $db;
    private readonly Orders $orders;

    public function __construct(private readonly Shop $shop)
    {
        $this->db = $shop->store();
        $this->orders = new Orders($shop);
    }

    public static function add(Store $db, string $kind, int $order, int $withdrawal = 0): void
    {
        $db->insert('jobs', ['kind' => $kind, 'orderId' => $order, 'withdrawalId' => $withdrawal, 'next' => time()], 'OR IGNORE');
    }

    /** Totéž ještě jednou na pokyn správce (poslat e-mail znovu, založit zásilku znovu). */
    public static function again(Store $db, string $kind, int $order): void
    {
        $db->run("DELETE FROM jobs WHERE kind = ? AND orderId = ? AND status <> 'running'", [$kind, $order]);
        self::add($db, $kind, $order);
    }

    /** Udělá, co je na řadě, a uklidí. Volá se po každé odpovědi a z cronu. */
    public static function tick(Shop $shop): void
    {
        set_time_limit(180);
        try {
            (new self($shop))->run();
            (new Orders($shop))->sweep();
        } catch (\Throwable $e) {
            error_log('Prodej ' . Http::id() . ': ' . $e);
        }
    }

    /** @param string $kind jen úlohy tohoto druhu */
    public function run(string $kind = ''): void
    {
        $this->stuck();
        $end = time() + 90;
        while (time() < $end) {
            $job = $this->db->one("SELECT * FROM jobs WHERE status = 'waiting' AND next <= ? AND ? IN ('', kind) ORDER BY id LIMIT 1",
                [time(), $kind]);
            if ($job === null) {
                return;
            }
            $mine = $this->db->run("UPDATE jobs SET status = 'running', attempts = attempts + 1, next = ?
                WHERE id = ? AND status = 'waiting'", [time() + self::STUCK, $job['id']])->rowCount() === 1;
            if (!$mine) {
                continue;                       // vzal si ji souběžný požadavek
            }
            $job['attempts']++;
            try {
                if ($job['kind'] === 'shipment') {
                    $this->ship($job['orderId']);
                } else {
                    $this->mail($job);
                }
                $this->db->update('jobs', $job['id'], ['status' => 'done', 'error' => null]);
            } catch (RemoteError | SetupError | Refused $e) {
                $this->failed($job, $e);
            } catch (\Throwable $e) {
                error_log('Prodej ' . Http::id() . ': ' . $e);
                $this->failed($job, $e);
            }
        }
    }

    /** Úlohu, uprostřed které skončil proces, pustí znovu. Zásilku ne: dopravce ji už mohl založit. */
    private function stuck(): void
    {
        foreach ($this->db->all("SELECT * FROM jobs WHERE status = 'running' AND next < ?", [time()]) as $job) {
            if ($job['kind'] === 'shipment') {
                $this->unsure($job['orderId'], 'Zakládání zásilky se přerušilo.');
                $this->db->update('jobs', $job['id'], ['status' => 'failed', 'error' => 'Přerušeno.']);
            } else {
                $this->db->update('jobs', $job['id'], ['status' => 'waiting']);
            }
        }
    }

    /** @param array<string, mixed> $job */
    private function failed(array $job, \Throwable $e): void
    {
        $ship = $job['kind'] === 'shipment';
        $wait = self::RETRY[$job['attempts'] - 1] ?? null;
        // požadavek na zásilku, který dopravce dostal, a trvale odmítnutá adresa příjemce se neopakují
        $final = $wait === null || ($e instanceof RemoteError && ($ship ? $e->sent : $e->status >= 500));
        $this->db->update('jobs', $job['id'], ['error' => $e->getMessage()]
            + ($final ? ['status' => 'failed'] : ['status' => 'waiting', 'next' => time() + $wait]));
        if (!$final || $job['orderId'] === 0) {
            return;
        }
        if (!$ship) {
            $this->orders->event($job['orderId'], self::NAMES[$job['kind']] . ' se nepodařilo odeslat. ' . $e->getMessage());
        } elseif ($e instanceof RemoteError && $e->sent && $e->status !== 400) {
            $this->unsure($job['orderId'], $e->getMessage());
        } else {
            $this->parcel($job['orderId'], ['status' => 'request_failed', 'error' => $e->getMessage()]);
            $this->orders->event($job['orderId'], 'Zásilku se nepodařilo založit. ' . $e->getMessage());
        }
    }

    // ── zásilka ──
    private function ship(int $id): void
    {
        $o = $this->orders->byId($id);
        $parcel = $this->orders->shipment($id);
        if ($parcel === null || $parcel['status'] !== 'requested') {
            return;                             // mezitím zrušená nebo vyřešená ručně
        }
        if ($o['statusId'] !== Orders::PROCESSING
            || $this->db->one('SELECT 1 FROM withdrawals WHERE orderId = ? AND closedTime IS NULL', [$id]) !== null) {
            // vrátily se peníze, zákazník odstoupil, nebo balík odešel jinak
            $this->parcel($id, ['status' => 'canceled']);
            return;
        }
        $p = $this->shop->carrier($o['carrier'])->create($this->orders->document($o), $this->orders->product($id));
        $this->parcel($id, ['status' => 'created', 'error' => null] + $p);
        $this->orders->event($id, "Zásilka {$p['trackingNumber']} je založená.");
    }

    /** Dopravce požadavek asi dostal, ale nevíme, jak dopadl. Druhá zásilka by stála peníze, rozhodne člověk. */
    private function unsure(int $order, string $why): void
    {
        $this->parcel($order, ['error' => $why]);
        $this->orders->event($order, 'Není jisté, jestli se zásilka založila. ' . $why);
    }

    /** @param array<string, mixed> $row */
    private function parcel(int $order, array $row): void
    {
        $this->db->update('shipments', $this->orders->shipment($order)['id'], $row + ['changeTime' => time()]);
    }

    // ── e-maily ──
    public const NAMES = [
        'mail-confirmation' => 'Potvrzení objednávky',
        'mail-seller' => 'Upozornění na objednávku',
        'mail-ready' => 'Oznámení o vyzvednutí',
        'mail-sent' => 'Oznámení o odeslání',
        'mail-withdrawal' => 'Potvrzení odstoupení',
        'mail-withdrawal-seller' => 'Upozornění na odstoupení',
    ];

    /** @param array<string, mixed> $job */
    private function mail(array $job): void
    {
        $config = $this->shop->config['mail'] ?? throw new SetupError('V nastavení prodeje chybí mail.');
        $eshop = $this->shop->eshop();
        $toSeller = str_ends_with($job['kind'], '-seller');
        if ($job['withdrawalId'] > 0) {
            $w = $this->db->one('SELECT * FROM withdrawals WHERE id = ?', [$job['withdrawalId']])
                ?? throw new Refused('withdrawal-not-found');
            $letter = $toSeller ? $this->withdrawalSeller($w) : $this->withdrawalCustomer($w, $eshop);
            $customer = $w['email'];
        } else {
            $row = $this->orders->byId($job['orderId']);
            $o = $this->orders->document($row);
            $letter = match ($job['kind']) {
                'mail-confirmation' => $this->confirmation($o, $row, $eshop),
                'mail-seller' => $this->sellerOrder($o, $row),
                'mail-ready' => $this->ready($o, $row, $eshop),
                'mail-sent' => $this->sent($o, $row, $eshop),
            };
            $customer = $o['email'];
        }
        $seller = $eshop['contactInformation']['email'];
        $to = $toSeller ? ($config['to'] ?? $seller) : $customer;
        (new Smtp($config))->send($to, $letter->build($config['from'], $eshop['contactInformation']['eshopName'], $to,
            $toSeller ? $customer : $seller));
        if ($job['orderId'] > 0 && !$toSeller) {
            $this->orders->event($job['orderId'], self::NAMES[$job['kind']] . " odešlo na $to.");
        }
    }

    /** Potvrzení smlouvy v textové podobě: co, za kolik, od koho, kam, a obchodní podmínky v příloze. */
    private function confirmation(array $o, array $row, array $eshop): Letter
    {
        $m = (new Letter("Potvrzení objednávky {$o['code']}"))
            ->p('Dobrý den,')
            ->p('děkujeme za objednávku, platba v pořádku dorazila. Tímto e-mailem ji potvrzujeme.')
            ->h("Objednávka {$o['code']} z " . Shop::date($row['creationTime'], false))
            ->rows($this->sums($o, 'Zaplaceno celkem'), true);
        $m->h('Doručení');
        $where = self::place($o);
        $m->p(match (true) {
            $row['delivery'] === 'personal' => 'Připravíme ji k vyzvednutí na adrese ' . self::shopAddress($eshop)
                . '. Až bude připravená, napíšeme vám.',
            $row['delivery'] === 'branch' => "Pošleme ji na výdejní místo $where. Až balík předáme dopravci, napíšeme vám "
                . 'a přidáme odkaz na sledování.',
            $row['carrier'] === null => "Přivezeme ji na adresu $where. Den a hodinu si s vámi domluvíme na telefonu "
                . self::phone($o['phone']) . '.',
            default => "Pošleme ji na adresu $where. Až balík předáme dopravci, napíšeme vám a přidáme odkaz na sledování.",
        });
        $note = self::item($o, 'shipping')['remark'];
        if ((string) $note !== '') {
            $m->p($note);
        }
        $m->h('Vaše údaje')->p(self::customer($o));
        $m->h('Když si to rozmyslíte')
            ->p('Jako spotřebitel můžete od smlouvy odstoupit bez udání důvodu do 14 dnů od převzetí. Stačí vyplnit krátký formulář na webu.')
            ->link('Odstoupit od smlouvy', $this->shop->url($this->shop->web['withdrawal'] . '?contract=' . $o['code']))
            ->p('Obchodní podmínky, se kterými jste souhlasili, najdete v příloze.')
            ->h('Prodávající')->p(self::seller($eshop))
            ->p('Kdybyste cokoli potřebovali, stačí odpovědět na tento e-mail.');
        $terms = $this->db->value('SELECT text FROM terms WHERE hash = ?', [$row['terms']]);
        return $this->test($m->attach('obchodni-podminky.txt', (string) $terms), $row);
    }

    private function sellerOrder(array $o, array $row): Letter
    {
        $name = self::item($o)['name'];
        $test = (bool) $this->orders->payment($row['id'])['test'];
        $parcel = $this->orders->shipment($row['id']);
        $m = new Letter(($test ? 'Zkušební objednávka ' : 'Nová objednávka ') . "{$o['code']}: $name, "
            . Money::show($o['price']['toPay'], $o['price']['currencyCode']));
        if ($row['problem'] !== null) {
            $m->h('Pozor')->p($row['problem']);
        }
        $m->p("Zákazník zaplatil objednávku {$o['code']}.")->rows($this->sums($o, 'Celkem'), true);
        $m->h('Co teď')->p(match (true) {
            $row['problem'] !== null => 'Zásilka se kvůli tomu nezaložila. Otevřete objednávku v přehledu.',
            $row['delivery'] === 'personal' => 'Připravte kus k vyzvednutí a v přehledu ho označte jako připravený. '
                . 'Zákazníkovi tím odejde e-mail.',
            $row['carrier'] === null => 'Domluvte se zákazníkem dovoz na adresu ' . self::place($o) . ', telefon '
                . self::phone($o['phone']) . '.',
            $test => 'Ve zkušebním režimu se zásilka u dopravce nezakládá.',
            $parcel === null => 'Založte zásilku v přehledu objednávek.',
            $parcel['status'] === 'created' => "Zásilka {$parcel['trackingNumber']} je založená. Vytiskněte štítek z přehledu, "
                . 'nalepte ho na balík a podejte.',
            $parcel['error'] === null => 'Zásilka se zakládá, štítek bude za chvíli v přehledu.',
            default => 'Zásilku se nepodařilo založit: ' . $parcel['error'],
        });
        $m->h('Zákazník')->p(self::customer($o));
        return $this->overview($m, $o['code']);
    }

    private function ready(array $o, array $row, array $eshop): Letter
    {
        return $this->test((new Letter("Objednávka {$o['code']} je připravená k vyzvednutí"))
            ->p('Dobrý den,')
            ->p(self::item($o)['name'] . ' na vás čeká na adrese ' . self::shopAddress($eshop) . '.')
            ->p("Kdy se vám to hodí, si prosím domluvte na telefonu {$eshop['contactInformation']['phone']}, nebo odpovězte "
                . "na tento e-mail. Při převzetí stačí říct číslo objednávky {$o['code']}."), $row);
    }

    private function sent(array $o, array $row, array $eshop): Letter
    {
        $m = (new Letter("Objednávka {$o['code']} je na cestě"))
            ->p('Dobrý den,')
            ->p(self::item($o)['name'] . ' už je u dopravce, míří na ' . ($row['delivery'] === 'branch' ? 'výdejní místo ' : 'adresu ')
                . self::place($o) . '. Jakmile balík dorazí, dopravce vám dá vědět.');
        if ($o['notes']['trackingUrl'] !== null) {
            $m->link("Sledovat zásilku {$o['notes']['trackingNumber']}", $o['notes']['trackingUrl']);
        }
        return $this->test($m->p('Kdyby se cokoli zadrhlo, odpovězte na tento e-mail nebo zavolejte na '
            . "{$eshop['contactInformation']['phone']}."), $row);
    }

    /** Potvrzení podle § 1830a občanského zákoníku: obsah prohlášení a den a čas, kdy ho zákazník odeslal. */
    private function withdrawalCustomer(array $w, array $eshop): Letter
    {
        return (new Letter('Potvrzení o odstoupení od smlouvy'))
            ->p('Dobrý den,')
            ->p('potvrzujeme, že jsme ' . Shop::date($w['creationTime']) . ' přijali vaše odstoupení od smlouvy v tomto znění:')
            ->rows([['Oznamuji, že odstupuji od smlouvy', $w['contract']], ['Jméno a příjmení', $w['fullName']],
                ['E-mail', $w['email']], ['Odesláno', Shop::date($w['creationTime'])]])
            ->h('Jak to bude dál')
            ->p('Zboží nám prosím pošlete nebo přivezte do 14 dnů na adresu ' . self::shopAddress($eshop) . '. Peníze vrátíme '
                . 'stejnou cestou, jakou jste platili, a to do 14 dnů od odstoupení. Můžeme s tím ale počkat, dokud zboží '
                . 'nedostaneme nebo nám nedoložíte, že jste ho odeslali.')
            ->h('Prodávající')->p(self::seller($eshop));
    }

    private function withdrawalSeller(array $w): Letter
    {
        $o = $w['orderId'] === null ? null : $this->orders->document($this->orders->byId($w['orderId']));
        $lost = $this->db->value("SELECT error FROM jobs WHERE withdrawalId = ? AND kind = 'mail-withdrawal' AND status = 'failed'",
            [$w['id']]);
        $m = (new Letter('Odstoupení od smlouvy: ' . ($o === null ? $w['fullName'] : $o['code'])))
            ->p('Zákazník ' . Shop::date($w['creationTime']) . ' odstoupil od smlouvy přes formulář na webu. ' . ($lost === null
                ? 'Potvrzení mu odchází automaticky.' : "Potvrzení mu ale nedošlo, předejte mu ho prosím jinak. $lost"))
            ->rows([['Smlouva', $w['contract']], ['Jméno a příjmení', $w['fullName']], ['E-mail', $w['email']]]);
        $m->p($o === null ? 'Formulář nesedí s žádnou zaplacenou objednávkou, spojte se se zákazníkem.'
            : "Patří k objednávce {$o['code']}: " . self::item($o)['name'] . ', zaplaceno '
                . Money::show($o['price']['toPay'], $o['price']['currencyCode']) . '.');
        $m->p('Peníze vraťte nejpozději ' . Shop::date($w['creationTime'] + 14 * 86400, false)
            . '. Počkat můžete, dokud zboží nemáte zpátky nebo zákazník nedoloží, že ho odeslal.');
        return $this->overview($m, $o['code'] ?? null);
    }

    private function overview(Letter $m, ?string $code): Letter
    {
        $url = (string) ($this->shop->config['overviewUrl'] ?? '');
        return $url === '' ? $m : $m->link('Otevřít v přehledu objednávek', $url . ($code === null ? '' : "?code=$code"));
    }

    private function test(Letter $m, array $row): Letter
    {
        return $this->orders->payment($row['id'])['test']
            ? $m->p('Tato objednávka vznikla ve zkušebním režimu, žádné peníze se nestrhly a nic se neposílá.') : $m;
    }

    // ── kousky dopisů ──
    /** Zboží, doprava a součet; u plátce DPH i rozpis daně. */
    private function sums(array $o, string $total): array
    {
        $currency = $o['price']['currencyCode'];
        $rows = [];
        foreach ($o['items'] as $i) {
            if ($i['itemType'] !== 'billing') {
                $price = $i['itemPrice']['withVat'];
                $rows[] = [$i['name'], $price === '0.00' ? 'zdarma' : Money::show($price, $currency)];
            }
        }
        if ($o['vatPayer']) {
            $rows[] = ['Základ daně', Money::show($o['price']['withoutVat'], $currency)];
            $rows[] = ['DPH ' . (float) $o['items'][0]['itemPrice']['vatRate'] . "\u{a0}%", Money::show($o['price']['vat'], $currency)];
        }
        $rows[] = [$total, Money::show($o['price']['toPay'], $currency)];
        return $rows;
    }

    private static function item(array $o, string $type = 'product'): array
    {
        return array_values(array_filter($o['items'], static fn (array $i): bool => $i['itemType'] === $type))[0];
    }

    /** Kam zboží jde: výdejní místo, nebo doručovací adresa. */
    public static function place(array $o): string
    {
        $b = $o['shippingDetails'];
        if ($b !== null) {
            // název místa už někdy nese jméno obchodu nebo ulici
            $new = static fn (?string $x): bool => $x !== null && $x !== '' && !str_contains($b['name'], str_replace("\u{a0}", ' ', $x));
            return implode(', ', [...array_filter([$b['place']], $new), $b['name'],
                ...array_filter([$b['street'], trim(self::zip((string) $b['zipCode']) . ' ' . $b['city'])], $new)]);
        }
        return self::address($o['deliveryAddress'] ?? $o['billingAddress']);
    }

    private static function address(array $a): string
    {
        return "{$a['street']} {$a['houseNumber']}, " . self::zip($a['zip']) . " {$a['city']}";
    }

    private static function customer(array $o): string
    {
        $b = $o['billingAddress'];
        $rows = [$b['fullName'], $o['email'], self::phone($o['phone']), self::address($b)];
        if ($b['company'] !== null) {
            array_push($rows, $b['company'], "IČO {$b['companyId']}" . ($b['vatId'] === null ? '' : ", DIČ {$b['vatId']}"));
        }
        if ($o['deliveryAddress'] !== null) {
            $rows[] = "Doručit na: {$o['deliveryAddress']['fullName']}, " . self::address($o['deliveryAddress']);
        }
        if ($o['notes']['customerRemark'] !== null) {
            $rows[] = "Poznámka: {$o['notes']['customerRemark']}";
        }
        return implode("\n", $rows);
    }

    private static function seller(array $eshop): string
    {
        $b = $eshop['billingInformation'];
        $c = $eshop['contactInformation'];
        return implode("\n", array_filter([
            $b['billingName'] === $c['eshopName'] ? $c['eshopName'] : "{$b['billingName']}, {$c['eshopName']}",
            self::shopAddress($eshop),
            "IČO {$b['company']['companyId']}" . (empty($b['company']['vatId']) ? '' : ", DIČ {$b['company']['vatId']}"),
            (string) ($b['registration'] ?? ''), "{$c['email']}, {$c['phone']}"]));
    }

    private static function shopAddress(array $eshop): string
    {
        $a = $eshop['billingInformation']['address'];
        return "{$a['streetAddress']}, " . self::zip($a['zip']) . " {$a['city']}";
    }

    private static function zip(string $zip): string
    {
        $x = str_replace(' ', '', $zip);
        return strlen($x) === 5 ? substr($x, 0, 3) . "\u{a0}" . substr($x, 3) : $zip;
    }

    private static function phone(string $phone): string
    {
        return (string) preg_replace('~^(\+\d{3})(\d{3})(\d{3})(\d{3})$~', "\$1\u{a0}\$2\u{a0}\$3\u{a0}\$4", $phone);
    }
}
