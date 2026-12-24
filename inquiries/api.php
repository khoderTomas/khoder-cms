<?php
/**
 * Příjem poptávky z formuláře na webu (POST s poli z [inquiries] v cms.toml).
 *
 * Skriptu stránky (hlavička Accept: application/json nebo X-Requested-With: fetch) odpoví JSON {ok, reason?, silent?, lead_id?}.
 * Prohlížeč bez JavaScriptu pošle zpět na stránku s ?odeslano=1 nebo ?chyba=<důvod> a kotvou formuláře. Texty pro
 * návštěvníka má stránka, tady je jen důvod: too_fast, rate_limited, invalid_name, invalid_email, invalid_phone,
 * missing_field, message_too_long, header_injection, spam_script, spam_name_url, spam_links, disposable_email,
 * blocked_origin, save_failed. silent = past chytila robota, poptávka se neuložila a měřit ji jako odeslanou se nemá.
 * lead_id = číslo poptávky pro událost form:sent (measurement/mereni.js), nese ho web s evidencí měření.
 */
declare(strict_types=1);

namespace Cms\Inquiries;

use Cms\Http;
use Cms\Refused;
use Cms\SetupError;

require __DIR__ . '/lib/boot.php';

if (($_SERVER['REQUEST_METHOD'] ?? '') !== 'POST') {
    header('Allow: POST');
    Http::reply("Poptávky se sem posílají formulářem.\n", 'text/plain; charset=utf-8', 405);
    exit;
}

$site = $lead = null;
[$ok, $outcome, $status, $note] = [false, 'save_failed', 500, ''];
try {
    $site = Site::open();
    $form = new Form($site);
    $outcome = $form->receive();
    [$ok, $status] = [true, 200];
    $lead = $form->row === null ? null : (new Measurement($site))->received($form->row);
} catch (Refused $e) {
    [$outcome, $status, $note] = [$e->reason, $e->status, (string) ($e->data['note'] ?? '')];
} catch (\Throwable $e) {
    error_log(Site::LOG . ' ' . Http::id() . ': ' . ($e instanceof SetupError ? $e->log : $e));
}
if ($outcome === 'save_failed') {
    error_log(Site::LOG . ' ' . Http::id() . ": poptávka se neuložila ani neodešla. $note");
}
$site?->log($outcome, Form::page(), $note);

if (str_contains((string) ($_SERVER['HTTP_ACCEPT'] ?? ''), 'application/json')
    || str_contains((string) ($_SERVER['HTTP_X_REQUESTED_WITH'] ?? ''), 'fetch')) {
    Http::reply(json_encode(['ok' => $ok] + ($ok ? [] : ['reason' => $outcome]) + ($outcome === 'honeypot' ? ['silent' => true] : [])
        + ($lead === null ? [] : ['lead_id' => $lead]), JSON_THROW_ON_ERROR), 'application/json; charset=utf-8', $status);
} else {
    Http::redirect((Form::page() ?: '/') . ($ok ? '?odeslano=1' : '?chyba=' . $outcome) . '#' . ($site->web['anchor'] ?? ''));
}

if ($outcome === 'saved' || $outcome === 'saved_past') {
    set_time_limit(180);
    try {
        Jobs::tick($site);
    } catch (\Throwable $e) {
        error_log(Site::LOG . ' ' . Http::id() . ': ' . $e);
    }
}
