<?php
/** Společný začátek vstupních souborů modulů s PHP částí na webu. Načítá ho boot.php modulu. */
declare(strict_types=1);

namespace Cms;

error_reporting(E_ALL);
ini_set('display_errors', '0');
ini_set('log_errors', '1');
mb_internal_encoding('UTF-8');
ignore_user_abort(true);

foreach (['Errors', 'Http', 'Module', 'Database', 'Queue', 'Measured', 'Smtp', 'Letter'] as $file) {
    require_once __DIR__ . "/$file.php";
}

/**
 * Obslouží požadavek a po odpovědi udělá, co je na řadě (e-maily, zásilky, úklid).
 *
 * @template M of Module
 * @param string $name jméno modulu v logu
 * @param string $setup kód chyby, když nesedí nastavení na serveru
 * @param callable(): M $open načte nastavení modulu. Token se ověřuje až v $work, text jeho chyby proto dostane kdokoli
 * @param callable(M): void $work pošle odpověď přes Http
 * @param callable(M): void $tick práce po odpovědi
 * @param ?callable(Refused, string): string $message text chyby: důvod a podrobnosti, které smí vidět jen správce.
 *     Bez něj nese odpověď jen kód
 */
function serve(string $name, string $setup, callable $open, callable $work, callable $tick, ?callable $message = null): void
{
    $module = null;
    $refuse = static function (Refused $e, string $detail = '', ?string $log = null) use ($name, $message): void {
        if ($detail !== '') {
            error_log("$name " . Http::id() . ': ' . ($log ?? $detail));
        }
        Http::refuse($e, $message === null ? null : $message($e, $detail));
    };
    try {
        $module = $open();
        $work($module);
    } catch (Refused $e) {
        $refuse($e);
    } catch (SetupError $e) {
        $refuse(new Refused($setup, [], 503), $e->getMessage(), $e->log);
    } catch (RemoteError $e) {
        $refuse(new Refused('remote-error', [], 502), $e->getMessage());
    } catch (\Throwable $e) {
        $refuse(new Refused('internal-error', [], 500), (string) $e);
    }
    if ($module === null) {
        return;
    }
    set_time_limit(180);
    try {
        $tick($module);
    } catch (\Throwable $e) {
        error_log("$name " . Http::id() . ': ' . $e);
    }
}
