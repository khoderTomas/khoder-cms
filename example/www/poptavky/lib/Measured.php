<?php
declare(strict_types=1);

namespace Cms;

/**
 * Předává objednávky a poptávky modulu měření, když ho web má (cms.toml [measurement]). Bez něj se nic nemění a chyba
 * měření objednávku ani poptávku nikdy nezastaví.
 */
abstract class Measured
{
    protected ?\Cms\Measurement\Site $site = null;

    /** @param string $name jméno modulu v logu */
    public function __construct(Module $module, private readonly string $name)
    {
        $path = (string) ($module->web['measurement'] ?? '');
        $boot = "$module->root/$path/lib/boot.php";
        if ($path === '' || !is_file($boot)) {
            return;
        }
        $zone = date_default_timezone_get();        // měření má svoje nastavení, modulu ho změnit nesmí
        $this->site = $this->quiet(static function () use ($boot): \Cms\Measurement\Site {
            require_once $boot;
            return \Cms\Measurement\Site::open();
        });
        date_default_timezone_set($zone);
    }

    /** Měří web a má na serveru evidenci? */
    public function on(): bool
    {
        return $this->site !== null && $this->site->ready();
    }

    /** Odešle, co čeká, a smaže staré. Vlastní cron měření nemá, o jeho evidenci se stará modul, který na webu běží. */
    public function tick(): void
    {
        if ($this->site !== null) {
            $this->quiet(fn () => \Cms\Measurement\Jobs::tick($this->site));
        }
    }

    /**
     * Zeptá se evidence měření, nebo do ní zapíše.
     *
     * @param callable(\Cms\Measurement\Conversions): mixed $work
     * @return mixed null = web evidenci nemá, nebo se to nepovedlo
     */
    protected function ask(callable $work): mixed
    {
        return $this->on() ? $this->quiet(fn (): mixed => $work(new \Cms\Measurement\Conversions($this->site))) : null;
    }

    protected function quiet(callable $work): mixed
    {
        try {
            return $work();
        } catch (\Throwable $e) {
            error_log("$this->name " . Http::id() . ', měření: ' . $e);
            return null;
        }
    }
}
