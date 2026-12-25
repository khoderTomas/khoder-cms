<?php
declare(strict_types=1);

namespace Cms\Measurement;

use Cms\Http;
use Cms\Refused;

/**
 * Souhlasy návštěvníků: doklad o nich a cookies, které k nim patří.
 *
 * Doklad = náhodné číslo, čas, povolené účely a celé znění lišty. Kdo odmítl, o tom se neukládá nic, jen počet za den.
 * Cookies potvrzuje server, protože Safari maže za sedm dní všechno, co uložil skript stránky.
 */
final class Consents
{
    private const DAY = 86400;
    /** Nejvýš tolik nových dokladů za hodinu. Víc jich pošle jen robot, návštěvníkovi platí cookie z prohlížeče dál. */
    private const LIMIT = 3000;
    /** Doklad se drží po dobu souhlasu (nejvýš rok) a tři roky potom. */
    private const KEEP = 4 * 365 * self::DAY;
    /** _ga nejdéle 13 měsíců od první návštěvy, prodloužení ze serveru její stáří nezmění. */
    private const CLIENT = 395 * self::DAY;
    /** Číslo prohlížeče čeká na výmaz nejdéle 14 měsíců, déle o něm údaje nemá ani GA4. */
    private const FORGET = 425 * self::DAY;
    /** Cookies značek podle účelu, kterému slouží. Na ty od FP skript stránky nevidí, protože jsou HttpOnly. */
    private const TAGS = [
        'analytics' => '~^(_ga$|_ga_|_gid$|_gat|FPID$|FPLC$|FPGSID$)~',
        'marketing' => '~^(_gcl_|_gac_|_fbp$|_fbc$|_uet|_ttp$|_tt_|FPAU$|FPGCL)~',
    ];

    public function __construct(private readonly Site $site)
    {
    }

    /**
     * Rozhodnutí z lišty: zapíše doklad, potvrdí volbu cookie ze serveru a uklidí cookies, které k nepovolenému účelu
     * patří. Co platilo předtím, říká tělo požadavku, cookie už stránka mohla přepsat.
     *
     * Odvolání platí vždy, i ze stránky, která je v prohlížeči otevřená od doby před změnou znění. Povolit jde jen dnešní znění.
     *
     * @param array<string, mixed> $in how, purposes, before (dosud povolené účely), revision, time, id (číslo souhlasu),
     *     client (číslo prohlížeče, na které má po odvolání zapomenout GA4) a automated (prohlížeč řídí program)
     */
    public function decide(array $in): void
    {
        $consent = $this->site->consent();
        $known = static fn (string $k, array $of): array => is_array($in[$k] ?? null) ? array_values(array_intersect($of, $in[$k])) : [];
        $match = static fn (string $k, string $pattern): ?string => is_string($in[$k] ?? null) && preg_match($pattern, $in[$k]) ? $in[$k] : null;
        $purposes = $known('purposes', $consent['purposes']);
        $revoked = array_diff($known('before', array_keys(self::TAGS)), $purposes);
        $id = $match('id', '~^[a-z0-9]{12}$~D');
        $outdated = ($in['revision'] ?? null) !== $consent['revision'];
        if ($id === null ? $purposes || $revoked : $outdated && !$revoked) {
            throw new Refused('outdated-consent');              // stránka se podle nového znění zeptá znovu
        }
        $told = is_int($in['time'] ?? null) ? $in['time'] : 0;
        $time = abs($told - time()) < 300 ? $told : time();
        if (!$this->site->stored()) {
            if ($id !== null) {
                error_log(Site::LOG . ' ' . Http::id() . ': souhlas návštěvníka se nemá kam zapsat, na serveru chybí nastavení měření (install/mereni.php).');
            }
        } else {
            $last = $id === null ? null : $this->last($id);
            $left = $outdated ? array_values(array_intersect($last['purposes'] ?? [], $purposes)) : $purposes;
            $renewed = $last !== null && !$outdated && $last['revision'] !== $consent['revision'];
            // totéž rozhodnutí podruhé: stránka ho opakuje, když odpověď nedorazila
            $same = $last !== null && $last['purposes'] === $left && (!$left || (!$renewed && $last['time'] === $time));
            // odpověď na otázku lišty. Změna volby v nastavení další odpovědí není, odvolání se počítá zvlášť
            $asked = $last === null ? !$revoked : $renewed;
            $analytics = in_array('analytics', $revoked, true);
            if ($revoked) {
                (new Conversions($this->site))->forget($id, $analytics);       // pokaždé, minulé mohlo skončit uprostřed
            }
            // přehled říká, jak se rozhodují návštěvníci. Lidé z webu a automatické zkoušky mají jen doklad
            $ours = (new Visitor($this->site))->internal() || ($in['automated'] ?? null) === true;
            if (!$ours && ($asked || (!$left && !$same))) {
                $this->count($left ? implode(' ', $left) : ($asked ? 'denied' : 'revoked'));
            }
            if ($id !== null && !$same) {
                $this->record(['visitor' => $id, 'time' => $time, 'purposes' => implode(' ', $left),
                    'how' => in_array($in['how'] ?? '', ['all', 'selected', 'none'], true) ? $in['how'] : 'selected',
                    'client' => $analytics ? $match('client', '~^\d{1,12}\.\d{10}$~D') : null]
                    + ($outdated && $last !== null ? ['revision' => $last['revision'], 'text' => $last['text']] : []),
                    $left || $last === null);
            }
        }
        // opožděné odvolání nesmí přepsat volbu, kterou návštěvník udělal po něm
        if ((int) (explode('.', Visitor::cookie(Visitor::CONSENT))[2] ?? 0) > $told) {
            return;
        }
        if (!$outdated) {
            $value = ['1', $consent['revision'], $time, $purposes ? implode('-', $purposes) : '0', $purposes ? $id : ''];
            $this->cookie(Visitor::CONSENT, implode('.', $value), $time + $this->months($consent[$purposes ? 'months' : 'remind']));
        }
        $this->wipe(array_diff(array_keys(self::TAGS), $purposes));
    }

