<?php
declare(strict_types=1);

namespace Cms;

/** Nastavení modulu: z cms.toml ho do web.php píše build, tajné údaje jsou jen na serveru vedle složky webu. */
abstract class Module
{
    /** Přípona souboru s nastavením na serveru: /var/www/web → /var/www/web.<FILE>.php. */
    protected const FILE = '';
    /** Proměnná prostředí, která zadá jinou cestu k nastavení. */
    protected const ENV = '';
    /** Nastavení čeho, do hlášek pro správce. */
    protected const OF = '';

    /**
     * @param array<string, mixed> $config soubor <složka webu>.<FILE>.php, jen na serveru
     * @param array<string, mixed> $web web.php z buildu
     */
    final public function __construct(
        public readonly array $config,
        public readonly array $web,
        public readonly string $root,
    ) {
        date_default_timezone_set((string) ($config['timezone'] ?? 'Europe/Prague'));
        Http::$caFile = $config['caFile'] ?? Http::$caFile;      // měření běží i uvnitř prodeje a poptávek
    }

    public static function open(): static
    {
        $dir = dirname(__DIR__);
        $web = is_file("$dir/web.php") ? require "$dir/web.php" : null;
        if (!is_array($web)) {
            throw new SetupError('Chybí ' . basename($dir) . '/web.php, píše ho build webu.');
        }
        $root = str_replace("\\", "/", (string) realpath("$dir/{$web['root']}"));
        $file = (string) ($_SERVER[static::ENV] ?? '') ?: (string) getenv(static::ENV) ?: "$root." . static::FILE . '.php';
        $config = is_file($file) && is_readable($file) ? require $file : null;
        return new static(is_array($config) ? $config : static::missing($file), $web, $root);
    }

    /**
     * Nastavení na serveru chybí. Modul, který bez něj něco umí, vrátí náhradní.
     *
     * @return array<string, mixed>
     */
    protected static function missing(string $file): array
    {
        // bez nastavení není token, tenhle text dostane každý, kdo si o správu řekne: cesta patří jen do logu
        throw new SetupError('Chybí nastavení ' . static::OF . ' na serveru, nebo ho uživatel PHP nepřečte. Cesta je v logu PHP.',
            'Chybí nastavení ' . static::OF . " $file, nebo ho uživatel PHP nepřečte.");
    }

    /** Cesta k evidenci. Ve složce webu by ji mohl kdokoli stáhnout. */
    protected function database(): string
    {
        $path = (string) ($this->config['database'] ?? '');
        if ($path === '' || str_starts_with($path, $this->root . '/')) {
            throw new SetupError('Nastavení database musí být cesta k souboru mimo složku webu.');
        }
        return $path;
    }

    public function url(string $path): string
    {
        return $this->web['url'] . $path;
    }

    // ── časy ──
    /** Čas do odpovědi, ve tvaru Shoptet API: 2026-12-22T10:15:00+0100. */
    public static function time(?int $time): ?string
    {
        return $time === null ? null : date('Y-m-d\TH:i:sO', $time);
    }

    /** Čas pro lidi do e-mailu. */
    public static function date(int $time, bool $clock = true): string
    {
        return date($clock ? "j.\u{a0}n.\u{a0}Y H:i" : "j.\u{a0}n.\u{a0}Y", $time);
    }
}
