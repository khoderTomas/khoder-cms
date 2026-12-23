<?php
/** Společný začátek vstupních souborů prodeje (api.php, oznameni.php, sprava.php, uklid.php). */
declare(strict_types=1);

namespace Cms\Shop;

error_reporting(E_ALL);
ini_set('display_errors', '0');
ini_set('log_errors', '1');
mb_internal_encoding('UTF-8');
ignore_user_abort(true);

foreach (['Errors', 'Http', 'Money', 'Store', 'Gateway', 'Stripe', 'Carrier', 'Packeta', 'Shop', 'Orders', 'Smtp', 'Letter',
    'Jobs', 'Admin'] as $file) {
    require_once __DIR__ . "/$file.php";
}

/**
 * Obslouží požadavek a po odpovědi udělá, co je na řadě (e-maily, zásilky, úklid).
 *
 * @param callable(Shop): void $work pošle odpověď přes Http
 * @param ?callable(Refused, string): string $message text chyby: důvod a podrobnosti, které smí vidět jen správce.
 *     Bez něj nese odpověď jen kód
 */
function serve(callable $work, ?callable $message = null): void
{
    $shop = null;
    $refuse = static function (Refused $e, string $detail = '') use ($message): void {
        if ($detail !== '') {
            error_log('Prodej ' . Http::id() . ": $detail");
        }
        Http::refuse($e, $message === null ? null : $message($e, $detail));
    };
    try {
        $shop = Shop::open();
        $work($shop);
    } catch (Refused $e) {
        $refuse($e);
    } catch (SetupError $e) {
        $refuse(new Refused('shop-not-configured', [], 503), $e->getMessage());
    } catch (RemoteError $e) {
        $refuse(new Refused('remote-error', [], 502), $e->getMessage());
    } catch (\Throwable $e) {
        $refuse(new Refused('internal-error', [], 500), (string) $e);
    }
    if ($shop !== null) {
        Jobs::tick($shop);
    }
}
