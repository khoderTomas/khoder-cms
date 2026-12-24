<?php
declare(strict_types=1);

namespace Cms\Measurement;

/**
 * Objednávky a poptávky webu: odkud zákazník přišel a jestli o nich ví GA4.
 *
 * Poptávku hlásí do GA4 prohlížeč hned po jejím přijetí. Nákup hlásí server ve chvíli, kdy brána potvrdí platbu, protože
 * zákazník se z ní na web vrátit nemusí. Bez klíče Measurement Protocolu ho hlásí prohlížeč na stránce po platbě. Vždy
 * jen jeden z nich: co hlásí server, tomu prohlížeč podle server_side.ga4 vynechá značku GA4.
 */
final class Conversions
{
    private const DAY = 86400;
    private const KEEP = 425 * self::DAY;        // 14 měsíců, stejně dlouho drží data GA4
    /** Číslo relace potřebuje jen nákup, číslo prohlížeče i vratka: dodání, odstoupení a vrácení peněz se vejdou do 90 dní. */
    private const SESSION = 3 * self::DAY;
    private const PERSON = 90 * self::DAY;
    private const SHOWN = 300;
    private const LETTERS = '23456789ABCDEFGHJKLMNPQRSTUVWXYZ';
    private const WITHDRAWN = 'Zákazník souhlas mezitím odvolal.';

    private readonly Store $db;

    public function __construct(private readonly Site $site)
    {
        $this->db = $site->store();
    }

    // ── zápis ──
    /**
     * Přijatá poptávka.
     *
     * @param ?float $value hodnota bez DPH, null = průměrná hodnota z nastavení
     * @param ?string $id vlastní číslo webu. Musí začínat písmenem, číslo by GA4 zaokrouhlila
     * @param ?string $record poptávka v evidenci modulu. Ta, která už tu je, má číslo z poprvé
     * @return array{id: string, source: string}
     */
    public function lead(string $title, ?float $value = null, ?string $id = null, ?string $record = null): array
    {
        if ($id !== null && !preg_match('~^[A-Za-z][\w-]{3,39}$~D', $id)) {
            throw new \InvalidArgumentException("Číslo poptávky „{$id}“ měření nevezme: začíná písmenem a má 4 až 40 znaků bez mezer a diakritiky.");
        }
        $page = $this->site->page();
        $value ??= $page['lead_value'] ?? null;
        $row = ['title' => mb_substr($title, 0, 120, 'UTF-8'), 'value' => $value === null ? null : (int) round($value * 100),
            'currency' => $page['currency'], 'test' => !$this->site->live()] + $this->visitor();
        $code = $this->db->tx(function () use ($id, $record, $row): string {
            $known = $this->code((string) $record);
            if ($known !== '') {
                return $known;
            }
            $row += ['kind' => 'lead', 'code' => $id ?? $this->number(), 'record' => $record, 'time' => time(), 'counted' => time()];
            $this->db->insert('conversions', $row, 'OR IGNORE');
            return $row['code'];
        });
        return ['id' => $code, 'source' => $this->source('lead', $code)];
    }

    /** Datum a náhodná písmena. Pořadí by každému, kdo poptávku pošle, prozradilo, kolik jich web má. */
    private function number(): string
    {
        do {
            $code = 'P-' . date('ymd') . '-';
            for ($i = 0; $i < 4; $i++) {
                $code .= self::LETTERS[random_int(0, strlen(self::LETTERS) - 1)];
            }
        } while ($this->find('lead', $code) !== null);
        return $code;
    }

    /** Číslo poptávky podle záznamu v evidenci modulu, prázdné = měření ji nezná. */
    public function code(string $record): string
    {
        return $record === '' ? '' : (string) $this->db->value("SELECT code FROM conversions WHERE kind = 'lead' AND record = ?", [$record]);
    }

    /** Poptávky, které evidence modulu smazala, protože jsou staré. Předmět psal zákazník, nemá je přežít. */
    public function untitle(int $before): void
    {
        $this->db->run("UPDATE conversions SET title = 'Poptávka', record = NULL WHERE record IS NOT NULL AND time < ?", [$before]);
    }

