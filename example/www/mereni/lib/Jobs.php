<?php
declare(strict_types=1);

namespace Cms\Measurement;

use Cms\Queue;
use Cms\RemoteError;

/** Nákup a vratka do GA4 a úklid evidence. */
final class Jobs extends Queue
{
    private const LIFE = 72 * 3600;              // starší událost Google přijme, ale zapíše ji k jinému dni
    private const UNSURE = 'Google neodpověděl a vratku možná má. Znovu se neposílá, odečetla by se dvakrát.';

    public function __construct(private readonly Site $site)
    {
        parent::__construct($site->store(), Site::LOG);
    }

    /** Odešle, co čeká, a smaže staré. Volá se po každé odpovědi, z prodeje a poptávek. Maže se i po vypnutí měření. */
    public static function tick(Site $site): void
    {
        if (!$site->stored()) {
            return;
        }
        if ($site->ready()) {
            (new self($site))->run();
        }
        (new Conversions($site))->sweep();
        (new Consents($site))->sweep();
    }

    /** Bez klíče události čekají, až ho správce vloží. */
    protected function open(): bool
    {
        return (new Ga4($this->site))->key() !== null;
    }

    protected function work(array $job): void
    {
        if (self::late($job)) {
            throw new RemoteError('Nepodařilo se odeslat do 72 hodin, starší událost by Google zapsal k jinému dni.', false);
        }
        if ($job['kind'] === 'refund' && !$this->bought($job['conversion'])) {
            return;
        }
        $c = $this->db->one('SELECT * FROM conversions WHERE id = ?', [$job['conversion']]);
        $purposes = (new Conversions($this->site))->purposes($c);
        if ($c['client'] === null || !in_array('analytics', $purposes, true)) {
            return;                                 // zákazník souhlas mezitím odvolal, nic neodejde
        }
        $ga4 = new Ga4($this->site);
        try {
            $ga4->send($ga4->message($c, $job, in_array('marketing', $purposes, true)));
        } catch (RemoteError $e) {
            throw self::unsure($job, $e) ? new RemoteError(self::UNSURE) : $e;
        }
        $this->db->update('jobs', $job['id'], ['sent' => time()]);
    }

    /**
     * Ví GA4 o nákupu, který má vratka odečíst? Nákup, který na odeslání teprve čeká, musí odejít první. Nákup bez úlohy
     * ohlásil prohlížeč.
     */
    private function bought(int $conversion): bool
    {
        $purchase = $this->db->one("SELECT status, sent FROM jobs WHERE conversion = ? AND kind = 'purchase'", [$conversion]);
        if ($purchase !== null && in_array($purchase['status'], ['waiting', 'running'], true)) {
            throw new RemoteError('Vratka čeká, až odejde nákup.', false);
        }
        return $purchase === null || $purchase['sent'] !== null;
    }

    /** Proces skončil uprostřed. Nákup GA4 pozná podle čísla objednávky a nezdvojí ho, vratku by odečetla dvakrát. */
    protected function interrupted(array $job): void
    {
        if ($job['kind'] === 'refund') {
            $this->db->update('jobs', $job['id'], ['status' => 'failed', 'error' => self::UNSURE]);
        } else {
            parent::interrupted($job);
        }
    }

    protected function hopeless(array $job, \Throwable $e): bool
    {
        return self::late($job) || self::unsure($job, $e)
            || $e instanceof RemoteError && $e->status >= 400 && $e->status < 500 && $e->status !== 429;
    }

    /** Vratka, kterou Google možná dostal a neodpověděl na ni. */
    private static function unsure(array $job, \Throwable $e): bool
    {
        return $job['kind'] === 'refund' && $e instanceof RemoteError && $e->status === 0 && $e->sent;
    }

    private static function late(array $job): bool
    {
        return time() - $job['time'] > self::LIFE;
    }
}