    /**
     * Prodlouží cookies toho, kdo měření povolil. Když server jeho rozhodnutí nezastihl (vypadlé spojení), doplní doklad
     * podle cookie.
     *
     * @param bool $leaving návštěvník ze stránky odchází. Cookie relace přepisuje značka GA4 po celou dobu, co stránka
     *     běží, dřív by jí odpověď serveru vrátila starší hodnotu
     */
    public function keep(bool $leaving): void
    {
        $visitor = new Visitor($this->site);
        if ($visitor->id === '') {
            return;
        }
        $months = $this->months($this->site->consent()['months']);
        if ($this->site->ready() && $this->last($visitor->id) === null) {
            $this->record(['visitor' => $visitor->id, 'time' => min(time(), max(time() - $months, $visitor->time)),
                'purposes' => implode(' ', $visitor->purposes), 'how' => 'kept']);
        }
        // souhlas se návštěvou neprodlužuje: platí měsíce od rozhodnutí
        $this->cookie(Visitor::CONSENT, Visitor::cookie(Visitor::CONSENT), $visitor->time + $months);
        if (!$visitor->allows('analytics')) {
            return;
        }
        $source = Visitor::cookie(Visitor::SOURCE);
        if ($source !== '') {
            $this->cookie(Visitor::SOURCE, $source, time() + Visitor::TOUCH_LIFE);
        }
        // cookies GA4 patří celé doméně. U domény se složenou koncovkou (co.uk) by server nepoznal, která to je
        $domain = (string) preg_replace('~^www\.~', '', $this->site->host());
        if (substr_count($domain, '.') !== 1) {
            return;
        }
        if (preg_match('~^GA\d\.[\d-]+\.\d{1,12}\.(\d{10})$~D', Visitor::cookie('_ga'), $m)) {
            $this->cookie('_ga', $m[0], (int) $m[1] + self::CLIENT, $domain);
        }
        if ($leaving && $visitor->sitting() !== '') {
            $this->cookie($visitor->sessionCookie(), $visitor->sitting(), time() + self::CLIENT, $domain);
        }
    }

    /** Provoz lidí z webu, v GA4 ho oddělí filtr interního provozu. */
    public function internal(bool $on): void
    {
        $this->cookie(Visitor::INTERNAL, $on ? '1' : '', $on ? time() + 365 * self::DAY : 0);
    }

    /** @return ?list<string> co má návštěvník povolené podle posledního dokladu, null = žádný není. Prošlý souhlas neplatí. */
    public function current(string $visitor): ?array
    {
        $c = $this->last($visitor);
        return $c === null ? null : ($c['time'] + $this->months($this->site->consent()['months']) < time() ? [] : $c['purposes']);
    }

    /**
     * Rozhodnutí návštěvníků za posledních $days dní, bez interního provozu a automatických prohlížečů.
     *
     * @return array{granted: int, both: int, denied: int, revoked: int, forget: list<string>}
     */
    public function overview(int $days): array
    {
        $db = $this->site->store();
        $n = array_column($db->all('SELECT what, SUM(count) AS n FROM days WHERE day > ? GROUP BY what',
            [date('Y-m-d', time() - $days * self::DAY)]), 'n', 'what');
        $denied = (int) ($n['denied'] ?? 0);
        $revoked = (int) ($n['revoked'] ?? 0);
        return ['granted' => array_sum($n) - $denied - $revoked, 'both' => (int) ($n[implode(' ', array_keys(self::TAGS))] ?? 0),
            'denied' => $denied, 'revoked' => $revoked,
            'forget' => array_column($db->all('SELECT client FROM consents WHERE client IS NOT NULL GROUP BY client ORDER BY MIN(id)'), 'client')];
    }

