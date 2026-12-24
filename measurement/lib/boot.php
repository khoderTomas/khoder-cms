<?php
/**
 * Měření na serveru: doklad o souhlasu, konverze webu a odeslání nákupu a vratky do GA4.
 *
 * Volají ho vstupní soubory (api.php, sprava.php), prodej a poptávky (php/Measured.php) a formulář, který má web vlastní,
 * ve chvíli, kdy poptávku přijal:
 *
 *   require __DIR__ . '/mereni/lib/boot.php';
 *   $lead = \Cms\Measurement\lead('Vestavěná skříň');
 *   // ['id' => 'P-261222-K7XM', 'source' => 'google / cpc, kampaň Nábytek na míru']
 *
 * id vrátí formulář prohlížeči (detail.id události form:sent), source patří do e-mailu prodejci. Když e-mail neodejde,
 * formulář zavolá drop($lead['id']) a návštěvníkovi vrátí chybu. Web, který si poptávky čísluje sám, předá své číslo.
 *
 * Měření nikdy nezastaví to, co měří: chyba jde do logu a web pokračuje bez něj.
 */
declare(strict_types=1);

namespace Cms\Measurement;

use Cms\Http;
use Cms\Refused;

// prodej a poptávky volají měření ze svého procesu, společné třídy už mají načtené ze své složky
if (!class_exists(\Cms\Module::class, false)) {
    require_once __DIR__ . '/start.php';
}
foreach (['Site', 'Store', 'Visitor', 'Consents', 'Conversions', 'Ga4', 'Jobs'] as $file) {
    require_once __DIR__ . "/$file.php";
}

/**
 * Zapíše poptávku. Bez evidence na serveru vrátí prázdné hodnoty a měří jen prohlížeč.
 *
 * @param ?float $value hodnota bez DPH, null = průměrná hodnota poptávky z nastavení měření
 * @param ?string $id číslo, pod kterým poptávku vede web, null = číslo přidělí měření
 * @return array{id: ?string, source: string}
 */
function lead(string $title, ?float $value = null, ?string $id = null): array
{
    return quietly(static fn (Conversions $c): array => $c->lead($title, $value, $id)) ?? ['id' => $id, 'source' => ''];
}

/** Poptávka se nakonec nepředala (výpadek pošty). Návštěvník ji pošle znovu a dvakrát se počítat nemá. */
function drop(?string $id): void
{
    if ($id !== null) {
        quietly(static fn (Conversions $c) => $c->drop($id));
    }
}

/** @param callable(Conversions): mixed $work */
function quietly(callable $work): mixed
{
    $zone = date_default_timezone_get();             // web, který měření volá, má svoje nastavení
    try {
        $site = Site::open();
        if ($site->ready()) {
            return $work(new Conversions($site));
        }
        Jobs::tick($site);                           // po vypnutí měření jinak nikdo starou evidenci neuklidí
        return null;
    } catch (\Throwable $e) {
        error_log(Site::LOG . ' ' . Http::id() . ': ' . $e);
        return null;
    } finally {
        date_default_timezone_set($zone);
    }
}

/**
 * Obslouží požadavek a po odpovědi udělá, co je na řadě (odeslání do GA4, úklid).
 *
 * @param callable(Site): void $work pošle odpověď přes Http
 * @param ?callable(Refused, string): string $message text chyby (start.php)
 */
function serve(callable $work, ?callable $message = null): void
{
    \Cms\serve(Site::LOG, 'measurement-not-configured', Site::open(...), $work, Jobs::tick(...), $message);
}

/** Tělo požadavku {"data": {…}}. Jen JSON: z cizí stránky ho prohlížeč bez svolení neodešle. */
function body(): array
{
    if (($_SERVER['REQUEST_METHOD'] ?? 'GET') !== 'POST' || !str_starts_with((string) ($_SERVER['CONTENT_TYPE'] ?? ''), 'application/json')) {
        throw new Refused('invalid-request', [], 405);
    }
    $in = json_decode((string) file_get_contents('php://input', false, null, 0, 16384), true);
    return is_array($in['data'] ?? null) ? $in['data'] : throw new Refused('invalid-request-data', [], 422);
}