    /** Poptávka, která se nepředala, nebo ji majitel webu smazal: spam a zkoušky se počítat nemají. */
    public function drop(string $code): void
    {
        $this->db->run("DELETE FROM conversions WHERE kind = 'lead' AND code = ?", [$code]);
    }

    /**
     * Odeslaná objednávka. Kdo ji poslal, je znát jen teď, počítat se začne zaplacením.
     *
     * @param array<string, mixed> $ecommerce hotový objekt nákupu, transaction_id je číslo objednávky
     */
    public function order(array $ecommerce, string $title, bool $test): void
    {
        $this->db->insert('conversions', ['kind' => 'order', 'code' => $ecommerce['transaction_id'], 'time' => time(), 'title' => $title,
            'value' => (int) round($ecommerce['value'] * 100), 'currency' => $ecommerce['currency'], 'ecommerce' => Store::pack($ecommerce),
            'test' => $test || !$this->site->live()] + $this->visitor(), 'OR IGNORE');
    }

    /** Brána potvrdila zaplacení. */
    public function paid(string $code, int $time): void
    {
        $this->db->tx(function () use ($code, $time): void {
            $c = $this->find('order', $code);
            if ($c === null || $c['counted'] !== null) {
                return;
            }
            $this->db->run('UPDATE conversions SET counted = ? WHERE id = ?', [$time, $c['id']]);
            if ($this->server($c)) {
                $this->queue($c, 'purchase', "purchase.$code", $time, (array) Store::unpack($c['ecommerce']));
            }
        });
    }

    /**
     * Vrácené peníze. O nákupu, který GA4 nemá, se jí neříká nic.
     *
     * @param string $step rozlišuje postupné vratky téže objednávky
     * @param int $value vrácená cena zboží bez DPH v haléřích
     * @param bool $whole vrátilo se celé zboží najednou, GA4 ho odečte i z položek
     */
    public function refund(string $code, string $step, int $time, int $value, bool $whole): void
    {
        $this->db->tx(function () use ($code, $step, $time, $value, $whole): void {
            $c = $this->find('order', $code);
            if ($c === null || $c['counted'] === null || $value <= 0 || !$this->server($c)) {
                return;
            }
            $purchase = $this->job($c, 'purchase');
            if ($purchase === null ? !$c['tags'] : $purchase['status'] === 'failed' || ($purchase['status'] === 'done' && $purchase['sent'] === null)) {
                return;
            }
            $ecommerce = (array) Store::unpack($c['ecommerce']);
            $this->queue($c, 'refund', "refund.$code.$step", $time, ['transaction_id' => $code, 'currency' => $c['currency'],
                'value' => $value / 100] + ($whole ? ['items' => $ecommerce['items']] : []));
        });
    }

    /** @param array<string, mixed> $params */
    private function queue(array $c, string $event, string $id, int $time, array $params): void
    {
        $this->db->insert('jobs', ['conversion' => $c['id'], 'kind' => $event, 'eventId' => $id, 'time' => $time,
            'params' => Store::pack($params), 'next' => time()], 'OR IGNORE');
    }

    /**
     * Prohlížeč konverzi ohlásil. Potvrdit ji smí jen návštěvník, kterému patří.
     *
     * @param bool $tags načetl se v něm Google Tag Manager? Když ne, zastavil ho nejspíš blokátor reklam
     */
    public function seen(string $kind, string $code, bool $tags): void
    {
        $who = $this->visitor();
        if ($who['visitor'] !== null) {
            $this->db->run('UPDATE conversions SET seen = COALESCE(seen, ?), tags = MAX(tags, ?), client = COALESCE(client, ?),
                session = COALESCE(session, ?) WHERE kind = ? AND code = ? AND visitor = ?',
                [time(), $tags, $who['client'], $who['session'], $kind, $code, $who['visitor']]);
        }
    }