    /** @param list<string> $clients odvolaní návštěvníci, které správce v GA4 smazal: jen ti, které v panelu viděl */
    public function forgotten(array $clients): void
    {
        foreach ($clients as $client) {
            $this->site->store()->run('UPDATE consents SET client = NULL WHERE client = ?', [$client]);
        }
    }

    public function sweep(): void
    {
        $db = $this->site->store();
        if ($db->due('consents', self::DAY)) {
            $db->run('UPDATE consents SET client = NULL WHERE client IS NOT NULL AND saved < ?', [time() - self::FORGET]);
            $db->run('DELETE FROM consents WHERE time < ?', [time() - self::KEEP]);
            $db->run('DELETE FROM texts WHERE time < ? AND hash NOT IN (SELECT text FROM consents)', [time() - self::KEEP]);
        }
    }

    // ── zápis ──
    /** @return ?array{time: int, revision: int, purposes: list<string>, text: string} poslední doklad návštěvníka */
    private function last(string $visitor): ?array
    {
        $c = $this->site->store()->one('SELECT time, revision, purposes, text FROM consents WHERE visitor = ? ORDER BY id DESC LIMIT 1', [$visitor]);
        return $c === null ? null : ['purposes' => array_values(array_filter(explode(' ', $c['purposes'])))] + $c;
    }

    /**
     * @param array<string, mixed> $row doklad. Bez textu patří k znění, které má web teď
     * @param bool $new jen nové doklady mají strop, odvolání k dokladu, který už tu je, se zapíše vždy
     */
    private function record(array $row, bool $new = true): void
    {
        $db = $this->site->store();
        // čas dokladu říká prohlížeč, robot by si ho vymyslel, proto rozhoduje, kdy ho zapsal server
        if ($new && (int) $db->value('SELECT COUNT(*) FROM consents WHERE saved > ?', [time() - 3600]) >= self::LIMIT) {
            if ($db->due('limit', 3600)) {
                error_log(Site::LOG . ' ' . Http::id() . ': za hodinu přišlo přes ' . self::LIMIT . ' souhlasů, další se teď nezapisují.');
            }
            throw new Refused('too-many-requests', [], 429);
        }
        if (!isset($row['text'])) {
            $text = $this->site->box();
            $row += ['revision' => $this->site->consent()['revision'], 'text' => substr(hash('sha256', $text), 0, 16)];
            $db->insert('texts', ['hash' => $row['text'], 'time' => time(), 'text' => $text], 'OR IGNORE');
        }
        $db->insert('consents', $row + ['saved' => time()]);
    }

    private function count(string $what): void
    {
        $this->site->store()->run('INSERT INTO days (day, what, count) VALUES (?, ?, 1)
            ON CONFLICT (day, what) DO UPDATE SET count = count + 1', [date('Y-m-d'), $what]);
    }

    // ── cookies ──
    /**
     * Smaže cookies značek, které s požadavkem přišly, na hostiteli i na všech nadřazených doménách.
     *
     * @param array<string> $purposes účely, které návštěvník nepovolil
     */
    private function wipe(array $purposes): void
    {
        $here = array_map('strval', array_keys($_COOKIE));
        $names = array_merge([], ...array_map(static fn (string $p): array => preg_grep(self::TAGS[$p], $here), array_values($purposes)));
        $host = $this->site->host();
        $domains = [''];
        for ($d = $host; substr_count($d, '.') >= 1 && !filter_var($host, FILTER_VALIDATE_IP); $d = substr($d, strpos($d, '.') + 1)) {
            $domains[] = $d;
        }
        foreach ($names as $name) {
            foreach ($domains as $domain) {
                $this->cookie($name, '', 0, $domain);
            }
        }
        if (in_array('analytics', $purposes, true) && isset($_COOKIE[Visitor::SOURCE])) {
            $this->cookie(Visitor::SOURCE, '', 0);
        }
    }

    private function cookie(string $name, string $value, int $until, string $domain = ''): void
    {
        $https = ($_SERVER['HTTPS'] ?? 'off') !== 'off' || ($_SERVER['HTTP_X_FORWARDED_PROTO'] ?? '') === 'https';
        // znak $ v cookie být smí a GA4 svoji cookie čte bez dekódování
        setrawcookie($name, str_replace('%24', '$', rawurlencode($value)), ['expires' => $value === '' ? 1 : $until, 'path' => '/',
            'secure' => $https, 'samesite' => 'Lax'] + ($domain === '' ? [] : ['domain' => $domain]));
    }

    private function months(int $n): int
    {
        return (int) round($n * 30.4 * self::DAY);
    }
}
