<?php
declare(strict_types=1);

namespace Cms\Measurement;

use Cms\Module;

/**
 * Web, na kterém měření běží. Identifikátory a souhlas čte z nasazených stránek (blok data-mereni="page"), takže změna
 * v editoru platí i tady hned po publikaci. Na serveru je navíc jen to, co na web nepatří: kde leží evidence a token
 * pro editor (install/mereni.php). Bez toho web měří dál, jen z prohlížeče.
 */
final class Site extends Module
{
    public const LOG = 'Mereni';                     // jméno modulu v logu PHP

    protected const FILE = 'mereni';
    protected const ENV = 'CMS_MEASUREMENT_CONFIG';
    protected const OF = 'měření';

    /** @var ?array<string, mixed> */
    private ?array $page = null;
    private ?Store $store = null;

    /** Jeden požadavek pracuje s jednou evidencí, i když se o měření hlásí prodej z víc míst. */
    public static function open(): static
    {
        static $site = null;
        return $site ??= parent::open();
    }

    protected static function missing(string $file): array
    {
        return [];
    }

    /** Má web na serveru evidenci? Po vypnutí měření zůstane a dobíhají v ní lhůty pro mazání. */
    public function stored(): bool
    {
        return (string) ($this->config['database'] ?? '') !== '';
    }

    /** Měří web a zapisuje do evidence? */
    public function ready(): bool
    {
        return $this->stored() && $this->page() !== [];
    }

    public function store(): Store
    {
        return $this->store ??= new Store($this->database());
    }

    // ── stránky webu ──
    /** @return array<string, mixed> nastavení měření, prázdné = web neměří */
    public function page(): array
    {
        return $this->page ??= $this->block('index.html', 'page') ?? [];
    }

    /** @return array{mode: string, revision: int, months: int, remind: int, purposes: list<string>} */
    public function consent(): array
    {
        return $this->page()['consent'] ?? ['mode' => 'basic', 'revision' => 0, 'months' => 12, 'remind' => 6, 'purposes' => []];
    }

    public function ga4(): string
    {
        return (string) ($this->page()['layer']['platforms']['ga4'] ?? '');
    }

    /** Položka ze stránky, tak jak ji hlásí view_item. */
    public function item(string $page): ?array
    {
        $item = $this->block($page, 'event')['ecommerce']['items'][0] ?? null;
        return is_array($item) ? $item : null;
    }

    /** Lišta souhlasu tak, jak ji návštěvník vidí: doklad, k čemu souhlas dal a co bylo předem zaškrtnuté. */
    public function box(): string
    {
        $html = $this->html('index.html');
        if (!preg_match('~<(\w+)\b[^>]*\bdata-mereni="consent"[^>]*>~', $html, $m, PREG_OFFSET_CAPTURE)) {
            return '';
        }
        [$tag, $start, $depth] = [$m[1][0], (int) $m[0][1], 0];
        preg_match_all("~<(/?)$tag\\b[^>]*>~", $html, $all, PREG_OFFSET_CAPTURE | PREG_SET_ORDER, $start);
        foreach ($all as $x) {
            $depth += $x[1][0] === '' ? 1 : -1;
            if ($depth === 0) {
                return substr($html, $start, $x[0][1] + strlen($x[0][0]) - $start);
            }
        }
        return '';
    }

    /** @return ?array<string, mixed> */
    private function block(string $page, string $name): ?array
    {
        if (!preg_match('~<script type="application/json" data-mereni="' . $name . '">(.*?)</script>~s', $this->html($page), $m)) {
            return null;
        }
        $data = json_decode($m[1], true);
        return is_array($data) ? $data : null;
    }

    private function html(string $page): string
    {
        $path = "$this->root/$page";
        return is_file($path) ? (string) file_get_contents($path) : '';
    }

    // ── požadavek ──
    /** Hostitel z adresy požadavku, bez portu. */
    public function host(): string
    {
        return strtolower((string) preg_replace('~:\d+$~', '', (string) ($_SERVER['HTTP_HOST'] ?? '')));
    }

    /** Ostrá adresa webu? Zkušební kopie měří jen pro sebe, do GA4 z ní nic neodejde. */
    public function live(): bool
    {
        return preg_replace('~^www\.~', '', $this->host()) === $this->page()['host'];
    }
}