    /**
     * Návštěvník odvolal souhlas. Co ještě neodešlo, neodejde, a u jeho konverzí zmizí všechno, podle čeho ho jde poznat.
     *
     * @param bool $analytics odvolal měření; false = jen reklamu, zmizí čísla prokliků
     */
    public function forget(string $visitor, bool $analytics): void
    {
        $this->db->tx(function () use ($visitor, $analytics): void {
            if (!$analytics) {
                $this->unclick('visitor = ?', $visitor);
                return;
            }
            $this->db->run("UPDATE jobs SET status = 'done' WHERE status = 'waiting'
                AND conversion IN (SELECT id FROM conversions WHERE visitor = ?)", [$visitor]);
            $this->db->run('UPDATE conversions SET revoked = ?, visitor = NULL, client = NULL, session = NULL, first = NULL, last = NULL
                WHERE visitor = ?', [time(), $visitor]);
        });
    }

    public function sweep(): void
    {
        if (!$this->db->due('conversions', self::DAY)) {
            return;
        }
        $this->db->run('UPDATE conversions SET session = NULL WHERE session IS NOT NULL AND COALESCE(counted, time) < ?', [time() - self::SESSION]);
        $this->unclick('visitor IS NOT NULL AND time < ?', time() - self::PERSON);
        $this->db->run('UPDATE conversions SET visitor = NULL, client = NULL WHERE visitor IS NOT NULL AND time < ?', [time() - self::PERSON]);
        $this->db->run('DELETE FROM conversions WHERE time < ?', [time() - self::KEEP]);
    }

    /** Čísla prokliků pryč, zdroj a kampaň zůstanou. */
    private function unclick(string $where, int|string $value): void
    {
        $clean = static fn (?string $t): ?string => $t === null ? null
            : Store::pack(array_diff_key(Store::unpack($t) ?? [], array_flip(Visitor::CLICKS)));
        foreach ($this->db->all("SELECT id, first, last FROM conversions WHERE last IS NOT NULL AND $where", [$value]) as $c) {
            $this->db->run('UPDATE conversions SET first = ?, last = ? WHERE id = ?', [$clean($c['first']), $clean($c['last']), $c['id']]);
        }
    }

    // ── čtení ──
    /**
     * Zaplacená objednávka pro stránku po platbě.
     *
     * @return ?array{event_id: string, server_side: array{ga4: bool}, ecommerce: array<string, mixed>}
     */
    public function result(string $code): ?array
    {
        $c = $this->find('order', $code);
        if ($c === null) {
            return null;
        }
        // úloha, která nákup zařadí, může běžet až po téhle odpovědi: rozhoduje, jestli ho server odeslat umí
        $server = $c['counted'] === null ? $this->server($c)
            : $this->job($c, 'purchase') !== null;
        return ['event_id' => "purchase.$code", 'server_side' => ['ga4' => $server], 'ecommerce' => (array) Store::unpack($c['ecommerce'])];
    }

    /** Odkud zákazník přišel, větou do e-mailu. Prázdné = nevíme. */
    public function source(string $kind, string $code): string
    {
        $c = $this->find($kind, $code);
        $last = Visitor::describe(Store::unpack($c['last'] ?? null));
        $first = Visitor::describe(Store::unpack($c['first'] ?? null));
        return $last . ($first !== '' && $first !== $last ? ", poprvé $first" : '');
    }

    /**
     * Zdroj návštěvy do detailu poptávky v editoru, prázdné = o konverzi měření neví.
     *
     * @return list<array{0: string, 1: string, 2: ?string}> popisek, text a odkaz
     */
    public function visit(string $kind, string $code): array
    {
        $c = $this->find($kind, $code);
        if ($c === null) {
            return [];
        }
        [$first, $last] = [Store::unpack($c['first']), Store::unpack($c['last'])];
        if ($last === null) {
            return [['Zdroj návštěvy', 'neznámý, zákazník ' . ['revoked' => 'souhlas s měřením odvolal', 'denied' => 'měření nepovolil',
                'late' => 'měření povolil až během návštěvy'][self::unknown($c)], null]];
        }
        $page = static fn (?array $t): string => preg_match('~^/(?!/)~', $t['p'] ?? '') ? $t['p'] : '';
        $out = [['Zdroj návštěvy', Visitor::describe($last), null]];
        if ($page($last) !== '') {
            $out[] = ['Vstupní stránka', $page($last), $this->site->url($page($last))];
        }
        if ($first !== null && Visitor::describe($first) !== Visitor::describe($last)) {
            $out[] = ['První návštěva', Visitor::describe($first) . (isset($first['t']) ? ', ' . Site::date($first['t'], false) : ''), null];
        }
        return $out;
    }

    /**
     * Přehled pro panel Měření v editoru.
     *
     * @return array<string, mixed>
     */
    public function overview(int $days): array
    {
        $now = time();
        $list = [];
        for ($i = $days - 1; $i >= 0; $i--) {
            $list[date('Y-m-d', $now - $i * self::DAY)] = [];
        }
        $since = (new \DateTimeImmutable((string) array_key_first($list)))->getTimestamp();
        $jobs = [];
        foreach ($this->db->all('SELECT j.* FROM jobs j JOIN conversions c ON c.id = j.conversion WHERE c.counted >= ? ORDER BY j.id', [$since]) as $j) {
            $jobs[$j['conversion']][$j['kind']][] = $j;
        }
        [$totals, $sources, $last, $out] = [[], [], null, []];
        foreach ($this->db->all('SELECT * FROM conversions WHERE counted >= ? ORDER BY counted DESC, id DESC', [$since]) as $c) {
            $purchase = $jobs[$c['id']]['purchase'][0] ?? null;
            $ga4 = $this->ga4($c, $purchase);
            $touch = Store::unpack($c['last']);
            $trial = $c['test'] || $c['internal'];
            if (!$trial) {                      // zkušební a interní provoz do součtů nepatří
                $day = date('Y-m-d', $c['counted']);
                $totals[$ga4['state']] = ($totals[$ga4['state']] ?? 0) + 1;
                $list[$day][$ga4['state']] = ($list[$day][$ga4['state']] ?? 0) + 1;
                $key = $touch === null ? '' : "{$touch['s']}\n" . ($touch['m'] ?? '');
                $sources[$key] = ($sources[$key] ?? 0) + 1;
                $last ??= $ga4['state'] === 'sent' ? $c['counted'] : null;
            }
            if (count($out) < self::SHOWN) {
                $refund = array_sum(array_map(static fn (array $j): float => (float) Store::unpack($j['params'])['value'], $jobs[$c['id']]['refund'] ?? []));
                $out[] = ['id' => $c['code'], 'kind' => $c['kind'], 'at' => Site::time($c['counted']), 'title' => $c['title'],
                    'record' => $c['kind'] === 'order' ? $c['code'] : ($c['record'] === null ? null : explode('-', $c['record'])[1]),
                    'value' => $c['value'] === null ? null : $c['value'] / 100, 'currency' => $c['currency'],
                    'first' => self::touch($c['first']), 'source' => self::touch($c['last']), 'unknown' => $touch === null ? self::unknown($c) : null,
                    'ga4' => $ga4, 'ads' => $this->ads($c),
                    'refund' => $refund > 0 ? $refund : null, 'trial' => $c['test'] ? 'test' : ($c['internal'] ? 'internal' : null),
                    'payload' => $purchase === null || $c['client'] === null ? null
                        : (new Ga4($this->site))->message($c, $purchase, in_array('marketing', $this->purposes($c), true))];
            }
        }
        arsort($sources);
        $by = [];
        foreach ($sources as $k => $n) {
            [$s, $m] = $k === '' ? [null, null] : explode("\n", (string) $k);
            $by[] = ['s' => $s, 'm' => $m, 'count' => $n];
        }
        return ['days' => $days, 'last' => Site::time($last), 'totals' => (object) $totals, 'sources' => $by, 'conversions' => $out,
            'by_day' => array_map(static fn (string $day, array $n): array => ['day' => $day, 'n' => (object) $n], array_keys($list), $list)];
    }

    /** Proč u konverze není zdroj návštěvy: revoked, denied, nebo late (povolil měření až na dalších stránkách). */
    private static function unknown(array $c): string
    {
        return $c['revoked'] !== null ? 'revoked' : (in_array('analytics', explode(' ', (string) $c['purposes']), true) ? 'late' : 'denied');
    }

    /** Ví o konverzi GA4? @return array{state: string, via?: string, at?: ?string, note?: string} */
    private function ga4(array $c, ?array $job): array
    {
        if (!in_array('analytics', explode(' ', (string) $c['purposes']), true)) {
            return ['state' => 'consent'];
        }
        if ($job !== null) {
            return match ($job['status']) {
                'done' => $job['sent'] === null ? ['state' => 'consent', 'note' => self::WITHDRAWN]
                    : ['state' => 'sent', 'via' => 'server', 'at' => Site::time($job['sent'])],
                'failed' => ['state' => 'error', 'note' => (string) $job['error']],
                default => ['state' => 'waiting'] + ((new Ga4($this->site))->key() === null ? ['note' => 'Chybí klíč pro odeslání ze serveru.']
                    : ['at' => Site::time($job['next'])] + ($job['error'] === null ? [] : ['note' => $job['error']])),
            };
        }
        if ($c['tags']) {
            return ['state' => 'sent', 'via' => 'browser', 'at' => Site::time($c['seen'])];
        }
        if ($c['revoked'] !== null) {
            return ['state' => 'consent', 'note' => self::WITHDRAWN];
        }
        return $c['seen'] !== null ? ['state' => 'blocked'] : ['state' => 'lost'];
    }

    /** Konverzi pro Google Ads hlásí vždy prohlížeč. */
    private function ads(array $c): array
    {
        $allowed = in_array('marketing', explode(' ', (string) $c['purposes']), true);
        return ['state' => !$allowed ? 'consent' : ($c['tags'] ? 'sent' : ($c['seen'] !== null ? 'blocked' : 'lost'))];
    }

    private static function touch(?string $json): ?array
    {
        $t = Store::unpack($json);
        return $t === null ? null : ['t' => Site::time($t['t'] ?? null)] + $t;
    }

    /** Umí nákup nahlásit server? Potřebuje klíč, souhlas a číslo prohlížeče, pod kterým zákazníka zná GA4. */
    private function server(array $c): bool
    {
        return !$c['test'] && $c['client'] !== null && in_array('analytics', explode(' ', (string) $c['purposes']), true)
            && (new Ga4($this->site))->key() !== null;
    }

    private function find(string $kind, string $code): ?array
    {
        return $this->db->one('SELECT * FROM conversions WHERE kind = ? AND code = ?', [$kind, $code]);
    }

    private function job(array $c, string $kind): ?array
    {
        return $this->db->one('SELECT * FROM jobs WHERE conversion = ? AND kind = ? ORDER BY id LIMIT 1', [$c['id'], $kind]);
    }

    /** Co má zákazník povolené teď. Doklad o souhlasu se mohl změnit i po odeslání objednávky. */
    public function purposes(array $c): array
    {
        return ($c['visitor'] === null ? null : (new Consents($this->site))->current($c['visitor'])) ?? explode(' ', (string) $c['purposes']);
    }

    /** Kdo a odkud, jen v rozsahu, který návštěvník povolil. */
    private function visitor(): array
    {
        $v = new Visitor($this->site);
        $t = $v->touches();
        return ['purposes' => $v->purposes ? implode(' ', $v->purposes) : null, 'visitor' => $v->id === '' ? null : $v->id,
            'client' => $v->client(), 'session' => $v->session(), 'first' => Store::pack($t['first']), 'last' => Store::pack($t['last']),
            'internal' => $v->internal()];
    }
}
