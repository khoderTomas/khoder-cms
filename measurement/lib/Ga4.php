<?php
declare(strict_types=1);

namespace Cms\Measurement;

use Cms\Http;
use Cms\Refused;
use Cms\RemoteError;

/**
 * GA4 Measurement Protocol (server v EU): klíč a tvar události. Kdy se co posílá, řídí fronta (Jobs.php).
 *
 * Google odpoví 2xx i na událost, kterou zahodí. „Odesláno“ proto znamená, že ji přijal, ne že je v reportu. Že sedí klíč
 * i měřicí ID, ukáže zkušební událost v DebugView.
 */
final class Ga4
{
    private const ENDPOINT = 'https://region1.google-analytics.com/mp/collect';

    private readonly Store $db;

    public function __construct(private readonly Site $site)
    {
        $this->db = $site->store();
    }

    /**
     * Klíč pro měřicí ID, které má web teď. Po změně ID ten starý neplatí. Neplatí ani ve zkopírované evidenci (zkušební
     * web, záloha obnovená vedle): kopie by nákupy a vratky, které čekají ve frontě, poslala podruhé.
     */
    public function key(): ?string
    {
        $v = Store::unpack($this->db->value("SELECT value FROM settings WHERE name = 'ga4'"));
        return $v !== null && $v['id'] === $this->site->ga4() && $v['id'] !== '' && $v['place'] === $this->site->config['database']
            ? $v['secret'] : null;
    }

    public function save(string $secret, string $user): void
    {
        if (!preg_match('~^[\w-]{16,64}$~D', $secret)) {
            throw new Refused('invalid-key', [], 422);
        }
        $this->db->insert('settings', ['name' => 'ga4', 'value' => Store::pack(['id' => $this->site->ga4(), 'secret' => $secret,
            'place' => $this->site->config['database'], 'time' => time(), 'user' => $user])], 'OR REPLACE');
    }

    /** Skutečná událost server_test do DebugView. Číslo prohlížeče je pořád stejné, zkoušky jsou v GA4 jeden návštěvník. */
    public function test(): void
    {
        $this->send(['client_id' => '1000000000.1000000000', 'consent' => self::consent(false), 'events' => [['name' => 'server_test',
            'params' => ['debug_mode' => true, 'traffic_type' => 'internal', 'engagement_time_msec' => 1]]]]);
    }

    /**
     * Tělo požadavku na GA4.
     *
     * @param array<string, mixed> $c konverze
     * @param array<string, mixed> $job
     * @param bool $ads povolil zákazník i reklamu?
     */
    public function message(array $c, array $job, bool $ads): array
    {
        $params = Store::unpack($job['params']) + ['event_id' => $job['eventId'], 'engagement_time_msec' => 100];
        if ($job['kind'] === 'purchase' && $c['session'] !== null) {
            $params['session_id'] = $c['session'];           // nákup patří k návštěvě, ze které vzešel
        }
        if ($c['internal']) {
            $params['traffic_type'] = 'internal';
        }
        $late = ($job['sent'] ?? time()) - $job['time'] > 300;
        return ['client_id' => $c['client']] + ($late ? ['timestamp_micros' => $job['time'] * 1000000] : [])
            + ['consent' => self::consent($ads), 'events' => [['name' => $job['kind'], 'params' => $params]]];
    }

    /** Pošle událost. Výjimka = Google ji nepřijal, status 0 = neodpověděl. */
    public function send(array $message): void
    {
        $key = $this->key() ?? throw new Refused('missing-key', [], 422);
        [$status] = Http::send('POST', ($this->site->config['endpoint'] ?? self::ENDPOINT) . '?'
            . http_build_query(['measurement_id' => $this->site->ga4(), 'api_secret' => $key]),
            ['Content-Type: application/json'], Store::pack($message), 10);
        if ($status < 200 || $status > 299) {
            throw new RemoteError($status >= 500 || $status === 429 ? "Google má výpadek, odpověď $status."
                : "Google událost odmítl, odpověď $status.", true, $status);
        }
    }

    /** @return array{ad_user_data: string, ad_personalization: string} */
    private static function consent(bool $ads): array
    {
        return array_fill_keys(['ad_user_data', 'ad_personalization'], $ads ? 'GRANTED' : 'DENIED');
    }
}
