<?php
declare(strict_types=1);

namespace Cms\Measurement;

/**
 * Návštěvník podle cookies z požadavku: co povolil, pod jakým číslem ho zná GA4 a odkud přišel. Číslo prohlížeče,
 * relace a zdroj návštěvy se čtou jen s povoleným měřením. Když číslo v cookie není, žádné se nevymýšlí: smyšlené by
 * v GA4 založilo dalšího návštěvníka bez zdroje.
 */
final class Visitor
{
    public const CONSENT = 'mereni_souhlas';
    public const SOURCE = 'mereni_zdroj';
    public const INTERNAL = 'mereni_interni';
    /** Čísla prokliků z reklam, jen se souhlasem s reklamou. */
    public const CLICKS = ['gclid', 'gbraid', 'wbraid', 'msclkid', 'fbclid', 'ttclid', 'sznclid', 'sznaiid'];
    /** Klíče doteku: zdroj, médium, kampaň, obsah reklamy, stránka vstupu a čas. */
    private const TOUCH = ['s', 'm', 'c', 'n', 'p', 't'];
    /** Jak dlouho si web zdroj návštěvy pamatuje, stejně dlouho jako mereni.js. */
    public const TOUCH_LIFE = 90 * 86400;

    /** @var list<string> povolené účely, prázdné = odmítl, nerozhodl se, nebo se rozhodl na starší znění */
    public readonly array $purposes;
    /** Náhodné číslo souhlasu, prázdné = žádný nedal. */
    public readonly string $id;
    /** Kdy se rozhodl. */
    public readonly int $time;

    public function __construct(private readonly Site $site)
    {
        $consent = $site->consent();
        $ok = preg_match('~^1\.(\d{1,3})\.(\d{10})\.([a-z]+(?:-[a-z]+)*|0)\.([a-z0-9]{12})$~', self::cookie(self::CONSENT), $m)
            && (int) $m[1] === $consent['revision'];
        $this->purposes = $ok ? array_values(array_intersect($consent['purposes'], explode('-', $m[3]))) : [];
        $this->id = $this->purposes ? $m[4] : '';
        $this->time = $ok ? (int) $m[2] : 0;
    }

    public static function cookie(string $name): string
    {
        $v = $_COOKIE[$name] ?? '';
        return is_string($v) && strlen($v) <= 2048 && mb_check_encoding($v, 'UTF-8') ? $v : '';
    }

    public function allows(string $purpose): bool
    {
        return in_array($purpose, $this->purposes, true);
    }

    /** client_id z cookie _ga: GA1.1.1184620377.1765993920 → 1184620377.1765993920 */
    public function client(): ?string
    {
        return $this->allows('analytics') && preg_match('~^GA\d\.[\d-]+\.(\d{1,12}\.\d{10})$~', self::cookie('_ga'), $m) ? $m[1] : null;
    }

    public function sessionCookie(): string
    {
        return '_ga_' . substr($this->site->ga4(), 2);
    }

    /** session_id z cookie _ga_<ID>: starší tvar GS1.1.1766496805.3.…, novější GS2.1.s1766496805$o3$… */
    public function session(): ?string
    {
        $v = self::cookie($this->sessionCookie());
        return $this->allows('analytics') && preg_match('~^GS(?:1\.\d+\.|2\.\d+\.s)(\d{10})\b~', $v, $m) ? $m[1] : null;
    }

    /** Celá cookie relace, dokud návštěva běží (GA4 ji po 30 minutách bez události uzavře). Jinak prázdné. */
    public function sitting(): string
    {
        $v = self::cookie($this->sessionCookie());
        return preg_match('~^GS(?:1\.\d+\.\d{10}\.\d+\.\d\.|2\.\d+\.s\d{10}[\w.$-]*\$t)(\d{10})[\w.$-]*$~D', $v, $m)
            && time() - (int) $m[1] < 1800 ? $v : '';
    }

    /** @return array{first: ?array<string, mixed>, last: ?array<string, mixed>} první a poslední zdroj návštěvy */
    public function touches(): array
    {
        $v = $this->allows('analytics') ? Store::unpack(self::cookie(self::SOURCE)) : null;
        $keys = array_flip([...self::TOUCH, ...($this->allows('marketing') ? self::CLICKS : [])]);
        $clean = static function (mixed $t) use ($keys): ?array {
            $t = array_intersect_key(is_array($t) ? $t : [], $keys);
            foreach ($t as $k => $x) {
                $t[$k] = $k === 't' ? (int) $x : mb_substr((string) preg_replace('~[\p{C}\s]+~u', ' ', is_scalar($x) ? (string) $x : ''), 0, 200, 'UTF-8');
            }
            return ($t['s'] ?? '') === '' || ($t['t'] ?? 0) < time() - self::TOUCH_LIFE ? null : $t;
        };
        return ['first' => $clean($v['f'] ?? null), 'last' => $clean($v['l'] ?? null)];
    }

    /** Práce lidí z webu, kteří si interní provoz zapnuli adresou ?mereni=interni. */
    public function internal(): bool
    {
        return self::cookie(self::INTERNAL) === '1';
    }

    /** Zdroj návštěvy pro lidi: „google / cpc, kampaň Nábytek na míru“. */
    public static function describe(?array $touch): string
    {
        if ($touch === null) {
            return '';
        }
        $out = $touch['s'] === 'direct' ? 'přímá návštěva' : $touch['s'] . (($touch['m'] ?? '') !== '' ? " / {$touch['m']}" : '');
        return $out . (($touch['c'] ?? '') !== '' ? ", kampaň {$touch['c']}" : '');
    }
}
